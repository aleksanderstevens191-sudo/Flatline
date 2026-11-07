"""Training-step markers from CUDA events, mapped onto the host's time.monotonic_ns() axis.

Why events and not torch.cuda.synchronize() every step: see DECISIONS.md (2026-11-06).

Use inside the training loop:

    marker = StepMarker("traces/run1/steps.parquet", reanchor_every=500)
    for step in range(n):
        ...forward, backward, optimizer.step()...
        marker.mark(step)          # records an event on the current stream; never blocks
    marker.close()                 # one sync, then writes the file

How the time mapping works:
  * An anchor is one synchronize(), then a monotonic_ns() reading, then an event recorded at once.
    The stream is empty at that moment, so the event runs within microseconds of the reading.
  * A step event's host time is anchor_ns + anchor_event.elapsed_time(step_event) * 1e6.
  * elapsed_time() returns float32 milliseconds, so precision degrades with distance from the
    anchor (about 0.06 ms at 1,000 s). Each step is measured from the most recent anchor.
  * Re-anchoring costs one sync, so the step right after an anchor is flagged (`after_anchor`) and
    can be dropped from analysis. Comparing each anchor against the time predicted from the first
    one measures drift between the GPU's event clock and the host clock (written to anchors).
"""

from __future__ import annotations

import time
from pathlib import Path

import pandas as pd


def event_to_host_ns(anchor_host_ns: int, elapsed_ms: float) -> int:
    """Host monotonic time of an event that ran `elapsed_ms` after an anchor event."""
    return anchor_host_ns + round(elapsed_ms * 1e6)


class StepMarker:
    def __init__(self, path: str | Path, reanchor_every: int = 500, drain_every: int = 100):
        import torch

        self.torch = torch
        self.path = Path(path)
        self.reanchor_every = reanchor_every
        self.drain_every = drain_every
        self.anchors: list[tuple[int, object]] = []   # (host_ns, event)
        self.pending: list[tuple[int, int, bool, object]] = []  # (step, anchor index, after_anchor, event)
        self.rows: list[tuple[int, int, bool]] = []   # (step, host_ns, after_anchor)
        self._anchor()
        self.just_anchored = False  # the first anchor is before training starts, so it costs nothing

    def _anchor(self) -> None:
        self.torch.cuda.synchronize()
        host_ns = time.monotonic_ns()
        ev = self.torch.cuda.Event(enable_timing=True)
        ev.record()
        self.anchors.append((host_ns, ev))
        self.just_anchored = True

    def mark(self, step: int) -> None:
        """Mark the end of `step`. Call after optimizer.step(). Does not block."""
        ev = self.torch.cuda.Event(enable_timing=True)
        ev.record()
        self.pending.append((step, len(self.anchors) - 1, self.just_anchored, ev))
        self.just_anchored = False
        if self.reanchor_every and step > 0 and step % self.reanchor_every == 0:
            self._anchor()
        if self.drain_every and step % self.drain_every == 0:
            self._drain(block=False)

    def _drain(self, block: bool) -> None:
        """Convert finished events to host times. query() checks without waiting."""
        keep = []
        for step, a, after_anchor, ev in self.pending:
            if block or ev.query():
                anchor_ns, anchor_ev = self.anchors[a]
                self.rows.append((step, event_to_host_ns(anchor_ns, anchor_ev.elapsed_time(ev)), after_anchor))
            else:
                keep.append((step, a, after_anchor, ev))
        self.pending = keep

    def close(self) -> pd.DataFrame:
        self.torch.cuda.synchronize()
        self._drain(block=True)
        steps = pd.DataFrame(self.rows, columns=["step", "host_ns", "after_anchor"]).sort_values("step")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        steps.to_parquet(self.path, index=False)

        # drift: where anchor k "should" be according to anchor 0's event clock vs where the host saw it
        h0, e0 = self.anchors[0]
        drift = [(k, h, event_to_host_ns(h0, e0.elapsed_time(e)) - h) for k, (h, e) in enumerate(self.anchors)]
        pd.DataFrame(drift, columns=["anchor", "host_ns", "drift_ns"]).to_parquet(
            self.path.with_name(self.path.stem + "_anchors.parquet"), index=False)
        return steps
