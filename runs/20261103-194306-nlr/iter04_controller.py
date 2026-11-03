import math

DESIGN = {"battery_kwh": 900.0, "battery_kw": 1800.0, "cap_kwh": 80.0, "cap_kw": 9000.0}

def _soft(power, soc_frac):
    if power > 0.0:
        f = (soc_frac - 0.02) / 0.15
    elif power < 0.0:
        f = (0.98 - soc_frac) / 0.15
    else:
        return 0.0
    if f > 1.0: f = 1.0
    elif f < 0.0: f = 0.0
    f = f * f * (3.0 - 2.0 * f)
    return power * f

def _clamp(x, lo, hi):
    return lo if x < lo else (hi if x > hi else x)

class Controller:
    def __init__(self):
        self.target = None
        self.f1 = None
        self.f2 = None
        self.batt_f = 0.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1: dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        gpu_w = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        headroom = gpu_max - gpu_w
        if headroom < 0.0: headroom = 0.0
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        design = obs.get("design") or DESIGN
        bkwh = float(design.get("battery_kwh", DESIGN["battery_kwh"]))
        bkw = float(design.get("battery_kw", DESIGN["battery_kw"])) * 1000.0
        ckwh = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
        ckw = float(design.get("cap_kw", DESIGN["cap_kw"])) * 1000.0
        bsoc = float(obs.get("battery_soc_kwh", 0.5 * bkwh))
        csoc = float(obs.get("cap_soc_kwh", 0.5 * ckwh))
        bfrac = bsoc / bkwh if bkwh > 0 else 0.5
        cfrac = csoc / ckwh if ckwh > 0 else 0.5

        if self.target is None:
            self.target = fac; self.f1 = fac; self.f2 = fac; self.batt_f = 0.0

        tau_f = 12.0
        a_f = dt / (tau_f + dt)
        self.f1 += a_f * (fac - self.f1)
        self.f2 += a_f * (self.f1 - self.f2)
        desired = self.f2

        next_kind = None; next_t = None; last_down_age = 1e9
        for e in (obs.get("events") or []):
            try: te = float(e.get("t", 1e18))
            except Exception: continue
            k = e.get("kind", "")
            if te > t:
                if next_t is None or te < next_t: next_t = te; next_kind = k
            elif k in ("job_end", "pause_start"):
                age = t - te
                if age < last_down_age: last_down_age = age

        rate = 0.013 * nameplate
        pre_up = False
        if next_kind in ("job_start", "pause_end") and next_t is not None:
            anticip = 11.0e6
            if anticip > self.target:
                t_needed = (anticip - self.target) / rate
                if (next_t - t) <= t_needed + 1.0:
                    desired = anticip; pre_up = True
        transient = pre_up or (last_down_age < 120.0)

        err_wh = (0.5 * bkwh - bsoc) * 1000.0 + (0.5 * ckwh - csoc) * 1000.0
        bias = _clamp(err_wh / 300.0, -200e3, 200e3)
        desired += bias

        self.target += _clamp(desired - self.target, -rate * dt, rate * dt)
        need = fac - self.target

        # Low-frequency battery share, with anti-windup: the filter state
        # is clamped to the battery's real power range at all times.
        a_b = dt / (2.5 + dt)
        self.batt_f += a_b * (need - self.batt_f)
        self.batt_f = _clamp(self.batt_f, -bkw, bkw)
        batt = self.batt_f
        cap = need - batt

        # Re-centre cap SoC onto battery
        if ckwh > 0:
            dev = cfrac - 0.5
            tau_c = 12.0 if (dev > 0.3 or dev < -0.3) else 35.0
            corr = _clamp(dev * ckwh * 1000.0 / tau_c, -900e3, 900e3)
            cap += corr; batt -= corr

        # In step transients, limit storage charging; burner absorbs rest
        if transient and need < 0.0:
            if cap < -250e3: cap = -250e3
            if batt < -250e3: batt = -250e3

        # Clamp battery, overflow to cap; clamp cap, overflow BACK to battery
        if batt > bkw: cap += batt - bkw; batt = bkw
        elif batt < -bkw: cap += batt + bkw; batt = -bkw
        if cap > ckw: batt = _clamp(batt + (cap - ckw), -bkw, bkw); cap = ckw
        elif cap < -ckw: batt = _clamp(batt + (cap + ckw), -bkw, bkw); cap = -ckw

        # Soft SoC derating with overflow shifting (no hard cutoffs)
        cap2 = _soft(cap, cfrac)
        batt = _clamp(batt + (cap - cap2), -bkw, bkw); cap = cap2
        batt2 = _soft(batt, bfrac)
        cap = _clamp(cap + (batt - batt2), -ckw, ckw); batt = batt2
        cap = _soft(cap, cfrac)

        # Sync filter state to actual battery output (anti-windup)
        self.batt_f = batt

        burner = 0.0
        residual = need - batt - cap
        if residual < 0.0:
            burner = -residual
            if burner > headroom: burner = headroom
            if burner < 0.0: burner = 0.0

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
