"""Grid-compliance verifier and cost model.

The verifier is deterministic and does not involve any model: an LLM can propose a
controller, but only this code decides whether it passes.

Checks (all expressed as fractions of facility nameplate, so a spec scales to any site):

* ramp      -- max |P(t + w) - P(t)| / w over the trace, w = ``ramp_window_s``
* band_rms  -- RMS of grid power after a 4th-order Butterworth band-pass
               [band_lo_hz, band_hi_hz], taken over sliding windows; worst window counts
* swing     -- max peak-to-trough inside any ``swing_window_s`` window
* overhead  -- extra energy drawn vs. the uncontrolled site, including storage losses and
               any net change in state of charge
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from scipy.signal import butter, sosfiltfilt, welch

from .plant import ASSUMPTIONS, Design, SimResult
from .traces import Scenario


@dataclass
class Spec:
    name: str = "Illustrative large-load spec"
    ramp_window_s: float = 1.0
    ramp_max_frac_per_s: float = 0.02
    band_lo_hz: float = 0.1
    band_hi_hz: float = 20.0
    band_rms_max_frac: float = 0.005
    band_window_s: float = 60.0
    swing_window_s: float = 10.0
    swing_max_frac: float | None = None      # optional; many specs omit it
    overhead_max_frac: float = 0.10
    source_excerpt: str = ""

    @classmethod
    def from_dict(cls, d: dict) -> "Spec":
        fields = asdict(cls()).keys()
        return cls(**{k: d[k] for k in fields if k in d})

    def to_dict(self) -> dict:
        return asdict(self)

    def validate(self, fs: float) -> list[str]:
        p = []
        if not (0 < self.band_lo_hz < self.band_hi_hz):
            p.append("band_lo_hz must be positive and below band_hi_hz")
        if self.band_hi_hz >= fs / 2:
            p.append(f"band_hi_hz {self.band_hi_hz} is at/above Nyquist ({fs / 2} Hz) for this scenario")
        for k in ("ramp_max_frac_per_s", "band_rms_max_frac", "swing_max_frac", "overhead_max_frac"):
            v = getattr(self, k)
            if v is not None and not (0 < v < 1.5):
                p.append(f"{k} looks wrong: {getattr(self, k)}")
        return p


def _windows(x: np.ndarray, w: int):
    from numpy.lib.stride_tricks import sliding_window_view
    return sliding_window_view(x, w)


def band_filter(x: np.ndarray, fs: float, lo: float, hi: float) -> np.ndarray:
    hi = min(hi, 0.45 * fs)
    sos = butter(4, [lo, hi], btype="bandpass", fs=fs, output="sos")
    return sosfiltfilt(sos, x - x.mean())


def metrics(grid_w: np.ndarray, scn: Scenario, spec: Spec) -> dict:
    fs, pn = scn.fs, scn.nameplate_w
    out = {}
    w = max(1, int(round(spec.ramp_window_s * fs)))
    d = np.abs(grid_w[w:] - grid_w[:-w]) / (w / fs)   # actual sampled window, not the requested one
    i = int(np.argmax(d))
    out["ramp_max_frac_per_s"] = float(d[i] / pn)
    out["ramp_worst_t"] = round(i / fs, 2)

    bp = band_filter(grid_w, fs, spec.band_lo_hz, spec.band_hi_hz)
    # No edge trim: sosfiltfilt pads the signal, and trimming would exempt the
    # first/last seconds of the trace from a spec that allows no such exemption.
    bw = max(2, int(round(spec.band_window_s * fs)))
    if len(bp) > bw:
        step = max(1, int(fs))  # 1 s stride
        rms_w = np.sqrt((_windows(bp ** 2, bw)[::step]).mean(axis=1))
        j = int(np.argmax(rms_w))
        out["band_rms_max_frac"] = float(rms_w[j] / pn)
        out["band_rms_worst_t"] = round(j * step / fs, 1)
    else:
        out["band_rms_max_frac"] = float(np.sqrt((bp ** 2).mean()) / pn)
        out["band_rms_worst_t"] = 0.0

    sw = max(2, int(round(spec.swing_window_s * fs)))
    win = _windows(grid_w, sw)[:: max(1, int(fs / 5))]
    p2p = win.max(axis=1) - win.min(axis=1)
    k = int(np.argmax(p2p))
    out["swing_max_frac"] = float(p2p[k] / pn)
    out["swing_worst_t"] = round(k * max(1, int(fs / 5)) / fs, 1)
    return out


def psd(grid_w: np.ndarray, fs: float) -> tuple[np.ndarray, np.ndarray]:
    f, p = welch(grid_w - grid_w.mean(), fs=fs, nperseg=min(len(grid_w), int(120 * fs)))
    return f, p


def evaluate(sim: SimResult, scn: Scenario, spec: Spec) -> dict:
    """Full report for one controller run: metrics, pass/fail, cost, diagnostics."""
    design = sim.design
    rep: dict = {"design": design.to_dict()}
    problems = list(design.problems())
    if sim.error:
        problems.append(sim.error)
    if np.isnan(sim.grid_w).any():
        rep.update(passed=False, problems=problems, metrics={}, cost={})
        return rep
    m = metrics(sim.grid_w, scn, spec)
    a = ASSUMPTIONS
    h = scn.dt / 3600.0
    e_fac = float(scn.facility_w.sum() * h / 1000.0)           # kWh
    e_grid = float(sim.grid_w.sum() * h / 1000.0)
    d_soc = 0.0
    # SoC arrays are recorded after each step, so index 0 is not the starting
    # inventory: the plant starts every store at initial_soc_frac (plant._Store).
    if design.battery_kwh > 0:
        d_soc += ASSUMPTIONS["initial_soc_frac"] * design.battery_kwh - float(sim.battery_soc_kwh[-1])
    if design.cap_kwh > 0:
        d_soc += ASSUMPTIONS["initial_soc_frac"] * design.cap_kwh - float(sim.cap_soc_kwh[-1])
    overhead = (e_grid + d_soc - e_fac) / e_fac
    m["overhead_frac"] = float(overhead)
    m["burner_energy_frac"] = float(sim.burner_w.sum() * h / 1000.0 / e_fac)

    checks = {
        "ramp": m["ramp_max_frac_per_s"] <= spec.ramp_max_frac_per_s,
        "band_rms": m["band_rms_max_frac"] <= spec.band_rms_max_frac,
        "swing": spec.swing_max_frac is None or m["swing_max_frac"] <= spec.swing_max_frac,
        "overhead": overhead <= spec.overhead_max_frac,
        "design_limits": not design.problems(),
    }
    mean_mw = float(scn.facility_w.mean()) / 1e6
    energy_cost = max(0.0, overhead) * mean_mw * 8760 * a["energy_usd_per_mwh"]
    capex_yr = design.capex_usd() / a["capex_years"]
    rep.update(
        passed=bool(all(checks.values()) and not sim.error),
        checks={k: bool(v) for k, v in checks.items()},
        metrics={k: (round(v, 6) if isinstance(v, float) else v) for k, v in m.items()},
        margins={  # >1 means inside the limit
            "ramp": round(spec.ramp_max_frac_per_s / max(m["ramp_max_frac_per_s"], 1e-12), 3),
            "band_rms": round(spec.band_rms_max_frac / max(m["band_rms_max_frac"], 1e-12), 3),
            "swing": (round(spec.swing_max_frac / max(m["swing_max_frac"], 1e-12), 3)
                      if spec.swing_max_frac is not None else None),
        },
        cost={
            "energy_usd_per_yr": round(energy_cost),
            "capex_usd": round(design.capex_usd()),
            "capex_usd_per_yr": round(capex_yr),
            "total_usd_per_yr": round(energy_cost + capex_yr),
        },
        clipped_steps=sim.clipped_steps,
        problems=problems,
    )
    return rep


def score(rep: dict) -> float:
    """Lower is better; failing runs are infinitely bad."""
    return rep["cost"]["total_usd_per_yr"] if rep.get("passed") else float("inf")
