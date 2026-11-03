"""Non-LLM baselines the agent has to beat.

1. ``NoControl``       -- what the utility sees today.
2. ``FloorController`` -- the fixed GPU power floor (e.g. the 90% floor studied in
   arXiv:2508.14318): burn power so GPUs never drop below a fraction of TDP.
3. ``LowPassController`` -- the textbook approach: the grid follows a low-pass filtered
   version of demand; the supercapacitor absorbs the fast residual and the battery the
   slow residual, with state-of-charge feedback; an optional floor on top.
   ``grid_search`` tunes it exhaustively -- this is "a well-tuned classical controller".
"""

from __future__ import annotations

import itertools
import math

from .plant import ASSUMPTIONS, Design, simulate
from .traces import Scenario
from .verifier import Spec, evaluate, score


class NoControl:
    def step(self, obs):
        return {}


class FloorController:
    def __init__(self, floor_frac: float):
        self.floor_frac = floor_frac

    def step(self, obs):
        floor = self.floor_frac * obs["gpu_max_w"]
        return {"burner_w": max(0.0, floor - obs["gpu_w"])}


class LowPassController:
    """Two-band split: grid follows a slow low-pass of demand; the battery covers the
    medium band; the supercapacitor covers the fast band (``fast_tau_s``) and anything
    the battery cannot deliver. Both stores get state-of-charge feedback."""

    def __init__(self, tau_s: float, floor_frac: float = 0.0, fast_tau_s: float = 2.0,
                 soc_gain: float = 0.05):
        self.tau = tau_s
        self.fast_tau = fast_tau_s
        self.floor_frac = floor_frac
        self.soc_gain = soc_gain
        self.slow = None
        self.fast = None

    def step(self, obs):
        dt = obs["dt"]
        d = obs["design"]
        burner = max(0.0, self.floor_frac * obs["gpu_max_w"] - obs["gpu_w"])
        load = obs["facility_w"] + burner
        if self.slow is None:
            self.slow = self.fast = load
        pn = obs["nameplate_w"]
        b_err = (obs["battery_soc_kwh"] / d["battery_kwh"] - 0.5) if d["battery_kwh"] > 0 else 0.0
        c_err = (obs["cap_soc_kwh"] / d["cap_kwh"] - 0.5) if d["cap_kwh"] > 0 else 0.0
        # Grid target: slow low-pass, nudged so stored energy drifts back to half full.
        self.slow += dt / (self.tau + dt) * (load - self.slow) + self.soc_gain * b_err * pn * dt / self.tau
        # Medium band reference the battery tracks; the cap recentres onto it.
        self.fast += dt / (self.fast_tau + dt) * (load - self.fast) + self.soc_gain * c_err * pn * dt / self.fast_tau
        resid = load - self.slow                       # >0: storage must discharge
        cap_lim = d["cap_kw"] * 1000.0
        cap_w = max(-cap_lim, min(cap_lim, load - self.fast))   # cap: fast band first
        if d["cap_kwh"] > 0:                                     # ...unless it is empty/full
            frac = obs["cap_soc_kwh"] / d["cap_kwh"]
            if (cap_w > 0 and frac < 0.03) or (cap_w < 0 and frac > 0.97):
                cap_w = 0.0
        b_lim = d["battery_kw"] * 1000.0
        batt_w = max(-b_lim, min(b_lim, resid - cap_w))           # battery: everything else
        if d["battery_kwh"] > 0:
            frac = obs["battery_soc_kwh"] / d["battery_kwh"]
            if (batt_w > 0 and frac < 0.02) or (batt_w < 0 and frac > 0.98):
                batt_w = 0.0
        # Last resort for a shortfall while load is below target: burn rather than dip.
        short = resid - cap_w - batt_w
        if short < 0:
            burner += min(-short, max(0.0, obs["gpu_max_w"] - obs["gpu_w"] - burner))
        return {"burner_w": burner, "cap_w": cap_w, "battery_w": batt_w}


def min_passing_floor(scn: Scenario, spec: Spec, step: float = 0.01) -> tuple[float | None, dict]:
    """Smallest fixed floor that passes the ramp/band/swing checks (ignores overhead cap)."""
    best = (None, None)
    lo, hi = 0.0, 1.0
    # bisection on a monotone-ish property, then confirm
    for _ in range(9):
        mid = (lo + hi) / 2
        rep = evaluate(simulate(scn, FloorController(mid), Design()), scn, spec)
        ok = all(rep["checks"][k] for k in ("ramp", "band_rms", "swing"))
        if ok:
            hi, best = mid, (mid, rep)
        else:
            lo = mid
    if best[0] is None:
        rep = evaluate(simulate(scn, FloorController(1.0), Design()), scn, spec)
        return (1.0, rep) if all(rep["checks"][k] for k in ("ramp", "band_rms", "swing")) else (None, rep)
    f = math.ceil(best[0] / step) * step
    rep = evaluate(simulate(scn, FloorController(f), Design()), scn, spec)
    return f, rep


def grid_search(scn: Scenario, spec: Spec, *, quick: bool = False, progress=None) -> dict:
    """Exhaustive search over the classical controller family. Returns best + all points."""
    a = ASSUMPTIONS
    taus = [5.0, 15.0, 40.0] if quick else [3.0, 8.0, 20.0, 45.0, 90.0]
    floors = [0.0, 0.6, 0.8] if quick else [0.0, 0.5, 0.65, 0.8, 0.9]
    caps = [0.0, 3.0, 8.0] if quick else [0.0, 2.0, 5.0, 10.0]
    batts = [0.0, 5000.0] if quick else [0.0, 1000.0, 2500.0, 4500.0, 6000.0]
    points = []
    best = None
    combos = list(itertools.product(taus, floors, caps, batts))
    for n, (tau, fl, ck, bk) in enumerate(combos):
        design = Design(battery_kwh=bk, battery_kw=a["battery_max_c_rate"] * bk,
                        cap_kwh=ck, cap_kw=a["cap_max_c_rate"] * ck)
        rep = evaluate(simulate(scn, LowPassController(tau, fl), design), scn, spec)
        pt = {"params": {"tau_s": tau, "floor_frac": fl}, "design": design.to_dict(),
              "passed": rep["passed"], "metrics": rep.get("metrics", {}), "cost": rep.get("cost", {})}
        points.append(pt)
        if rep["passed"] and (best is None or score(rep) < score(best["report"])):
            best = {"params": pt["params"], "report": rep}
        if progress:
            progress(n + 1, len(combos))
    return {"best": best, "points": points, "n_evaluated": len(combos)}


def run_baselines(scn: Scenario, spec: Spec, *, quick: bool = False, progress=None,
                  cache_dir: str | None = "runs/.cache") -> dict:
    """All baselines; cached on disk by (scenario, spec, quick) because grid search takes minutes."""
    import hashlib
    import json
    from pathlib import Path
    key = hashlib.sha256(json.dumps([scn.name, scn.n, spec.to_dict(), quick, _VERSION],
                                    sort_keys=True, default=str).encode()).hexdigest()[:16]
    path = Path(cache_dir) / f"baselines-{key}.json" if cache_dir else None
    if path and path.exists():
        return json.loads(path.read_text())
    out = _run_baselines(scn, spec, quick=quick, progress=progress)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, default=float))
    return out


_VERSION = 3  # bump when baseline logic changes, to invalidate caches (v3: verifier metrics/evaluate fixes)


def _run_baselines(scn: Scenario, spec: Spec, *, quick: bool = False, progress=None) -> dict:
    none_rep = evaluate(simulate(scn, NoControl(), Design()), scn, spec)
    floor_f, floor_rep = min_passing_floor(scn, spec)
    gs = grid_search(scn, spec, quick=quick, progress=progress)
    return {
        "no_control": none_rep,
        "fixed_floor": {"floor_frac": floor_f, "report": floor_rep},
        "grid_search": gs,
    }
