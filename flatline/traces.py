"""Power traces for AI training clusters.

Two sources:

* ``nlr``  -- a *measured* trace: 64 H100 GPUs fine-tuning Llama-2-70B, sampled at 5 Hz
  (NREL/NLR "Dataset of Generative AI Workload Power Profiles", CC BY 4.0). Across the
  16 nodes the per-node power has a pairwise correlation of ~1.00 -- the whole job swings
  in lockstep -- so we scale it up to a large cluster by multiplying, which is the worst
  case a utility has to plan for.
* ``fast`` -- a synthetic overlay of the sub-second compute/communicate alternation
  described in arXiv:2508.14318 (Microsoft/OpenAI/NVIDIA, 2025). The 5 Hz measured trace
  cannot show content above 2.5 Hz, so this mode is how we exercise the 2.5-20 Hz part of
  a utility spec. It is labelled synthetic everywhere it is used.

A ``Scenario`` also carries *scheduler announcements*: events that a training framework or
job scheduler knows before they happen (job start, job end, evaluation/checkpoint pauses).
Controllers see an event only once its announcement time has passed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
NLR_CSV = DATA_DIR / "nlr_llama2_70b_lora_16node_5hz.csv"

# Measured workloads. Window: default crop, seconds of the original trace (None = to the end).
WORKLOADS = {
    "nlr": {"csv": NLR_CSV, "window": (200.0, 2074.0),
            "source": "NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100",
            "label": "Llama-2-70B fine-tune"},
    "sd": {"csv": DATA_DIR / "nlr_sd_16node_5hz.csv", "window": (40.0, None),
           "source": "NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100",
           "label": "Stable Diffusion training"},
}
SCENARIOS = ("nlr", "nlr+fast", "sd", "sd+fast")

H100_TDP_W = 700.0


@dataclass
class Scenario:
    name: str
    fs: float                      # samples per second
    gpu_w: np.ndarray              # cluster GPU power demand (W) at each step
    n_gpus: int
    gpu_tdp_w: float
    base_w: float                  # non-GPU IT load (CPU, network, storage), constant
    events: list[dict] = field(default_factory=list)
    source: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def dt(self) -> float:
        return 1.0 / self.fs

    @property
    def n(self) -> int:
        return len(self.gpu_w)

    @property
    def t(self) -> np.ndarray:
        return np.arange(self.n) / self.fs

    @property
    def facility_w(self) -> np.ndarray:
        return self.gpu_w + self.base_w

    @property
    def gpu_max_w(self) -> float:
        return self.n_gpus * self.gpu_tdp_w

    @property
    def nameplate_w(self) -> float:
        return self.gpu_max_w + self.base_w

    def summary(self) -> dict:
        f = self.facility_w
        return {
            "name": self.name,
            "source": self.source,
            "fs_hz": self.fs,
            "duration_s": round(self.n / self.fs, 1),
            "n_gpus": self.n_gpus,
            "gpu_tdp_w": self.gpu_tdp_w,
            "nameplate_mw": round(self.nameplate_w / 1e6, 3),
            "facility_mean_mw": round(float(f.mean()) / 1e6, 3),
            "facility_min_mw": round(float(f.min()) / 1e6, 3),
            "facility_max_mw": round(float(f.max()) / 1e6, 3),
            "events": self.events,
            "notes": self.notes,
        }


def _load_per_gpu(workload: str = "nlr") -> tuple[np.ndarray, np.ndarray]:
    raw = np.loadtxt(WORKLOADS[workload]["csv"], delimiter=",", comments="#", skiprows=3)
    return raw[:, 0], raw[:, 1]


_load_nlr_per_gpu = _load_per_gpu  # backwards-compatible name


def _detect_events(t: np.ndarray, per_gpu: np.ndarray, lead_s: float) -> list[dict]:
    """Find job start, job end and evaluation pauses in the measured trace.

    These are things the job scheduler / training loop knows in advance, so we publish
    them to controllers ``lead_s`` seconds before they happen.
    """
    dt = t[1] - t[0]
    idle = np.percentile(per_gpu, 5)
    busy = np.percentile(per_gpu, 90)
    thresh = idle + 0.5 * (busy - idle)
    on = per_gpu > thresh
    start = int(np.argmax(on))
    end = int(len(on) - np.argmax(on[::-1]) - 1)
    events = [
        {"kind": "job_start", "t": round(float(t[start]), 1)},
        {"kind": "job_end", "t": round(float(t[end]), 1)},
    ]
    # Evaluation / checkpoint pauses: 10 s rolling mean well below the training mean.
    w = max(1, int(round(10.0 / dt)))
    train = per_gpu[start:end]
    roll = np.convolve(train, np.ones(w) / w, mode="same")
    level = np.median(roll)
    low = roll < level - 0.12 * (level - idle)
    i = 0
    while i < len(low):
        if low[i]:
            j = i
            while j < len(low) and low[j]:
                j += 1
            if (j - i) * dt >= 3.0 and i > w and j < len(low) - w:
                events.append({"kind": "pause_start", "t": round(float(t[start + i]), 1)})
                events.append({"kind": "pause_end", "t": round(float(t[start + j]), 1)})
            i = j
        else:
            i += 1
    for e in events:
        e["t_announce"] = round(max(0.0, e["t"] - lead_s), 1)
    return sorted(events, key=lambda e: e["t"])


def _fast_overlay(n: int, fs: float, rng: np.random.Generator, period_s: float = 1.8,
                  comm_frac: float = 0.30, depth: float = 0.45) -> np.ndarray:
    """Multiplicative sub-second compute/communicate square wave (synthetic)."""
    t = np.arange(n) / fs
    jitter = 1.0 + 0.03 * rng.standard_normal(int(t[-1] / (0.85 * period_s)) + 4)
    edges = np.concatenate([[0.0], np.cumsum(period_s * jitter)])
    phase = np.zeros(n)
    k = np.searchsorted(edges, t, side="right") - 1
    frac = (t - edges[k]) / (edges[k + 1] - edges[k])
    phase[frac > 1.0 - comm_frac] = 1.0
    # ~60 ms first-order edges, as GPUs do not step instantaneously
    a = np.exp(-1.0 / (0.06 * fs))
    out = np.empty(n)
    acc = phase[0]
    for i in range(n):
        acc = a * acc + (1 - a) * phase[i]
        out[i] = acc
    return 1.0 - depth * out


def load_scenario(name: str = "nlr", *, n_gpus: int = 16384, fs: float = 50.0,
                  window_s: tuple[float, float | None] | None | str = "default",
                  base_frac: float = 0.20, lead_s: float = 90.0, seed: int = 7) -> Scenario:
    """Build a cluster-scale scenario.

    name: "<workload>" (measured) or "<workload>+fast" (measured slow dynamics with the
    synthetic sub-second overlay applied during training). Workloads: "nlr" (Llama-2-70B
    LoRA) and "sd" (Stable Diffusion), both measured on 64 H100s by NREL/NLR.
    window_s: crop in seconds of the original trace; "default" uses the workload's own crop
    (job start through job end), ``None`` keeps everything.
    """
    if name not in SCENARIOS:
        raise ValueError(f"unknown scenario {name!r}; choose from {SCENARIOS}")
    workload = name.split("+")[0]
    w = WORKLOADS[workload]
    t_src, per_gpu = _load_per_gpu(workload)
    events = _detect_events(t_src, per_gpu, lead_s)
    if window_s == "default":
        window_s = w["window"]
    if window_s is not None:
        lo, hi = window_s
        hi = float(t_src[-1]) if hi is None else hi
        m = (t_src >= lo) & (t_src <= hi)
        t_src, per_gpu = t_src[m] - lo, per_gpu[m]
        events = [dict(e, t=round(e["t"] - lo, 1), t_announce=round(max(0.0, e["t_announce"] - lo), 1))
                  for e in events if lo <= e["t"] <= hi]
    t_new = np.arange(0.0, t_src[-1], 1.0 / fs)
    per = np.interp(t_new, t_src, per_gpu)   # linear upsampling 5 Hz -> fs
    notes = [
        "Measured 5 Hz trace of 64 H100s scaled to the cluster size, assuming the whole "
        "cluster swings in lockstep (measured cross-node correlation ~1.00).",
        "Linear upsampling from 5 Hz: no measured content above 2.5 Hz.",
        f"Non-GPU IT load modelled as a constant {base_frac:.0%} of GPU nameplate.",
        f"Scheduler events published {lead_s:.0f} s before they happen.",
    ]
    if name.endswith("+fast"):
        rng = np.random.default_rng(seed)
        idle = np.percentile(per, 5)
        overlay = _fast_overlay(len(per), fs, rng)
        busy = np.clip((per - idle) / (np.percentile(per, 95) - idle), 0, 1)
        per = per * (1 - busy * (1 - overlay))
        notes.append("SYNTHETIC: 1.8 s compute/communicate square wave (45% depth, 30% "
                     "comm duty) overlaid during training, after arXiv:2508.14318.")
    gpu_max = n_gpus * H100_TDP_W
    return Scenario(
        name=name,
        fs=fs,
        gpu_w=per * n_gpus,
        n_gpus=n_gpus,
        gpu_tdp_w=H100_TDP_W,
        base_w=base_frac * gpu_max,
        events=events,
        source=w["source"],
        notes=notes,
    )
