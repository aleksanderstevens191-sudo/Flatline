"""GPU power sampler: reads power from several sources at once, each in its own pinned process.

Run it next to a workload, in a separate process from training (see DECISIONS.md, 2026-11-06):

    python -m baseload.sampler --out traces/run1 --duration 120 --cpus 2,3,4,5
    python -m baseload.sampler --out traces/dry --sources fake --duration 3   # no GPU needed

Sources (pick with --sources, comma separated):

    smi      nvidia-smi as a subprocess (-lms), power.draw.instant/.average if the driver has them
    usage    nvmlDeviceGetPowerUsage in a loop (as fast as possible unless --poll-hz)
    fields   nvmlDeviceGetFieldValues for NVML_FI_DEV_POWER_INSTANT and _AVERAGE, in a loop
    buffer   nvmlDeviceGetSamples(NVML_TOTAL_POWER_SAMPLES): the driver's own sample buffer
    fake     a simulated GPU with a known update period and averaging window, for testing analysis

Output: <out>/meta.json plus <out>/<source>-NNNNN.parquet chunks, one row per reading:

    series    e.g. "nvml.usage", "nvml.field_instant", "smi.average", "nvml.buffer"
    host_ns   time.monotonic_ns() on this host (midpoint of the call for polled sources;
              read time for buffer and smi rows, which carry their own src_us)
    src_us    the source's own timestamp in microseconds, or -1 if it has none.
              NVML buffer and field timestamps; nvidia-smi's printed wall-clock time.
    watts     reading in watts
    call_ns   how long the call took (polled sources), else -1

The NVML timestamp base is not documented as far as we know. meta.json stores pairs of
(monotonic_ns, time_ns) taken at start and end, so if src_us turns out to be Unix-epoch
microseconds it can be mapped onto host_ns, and any wall-clock jump during the run shows up.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

SOURCES = ("smi", "usage", "fields", "buffer", "fake")
NVML_SOURCES = {"usage", "fields", "buffer"}


# ---------------------------------------------------------------- output

class ChunkWriter:
    """Collects rows in memory and writes a parquet chunk every `flush_s` seconds.

    Chunks keep memory bounded on long runs, and a crash loses at most one chunk.
    """

    COLUMNS = ("series", "host_ns", "src_us", "watts", "call_ns")

    def __init__(self, out: Path, source: str, flush_s: float = 5.0):
        self.out, self.source, self.flush_s = out, source, flush_s
        self.rows: list[tuple] = []
        self.n_chunks = 0
        self.last_flush = time.monotonic()

    def add(self, series: str, host_ns: int, src_us: int, watts: float, call_ns: int = -1) -> None:
        self.rows.append((series, host_ns, src_us, watts, call_ns))
        if time.monotonic() - self.last_flush > self.flush_s:
            self.flush()

    def flush(self) -> None:
        self.last_flush = time.monotonic()
        if not self.rows:
            return
        df = pd.DataFrame(self.rows, columns=self.COLUMNS)
        df.to_parquet(self.out / f"{self.source}-{self.n_chunks:05d}.parquet", index=False)
        self.n_chunks += 1
        self.rows = []


def load_trace(out: str | Path) -> tuple[pd.DataFrame, dict]:
    """Read every chunk and meta.json back. Rows are sorted by host_ns."""
    out = Path(out)
    meta = json.loads((out / "meta.json").read_text())
    files = sorted(f for s in SOURCES for f in out.glob(f"{s}-*.parquet"))  # not steps.parquet etc.
    if not files:
        return pd.DataFrame(columns=ChunkWriter.COLUMNS), meta
    df = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    return df.sort_values("host_ns", kind="stable").reset_index(drop=True), meta


# ---------------------------------------------------------------- helpers

def clock_pair() -> dict:
    """Read both clocks back to back, so other timestamps can be mapped between them."""
    a = time.monotonic_ns()
    w = time.time_ns()
    b = time.monotonic_ns()
    return {"monotonic_ns": (a + b) // 2, "time_ns": w, "read_ns": b - a}


def pin_to_cpu(cpu: int | None) -> None:
    if cpu is None:
        return
    if not hasattr(os, "sched_setaffinity"):  # macOS has no CPU pinning
        print(f"[sampler] cannot pin to CPU {cpu} on {platform.system()}; running unpinned", file=sys.stderr)
        return
    os.sched_setaffinity(0, {cpu})


def nvml_value(value, value_type: int) -> float:
    """Pull the number out of NVML's value union using its type tag."""
    import pynvml as n
    field = {
        n.NVML_VALUE_TYPE_DOUBLE: "dVal",
        n.NVML_VALUE_TYPE_UNSIGNED_INT: "uiVal",
        n.NVML_VALUE_TYPE_UNSIGNED_LONG: "ulVal",
        n.NVML_VALUE_TYPE_UNSIGNED_LONG_LONG: "ullVal",
        n.NVML_VALUE_TYPE_SIGNED_LONG_LONG: "sllVal",
        n.NVML_VALUE_TYPE_SIGNED_INT: "siVal",
        n.NVML_VALUE_TYPE_UNSIGNED_SHORT: "usVal",
    }[value_type]
    return float(getattr(value, field))


def sleep_until(t_ns: int) -> None:
    dt = (t_ns - time.monotonic_ns()) / 1e9
    if dt > 0:
        time.sleep(dt)


def parse_smi_line(line: str, fields: list[str]) -> tuple[int, dict[str, float]] | None:
    """Parse one `--format=csv,noheader,nounits` line: timestamp first, then power fields.

    Returns (src_us, {field: watts}), or None for a line we cannot use. nvidia-smi prints local
    wall-clock time with millisecond precision, e.g. "2026/11/07 05:24:30.123".
    """
    parts = [p.strip() for p in line.split(",")]
    if len(parts) != 1 + len(fields):
        return None
    try:
        src_us = int(datetime.strptime(parts[0], "%Y/%m/%d %H:%M:%S.%f").timestamp() * 1e6)
    except ValueError:
        return None
    values = {}
    for name, raw in zip(fields, parts[1:]):
        try:
            values[name] = float(raw)
        except ValueError:  # "[N/A]" and friends
            continue
    return src_us, values


def smi_power_fields() -> list[str]:
    """Power fields this driver's nvidia-smi supports, preferring instant and average."""
    help_text = subprocess.run(["nvidia-smi", "--help-query-gpu"], check=True, capture_output=True, text=True).stdout
    wanted = [f for f in ("power.draw.instant", "power.draw.average") if f'"{f}"' in help_text]
    return wanted or ["power.draw"]


# ---------------------------------------------------------------- sources
# Each runs in its own process until `stop` is set, writing through a ChunkWriter.

def run_usage(w: ChunkWriter, stop, gpu: int, poll_hz: float) -> None:
    import pynvml as n
    n.nvmlInit()
    h = n.nvmlDeviceGetHandleByIndex(gpu)
    period = int(1e9 / poll_hz) if poll_hz > 0 else 0
    next_t = time.monotonic_ns()
    while not stop.is_set():
        t0 = time.monotonic_ns()
        mw = n.nvmlDeviceGetPowerUsage(h)  # milliwatts
        t1 = time.monotonic_ns()
        w.add("nvml.usage", (t0 + t1) // 2, -1, mw / 1000, t1 - t0)
        if period:
            next_t += period
            sleep_until(next_t)
    n.nvmlShutdown()


def run_fields(w: ChunkWriter, stop, gpu: int, poll_hz: float) -> None:
    import pynvml as n
    n.nvmlInit()
    h = n.nvmlDeviceGetHandleByIndex(gpu)
    ids = {n.NVML_FI_DEV_POWER_INSTANT: "nvml.field_instant", n.NVML_FI_DEV_POWER_AVERAGE: "nvml.field_average"}
    period = int(1e9 / poll_hz) if poll_hz > 0 else 0
    next_t = time.monotonic_ns()
    while not stop.is_set():
        t0 = time.monotonic_ns()
        values = n.nvmlDeviceGetFieldValues(h, list(ids))
        t1 = time.monotonic_ns()
        for v in values:
            if v.nvmlReturn == n.NVML_SUCCESS:  # unsupported fields fail per value, not per call
                w.add(ids[v.fieldId], (t0 + t1) // 2, int(v.timestamp), nvml_value(v.value, v.valueType) / 1000,
                      t1 - t0)
        if period:
            next_t += period
            sleep_until(next_t)
    n.nvmlShutdown()


def run_buffer(w: ChunkWriter, stop, gpu: int, read_every_s: float) -> None:
    """Drain the driver's power sample buffer every `read_every_s`.

    Passing the newest timestamp seen so far returns only newer samples. The first read uses 0,
    so it returns whatever the buffer already held from before the run; filter by time later.
    """
    import pynvml as n
    n.nvmlInit()
    h = n.nvmlDeviceGetHandleByIndex(gpu)
    last_us = 0
    while not stop.is_set():
        try:
            vtype, samples = n.nvmlDeviceGetSamples(h, n.NVML_TOTAL_POWER_SAMPLES, last_us)
        except n.NVMLError as e:
            if e.value != n.NVML_ERROR_NOT_FOUND:  # NOT_FOUND just means no new samples yet
                raise
            samples = []
        t = time.monotonic_ns()
        for s in samples:
            w.add("nvml.buffer", t, int(s.timeStamp), nvml_value(s.sampleValue, vtype) / 1000)
            last_us = max(last_us, int(s.timeStamp))
        time.sleep(read_every_s)
    n.nvmlShutdown()


def run_smi(w: ChunkWriter, stop, gpu: int, interval_ms: int) -> None:
    fields = smi_power_fields()
    cmd = ["nvidia-smi", "-i", str(gpu), f"--query-gpu=timestamp,{','.join(fields)}",
           "--format=csv,noheader,nounits", "-lms", str(interval_ms)]
    if shutil.which("stdbuf"):  # ask for line-buffered output so lines arrive as they are printed
        cmd = ["stdbuf", "-oL", *cmd]
    names = {f: "smi.draw" if f == "power.draw" else "smi." + f.rsplit(".", 1)[1] for f in fields}
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, bufsize=1)
    try:
        for line in proc.stdout:
            t = time.monotonic_ns()
            parsed = parse_smi_line(line, fields)
            if parsed:
                src_us, values = parsed
                for f, watts in values.items():
                    w.add(names[f], t, src_us, watts)
            if stop.is_set():
                break
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def run_fake(w: ChunkWriter, stop, gpu: int, poll_hz: float, update_ms: float = 20.0,
             window_ms: float = 25.0, wave_period_ms: float = 200.0, low_w: float = 150.0,
             high_w: float = 650.0) -> None:
    """A pretend GPU, for testing the analysis against a known answer.

    The true load is a square wave (period `wave_period_ms`, 50% duty). The "sensor" publishes a
    new value every `update_ms`, equal to the boxcar average of the true load over the last
    `window_ms`. Polling it should therefore show an update period of `update_ms`, and the
    square-wave test should show a `window_ms` boxcar.
    """
    period = int(1e9 / poll_hz) if poll_hz > 0 else 0
    t_start = time.monotonic_ns()

    def true_load(t_ms: float) -> float:
        return high_w if (t_ms % wave_period_ms) < wave_period_ms / 2 else low_w

    def sensor(now_ns: int) -> float:
        t_ms = (now_ns - t_start) / 1e6
        t_pub = (t_ms // update_ms) * update_ms  # time of the latest published update
        grid = [t_pub - window_ms + (k + 0.5) * window_ms / 50 for k in range(50)]
        return sum(true_load(x) for x in grid) / len(grid)

    next_t = t_start
    while not stop.is_set():
        t = time.monotonic_ns()
        w.add("fake.sensor", t, -1, sensor(t), 0)
        next_t += period or 1_000_000
        sleep_until(next_t)


RUNNERS = {"smi": run_smi, "usage": run_usage, "fields": run_fields, "buffer": run_buffer, "fake": run_fake}


def _child(source: str, out: str, cpu: int | None, stop, gpu: int, rate: float, flush_s: float) -> None:
    pin_to_cpu(cpu)
    w = ChunkWriter(Path(out), source, flush_s)
    try:
        RUNNERS[source](w, stop, gpu, rate)
    except KeyboardInterrupt:  # Ctrl-C reaches every process in the group; the parent handles it
        pass
    finally:
        w.flush()


# ---------------------------------------------------------------- main

class NvmlUnavailable(RuntimeError):
    pass


def gpu_info(gpu: int) -> dict:
    try:
        import pynvml as n
    except ImportError as e:
        raise NvmlUnavailable(e) from e
    try:
        n.nvmlInit()
    except n.NVMLError as e:  # no driver or no GPU
        raise NvmlUnavailable(e) from e
    try:
        h = n.nvmlDeviceGetHandleByIndex(gpu)
        info = {
            "name": n.nvmlDeviceGetName(h),
            "driver": n.nvmlSystemGetDriverVersion(),
            "nvml": n.nvmlSystemGetNVMLVersion(),
            "power_limit_w": n.nvmlDeviceGetPowerManagementLimit(h) / 1000,
        }
        return {k: (v.decode() if isinstance(v, bytes) else v) for k, v in info.items()}
    finally:
        n.nvmlShutdown()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True, help="output folder (created)")
    ap.add_argument("--sources", default="smi,usage,fields,buffer", help=f"comma list from {SOURCES}")
    ap.add_argument("--gpu", type=int, default=0)
    ap.add_argument("--duration", type=float, default=0, help="seconds; 0 = until Ctrl-C")
    ap.add_argument("--cpus", default="", help="CPUs to pin sources to, in order, e.g. 2,3,4,5")
    ap.add_argument("--poll-hz", type=float, default=0, help="usage/fields/fake poll rate; 0 = as fast as possible")
    ap.add_argument("--smi-ms", type=int, default=10, help="nvidia-smi -lms interval")
    ap.add_argument("--buffer-every", type=float, default=0.1, help="seconds between sample-buffer reads")
    ap.add_argument("--flush", type=float, default=5.0, help="seconds between parquet chunks")
    args = ap.parse_args(argv)

    sources = [s.strip() for s in args.sources.split(",") if s.strip()]
    bad = [s for s in sources if s not in SOURCES]
    if bad:
        ap.error(f"unknown sources {bad}; choose from {SOURCES}")
    cpus = [int(c) for c in args.cpus.split(",") if c.strip()]

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    meta = {"args": vars(args), "sources": sources, "host": platform.node(), "clock_start": clock_pair()}
    if NVML_SOURCES & set(sources) or "smi" in sources:
        try:
            meta["gpu"] = gpu_info(args.gpu)
        except NvmlUnavailable as e:  # say so plainly and stop, instead of a traceback per process
            print(f"[sampler] NVML is not available here ({e}). For a dry run use --sources fake.", file=sys.stderr)
            return 2
    (out / "meta.json").write_text(json.dumps(meta, indent=2))

    ctx = mp.get_context("spawn")  # fresh processes: NVML state must not be inherited through fork
    stop = ctx.Event()
    rates = {"smi": args.smi_ms, "buffer": args.buffer_every}
    procs = []
    for i, s in enumerate(sources):
        cpu = cpus[i] if i < len(cpus) else None
        p = ctx.Process(target=_child, name=f"sampler-{s}",
                        args=(s, str(out), cpu, stop, args.gpu, rates.get(s, args.poll_hz), args.flush))
        p.start()
        procs.append(p)
    print(f"[sampler] {', '.join(sources)} -> {out}", file=sys.stderr)

    try:
        deadline = time.monotonic() + args.duration if args.duration > 0 else None
        while any(p.is_alive() for p in procs):
            if deadline and time.monotonic() >= deadline:
                break
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        for p in procs:
            p.join(timeout=10)
            if p.is_alive():
                p.terminate()
        meta["clock_end"] = clock_pair()
        meta["exit_codes"] = {p.name: p.exitcode for p in procs}
        (out / "meta.json").write_text(json.dumps(meta, indent=2))
    failed = {k: v for k, v in meta["exit_codes"].items() if v}
    if failed:
        print(f"[sampler] sources that failed: {failed}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
