"""Facility plant model: what a controller can actually do to the grid-side power.

Actuators (all behind the meter):

* ``burner_w``  -- extra GPU power on top of the training demand. This is the "power floor /
  power burner" knob that GB200/GB300-class firmware exposes, or filler GEMMs in software.
  It can only *add* power, up to the GPUs' TDP headroom, and every joule is wasted.
* ``battery_w`` -- a facility battery (BESS). Cheap per kWh, but power is limited by C-rate.
* ``cap_w``     -- a supercapacitor / rack energy-storage bank. Expensive per kWh, but it can
  deliver its full energy in about two seconds, so it handles fast swings.

Sign convention for storage: positive = discharging into the site (lowers grid draw),
negative = charging (raises grid draw).

    grid_w = facility_demand_w + burner_w - battery_w - cap_w

The controller never throttles training: compute always gets the power it asks for.
All cost and performance numbers live in ``ASSUMPTIONS`` and are illustrative; change them
in one place.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np

from .traces import Scenario

ASSUMPTIONS = {
    "battery_usd_per_kwh": 300.0,       # power-oriented LFP BESS, installed
    "battery_usd_per_kw": 150.0,
    "battery_max_c_rate": 2.0,          # kW per kWh
    "battery_round_trip_eff": 0.92,
    "cap_usd_per_kwh": 6000.0,          # supercapacitor bank, installed
    "cap_usd_per_kw": 10.0,
    "cap_max_c_rate": 1800.0,           # full discharge in 2 s
    "cap_round_trip_eff": 0.95,
    "capex_years": 10.0,                # straight-line annualisation
    "energy_usd_per_mwh": 60.0,         # price of wasted energy
    "initial_soc_frac": 0.5,
}


@dataclass
class Design:
    battery_kwh: float = 0.0
    battery_kw: float = 0.0
    cap_kwh: float = 0.0
    cap_kw: float = 0.0

    @classmethod
    def from_dict(cls, d: dict | None) -> "Design":
        d = d or {}
        out = cls(**{k: max(0.0, float(d.get(k, 0.0) or 0.0)) for k in asdict(cls()).keys()})
        return out

    def problems(self) -> list[str]:
        p = []
        a = ASSUMPTIONS
        if self.battery_kw > a["battery_max_c_rate"] * self.battery_kwh + 1e-9:
            p.append(f"battery_kw {self.battery_kw:.0f} exceeds C-rate limit "
                     f"{a['battery_max_c_rate']}x battery_kwh ({a['battery_max_c_rate'] * self.battery_kwh:.0f} kW)")
        if self.cap_kw > a["cap_max_c_rate"] * self.cap_kwh + 1e-9:
            p.append(f"cap_kw {self.cap_kw:.0f} exceeds C-rate limit "
                     f"{a['cap_max_c_rate']}x cap_kwh ({a['cap_max_c_rate'] * self.cap_kwh:.0f} kW)")
        return p

    def capex_usd(self) -> float:
        a = ASSUMPTIONS
        return (self.battery_kwh * a["battery_usd_per_kwh"] + self.battery_kw * a["battery_usd_per_kw"]
                + self.cap_kwh * a["cap_usd_per_kwh"] + self.cap_kw * a["cap_usd_per_kw"])

    def to_dict(self) -> dict:
        return {k: round(v, 3) for k, v in asdict(self).items()}


@dataclass
class SimResult:
    grid_w: np.ndarray
    burner_w: np.ndarray
    battery_w: np.ndarray
    cap_w: np.ndarray
    battery_soc_kwh: np.ndarray
    cap_soc_kwh: np.ndarray
    design: Design
    clipped_steps: int        # steps where a command had to be clipped to physical limits
    error: str | None = None


def _num(x) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) else 0.0


class _Store:
    __slots__ = ("cap_kwh", "max_kw", "eta", "soc")

    def __init__(self, cap_kwh: float, max_kw: float, rt_eff: float):
        self.cap_kwh = cap_kwh
        self.max_kw = max_kw
        self.eta = math.sqrt(rt_eff)
        self.soc = ASSUMPTIONS["initial_soc_frac"] * cap_kwh

    def apply(self, p_w: float, dt: float) -> tuple[float, bool]:
        """Apply a power command; returns (actual power, was_clipped)."""
        if self.cap_kwh <= 0 or self.max_kw <= 0:
            return 0.0, p_w != 0.0
        lim = self.max_kw * 1000.0
        p = min(max(p_w, -lim), lim)
        h = dt / 3600.0
        if p > 0:   # discharge
            need = p / 1000.0 * h / self.eta
            if need > self.soc:
                p = self.soc * self.eta / h * 1000.0
                need = self.soc
            self.soc -= need
        elif p < 0:  # charge
            add = -p / 1000.0 * h * self.eta
            room = self.cap_kwh - self.soc
            if add > room:
                p = -room / self.eta / h * 1000.0
                add = room
            self.soc += add
        return p, abs(p - p_w) > 1.0


def visible_events(scn: Scenario, t: float) -> list[dict]:
    return [e for e in scn.events if e["t_announce"] <= t]


def simulate(scn: Scenario, controller, design: Design) -> SimResult:
    """Run a controller over a scenario. ``controller.step(obs) -> dict`` each step."""
    a = ASSUMPTIONS
    n, dt = scn.n, scn.dt
    gpu = scn.gpu_w
    fac = scn.facility_w
    batt = _Store(design.battery_kwh, design.battery_kw, a["battery_round_trip_eff"])
    cap = _Store(design.cap_kwh, design.cap_kw, a["cap_round_trip_eff"])
    out = {k: np.zeros(n) for k in ("grid", "burner", "batt", "cap", "bsoc", "csoc")}
    clipped = 0
    grid_prev = float(fac[0])
    # Pre-sort events by announce time so each step's visible list is a cheap prefix.
    evs = sorted(scn.events, key=lambda e: e["t_announce"])
    ev_ann = [e["t_announce"] for e in evs]
    k = 0
    static = {
        "dt": dt,
        "gpu_max_w": scn.gpu_max_w,
        "base_w": scn.base_w,
        "nameplate_w": scn.nameplate_w,
        "design": design.to_dict(),
    }
    error = None
    for i in range(n):
        t = i * dt
        while k < len(evs) and ev_ann[k] <= t:
            k += 1
        obs = dict(static)
        obs.update(
            t=t,
            gpu_w=float(gpu[i]),
            facility_w=float(fac[i]),
            grid_w_prev=grid_prev,
            battery_soc_kwh=batt.soc,
            cap_soc_kwh=cap.soc,
            events=evs[:k],
        )
        try:
            cmd = controller.step(obs) or {}
        except Exception as exc:  # surfaced to the agent as feedback
            error = f"controller.step raised at t={t:.2f}s: {type(exc).__name__}: {exc}"
            cmd = {}
            for key in out:
                out[key][i:] = np.nan
            break
        b = _num(cmd.get("burner_w", 0.0))
        b_c = min(max(b, 0.0), scn.gpu_max_w - gpu[i])
        p_b, cl1 = batt.apply(_num(cmd.get("battery_w", 0.0)), dt)
        p_c, cl2 = cap.apply(_num(cmd.get("cap_w", 0.0)), dt)
        clipped += int(abs(b_c - b) > 1.0 or cl1 or cl2)
        g = fac[i] + b_c - p_b - p_c
        out["grid"][i], out["burner"][i], out["batt"][i], out["cap"][i] = g, b_c, p_b, p_c
        out["bsoc"][i], out["csoc"][i] = batt.soc, cap.soc
        grid_prev = g
    return SimResult(out["grid"], out["burner"], out["batt"], out["cap"], out["bsoc"], out["csoc"],
                     design, clipped, error)
