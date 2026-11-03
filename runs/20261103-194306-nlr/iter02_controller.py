import math

DESIGN = {"battery_kwh": 200.0, "battery_kw": 400.0, "cap_kwh": 12.0, "cap_kw": 6000.0}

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

        if self.target is None:
            self.target = fac
            self.f1 = fac
            self.f2 = fac
            self.batt_f = 0.0

        # Strong 2-pole smoothing of facility load (grid reference shape)
        tau_f = 8.0
        a_f = dt / (tau_f + dt)
        self.f1 += a_f * (fac - self.f1)
        self.f2 += a_f * (self.f1 - self.f2)
        desired = self.f2

        # Parse events: nearest future, most recent past
        next_kind = None; next_t = None
        last_down_age = 1e9; last_up_age = 1e9
        for e in (obs.get("events") or []):
            try:
                te = float(e.get("t", 1e18))
            except Exception:
                continue
            k = e.get("kind", "")
            if te > t:
                if next_t is None or te < next_t:
                    next_t = te; next_kind = k
            else:
                age = t - te
                if k in ("job_end", "pause_start") and age < last_down_age:
                    last_down_age = age
                if k in ("job_start", "pause_end") and age < last_up_age:
                    last_up_age = age

        rate = 0.0125 * nameplate
        pre_up = False
        if next_kind in ("job_start", "pause_end") and next_t is not None:
            anticip = 12.1e6
            if anticip > self.target:
                t_needed = (anticip - self.target) / rate
                if (next_t - t) <= t_needed + 1.0:
                    desired = anticip
                    pre_up = True
        # step-down transient: shortly after a down event (or huge negative need)
        down_transient = last_down_age < 90.0

        # Slow SoC restoration via small grid bias
        err_wh = (0.5 * bkwh - bsoc) * 1000.0 + (0.5 * ckwh - csoc) * 1000.0
        bias = err_wh / 300.0
        if bias > 200e3: bias = 200e3
        elif bias < -200e3: bias = -200e3
        desired += bias

        # Rate-limit grid target
        max_delta = rate * dt
        d = desired - self.target
        if d > max_delta: d = max_delta
        elif d < -max_delta: d = -max_delta
        self.target += d

        need = fac - self.target  # >0 discharge, <0 charge/burner

        # Battery = low-frequency part of need; cap = fast remainder
        tau_b = 4.0
        a_b = dt / (tau_b + dt)
        self.batt_f += a_b * (need - self.batt_f)
        batt = self.batt_f
        cap = need - batt

        # Re-centre cap SoC onto battery (keeps total need unchanged)
        if ckwh > 0:
            corr = (csoc - 0.5 * ckwh) * 1000.0 / 25.0  # W
            if corr > 400e3: corr = 400e3
            elif corr < -400e3: corr = -400e3
            cap += corr
            batt -= corr

        burner = 0.0
        if need < 0.0 and (pre_up or down_transient):
            # Burner carries most absorption in step transients / pre-ramp,
            # so storage energy is not exhausted by ~50 kWh step triangles.
            share = 0.75 if down_transient else 0.9
            burner = -need * share
            if burner > headroom: burner = headroom
            rem = need + burner  # still <=0, to be charged into storage
            # re-split remainder: battery low-freq share proportionally
            tot = batt + cap
            if tot < -1.0:
                batt = rem * (batt / tot)
                cap = rem * (cap / tot)
            else:
                batt = rem * 0.3
                cap = rem * 0.7

        # Clamp battery, push overflow to cap
        if batt > bkw: cap += batt - bkw; batt = bkw
        elif batt < -bkw: cap += batt + bkw; batt = -bkw
        if bkwh > 0:
            if bsoc <= 0.02 * bkwh and batt > 0.0: cap += batt; batt = 0.0
            if bsoc >= 0.98 * bkwh and batt < 0.0: cap += batt; batt = 0.0
        # Clamp cap
        if cap > ckw: cap = ckw
        elif cap < -ckw: cap = -ckw
        if ckwh > 0:
            if csoc <= 0.02 * ckwh and cap > 0.0: cap = 0.0
            if csoc >= 0.98 * ckwh and cap < 0.0: cap = 0.0

        # Any remaining absorption must go to burner; remaining discharge is unmet
        residual = need - batt - cap + burner  # burner already counted as -burner in grid eq: check
        # grid = fac + burner - batt - cap ; want grid=target => burner needed = target-fac+batt+cap
        burner_needed = -need + batt + cap
        # burner_needed >0 means storage charging insufficient to absorb
        if burner_needed > burner:
            burner = burner_needed
        if burner < 0.0: burner = 0.0
        if burner > headroom: burner = headroom

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
