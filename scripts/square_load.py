"""Square-wave GPU load with known on/off edges, for measuring how power sensors respond.

For each period, the GPU alternates between back-to-back matmuls (on) and nothing (off) for
`--seconds`, then rests for `--gap` seconds so blocks are easy to tell apart. Run the sampler in
another terminal at the same time:

    python -m flatline.sampler --out traces/square --cpus 2,3,4,5          # terminal 1
    python scripts/square_load.py --out traces/square                       # terminal 2

Edges are timed by the GPU, not the CPU: a CUDA event is recorded just before the first matmul of
each on-phase and just after the last one. Each block starts with one synchronize() and an anchor
(monotonic_ns + event), and every edge is mapped onto monotonic_ns with flatline.steps.event_to_host_ns,
so edges and sampler readings share one time axis. Output: <out>/edges.parquet and <out>/square.json.

How long "on" lasts: one matmul is timed first (calibration), then each on-phase enqueues
round(on_ms / matmul_ms) of them. The real on-time comes from the events, so calibration error
only shifts the duty cycle a little; it never makes the recorded edges wrong. If an on-phase is
still running when the next period should start, that cycle is counted as an overrun.

The 25 ms period is in the default list on purpose: a 25 ms boxcar average shows no wave at all
at that period, which identifies the filter (see the thread with Alek, 2026-11-06).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from flatline.steps import event_to_host_ns  # needs `pip install -e .` first

DEFAULT_PERIODS_MS = (20, 25, 50, 100, 200, 1000)


def parse_periods(text: str) -> list[float]:
    periods = [float(p) for p in text.split(",") if p.strip()]
    if not periods or any(p <= 0 for p in periods):
        raise ValueError(f"periods must be positive milliseconds, got {text!r}")
    return periods


def matmuls_for(on_ms: float, matmul_ms: float) -> int:
    """How many matmuls fill an on-phase. At least one, so a short phase is never empty."""
    return max(1, round(on_ms / matmul_ms))


def sleep_until(t_ns: int) -> None:
    dt = (t_ns - time.monotonic_ns()) / 1e9
    if dt > 0:
        time.sleep(dt)


def calibrate(torch, a, b, reps: int = 50) -> float:
    """Milliseconds per matmul, after a warm-up so clocks and kernels are settled."""
    for _ in range(10):
        a @ b
    torch.cuda.synchronize()
    start, end = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
    start.record()
    for _ in range(reps):
        a @ b
    end.record()
    torch.cuda.synchronize()
    return start.elapsed_time(end) / reps


def run_block(torch, a, b, period_ms: float, duty: float, seconds: float, matmul_ms: float) -> tuple[list, int]:
    """One period for `seconds`. Returns ([(cycle, edge, host_ns)], overruns)."""
    torch.cuda.synchronize()
    anchor_ns = time.monotonic_ns()
    anchor = torch.cuda.Event(enable_timing=True)
    anchor.record()

    n_mm = matmuls_for(period_ms * duty, matmul_ms)
    period_ns = int(period_ms * 1e6)
    n_cycles = max(1, int(seconds * 1000 / period_ms))
    events, overruns, last_off = [], 0, None
    t0 = time.monotonic_ns() + 5_000_000  # start 5 ms from now
    for cycle in range(n_cycles):
        sleep_until(t0 + cycle * period_ns)
        if last_off is not None and not last_off.query():
            overruns += 1  # previous on-phase still running: this cycle starts late
        on, off = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
        on.record()
        for _ in range(n_mm):
            a @ b
        off.record()
        events.append((cycle, on, off))
        last_off = off
    torch.cuda.synchronize()

    edges = []
    for cycle, on, off in events:
        edges.append((cycle, "on", event_to_host_ns(anchor_ns, anchor.elapsed_time(on))))
        edges.append((cycle, "off", event_to_host_ns(anchor_ns, anchor.elapsed_time(off))))
    return edges, overruns


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--periods", default=",".join(str(p) for p in DEFAULT_PERIODS_MS), help="milliseconds")
    ap.add_argument("--seconds", type=float, default=60, help="length of each period's block")
    ap.add_argument("--gap", type=float, default=5, help="idle seconds between blocks")
    ap.add_argument("--duty", type=float, default=0.5, help="fraction of each period that is on")
    ap.add_argument("--size", type=int, default=8192, help="matrix size (bf16, size x size)")
    ap.add_argument("--gpu", type=int, default=0)
    args = ap.parse_args(argv)
    periods = parse_periods(args.periods)

    import pandas as pd
    try:
        import torch
    except ImportError:
        torch = None

    if torch is None or not torch.cuda.is_available():
        print("[square] no CUDA GPU here; this script only runs on the rented box", file=sys.stderr)
        return 2
    torch.cuda.set_device(args.gpu)
    a = torch.randn(args.size, args.size, device="cuda", dtype=torch.bfloat16)
    b = torch.randn(args.size, args.size, device="cuda", dtype=torch.bfloat16)
    matmul_ms = calibrate(torch, a, b)
    print(f"[square] {torch.cuda.get_device_name()}: one {args.size}x{args.size} bf16 matmul = {matmul_ms:.3f} ms",
          file=sys.stderr)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows, blocks = [], []
    time.sleep(args.gap)  # idle baseline before the first block
    for period in periods:
        on_ms = period * args.duty
        if on_ms < matmul_ms:
            print(f"[square] warning: {period} ms period has a {on_ms:.2f} ms on-phase, shorter than one "
                  f"matmul ({matmul_ms:.2f} ms); use a smaller --size", file=sys.stderr)
        edges, overruns = run_block(torch, a, b, period, args.duty, args.seconds, matmul_ms)
        rows += [(period, c, e, t) for c, e, t in edges]
        on_lengths = [(t_off - t_on) / 1e6 for (_, _, t_on), (_, _, t_off) in zip(edges[::2], edges[1::2])]
        blocks.append({"period_ms": period, "cycles": len(on_lengths), "overruns": overruns,
                       "mean_on_ms": sum(on_lengths) / len(on_lengths), "target_on_ms": on_ms})
        print(f"[square] {period:g} ms: {len(on_lengths)} cycles, mean on {blocks[-1]['mean_on_ms']:.2f} ms "
              f"(target {on_ms:.2f}), {overruns} overruns", file=sys.stderr)
        time.sleep(args.gap)

    pd.DataFrame(rows, columns=["period_ms", "cycle", "edge", "host_ns"]).to_parquet(out / "edges.parquet",
                                                                                    index=False)
    meta = {"args": vars(args), "device": torch.cuda.get_device_name(), "matmul_ms": matmul_ms, "blocks": blocks}
    (out / "square.json").write_text(json.dumps(meta, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
