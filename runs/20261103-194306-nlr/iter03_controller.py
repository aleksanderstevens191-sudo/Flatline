import math

DESIGN = {"battery_kwh": 800.0, "battery_kw": 1600.0, "cap_kwh": 50.0, "cap_kw": 9000.0}

def _soft(power, soc_frac):
    # Smoothly fade discharge as SoC->2% and charge as SoC->98%
    if power > 0.0:
        f = (soc_frac - 0.02) / 0.15
    elif power < 0.0:
        f = (0.98 - soc_frac) / 0.15
    else:
        return 0.0
    if f > 1.0:
        f = 1.0
    elif f < 0.0:
        f = 0.0
    # smoothstep for gentler onset
    f = f * f * (3.0 - 2.0 * f)
    return power * f

class Controller:
    def __init__(self):
        self.target = None
        self.f1 = None
        self.f2 = None
        self.batt_f = 0.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        gpu_w = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        headroom = gpu_max - gpu_w
        if headroom < 0.0:
            headroom = 0.0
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
            self.target = fac
            self.f1 = fac
            self.f2 = fac
            self.batt_f = 0.0

        tau_f = 10.0
        a_f = dt / (tau_f + dt)
        self.f1 += a_f * (fac - self.f1)
        self.f2 += a_f * (self.f1 - self.f2)
        desired = self.f2

        next_kind = None; next_t = None; last_down_age = 1e9
        for e in (obs.get("events") or []):
            try:
                te = float(e.get("t", 1e18))
            except Exception:
                continue
            k = e.get("kind", "")
            if te > t:
                if next_t is None or te < next_t:
                    next_t = te; next_kind = k
            elif k in ("job_end", "pause_start"):
                age = t - te
                if age < last_down_age:
                    last_down_age = age

        rate = 0.012 * nameplate
        pre_up = False
        if next_kind in ("job_start", "pause_end") and next_t is not None:
            anticip = 12.1e6
            if anticip > self.target:
                t_needed = (anticip - self.target) / rate
                if (next_t - t) <= t_needed + 1.0:
                    desired = anticip
                    pre_up = True
        transient = pre_up or (last_down_age < 120.0)

        err_wh = (0.5 * bkwh - bsoc) * 1000.0 + (0.5 * ckwh - csoc) * 1000.0
        bias = err_wh / 300.0
        if bias > 200e3: bias = 200e3
        elif bias < -200e3: bias = -200e3
        desired += bias

        max_delta = rate * dt
        d = desired - self.target
        if d > max_delta: d = max_delta
        elif d < -max_delta: d = -max_delta
        self.target += d

        need = fac - self.target

        # Frequency split: battery low-frequency, cap the rest
        tau_b = 3.0
        a_b = dt / (tau_b + dt)
        self.batt_f += a_b * (need - self.batt_f)
        batt = self.batt_f
        cap = need - batt

        # Re-centre cap SoC onto battery (stronger when far from centre)
        if ckwh > 0:
            dev = cfrac - 0.5
            tau_c = 12.0 if (dev > 0.3 or dev < -0.3) else 35.0
            corr = dev * ckwh * 1000.0 / tau_c
            if corr > 900e3: corr = 900e3
            elif corr < -900e3: corr = -900e3
            cap += corr
            batt -= corr

        # In step transients, do not waste storage energy absorbing the
        # big level shift: cap charging hard, burner carries the rest.
        if transient and need < 0.0:
            if cap < -200e3: cap = -200e3
            if batt < -200e3: batt = -200e3

        # Battery power clamp, overflow to cap
        if batt > bkw: cap += batt - bkw; batt = bkw
        elif batt < -bkw: cap += batt + bkw; batt = -bkw
        # Cap power clamp
        if cap > ckw: cap = ckw
        elif cap < -ckw: cap = -ckw

        # Soft SoC derating: cap first, overflow to battery, then burner
        cap2 = _soft(cap, cfrac)
        batt = batt + (cap - cap2)
        cap = cap2
        if batt > bkw: batt = bkw
        elif batt < -bkw: batt = -bkw
        batt2 = _soft(batt, bfrac)
        cap = cap + (batt - batt2)
        if cap > ckw: cap = ckw
        elif cap < -ckw: cap = -ckw
        batt = batt2
        # Re-soft cap after battery overflow (no hard cutoffs anywhere)
        cap = _soft(cap, cfrac)

        burner = 0.0
        residual = need - batt - cap
        if residual < 0.0:
            burner = -residual
            if burner > headroom: burner = headroom
            if burner < 0.0: burner = 0.0

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
