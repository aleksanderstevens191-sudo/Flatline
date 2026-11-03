import math

DESIGN = {"battery_kwh": 150.0, "battery_kw": 800.0, "cap_kwh": 30.0, "cap_kw": 7000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.f1 = None
        self.f2 = None
        self.batt_f = 0.0
        self.t_prev = None

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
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

        # --- cascaded low-pass of facility (2nd order, tau each) ---
        tau_f = 4.0
        a_f = dt / (tau_f + dt)
        self.f1 += a_f * (fac - self.f1)
        self.f2 += a_f * (self.f1 - self.f2)
        desired = self.f2

        # --- event pre-ramp: start moving target toward anticipated level
        # so that it arrives roughly at the event time ---
        rate = 0.0125 * nameplate  # W/s, safely below 0.02 frac/s
        ev = None
        ev_t = None
        for e in (obs.get("events") or []):
            try:
                te = float(e.get("t", 1e18))
            except Exception:
                continue
            if te > t + 0.001 and (ev_t is None or te < ev_t):
                ev = e
                ev_t = te
        if ev is not None:
            kind = ev.get("kind", "")
            if kind in ("job_start", "pause_end"):
                anticip = 12.2e6
            elif kind in ("job_end", "pause_start"):
                anticip = 3.9e6
            else:
                anticip = None
            if anticip is not None:
                dist = anticip - self.target
                t_needed = abs(dist) / rate if rate > 0 else 1e9
                if (ev_t - t) <= t_needed + 2.0:
                    desired = anticip

        # --- SoC restoration bias (slow) ---
        # energy error in Wh; bias power = error / tau_soc
        err_wh = (0.5 * bkwh - bsoc) * 1000.0 + (0.5 * ckwh - csoc) * 1000.0
        bias = err_wh / 180.0
        if bias > 600e3:
            bias = 600e3
        elif bias < -600e3:
            bias = -600e3
        desired += bias

        # --- rate-limit target toward desired ---
        max_delta = rate * dt
        d = desired - self.target
        if d > max_delta:
            d = max_delta
        elif d < -max_delta:
            d = -max_delta
        self.target += d

        need = fac - self.target  # >0: discharge storage; <0: charge/burner

        # --- battery takes low-frequency part of need ---
        tau_b = 5.0
        a_b = dt / (tau_b + dt)
        self.batt_f += a_b * (need - self.batt_f)
        batt = self.batt_f
        if batt > bkw:
            batt = bkw
        elif batt < -bkw:
            batt = -bkw
        # SoC guards for battery
        if bkwh > 0:
            if bsoc <= 0.03 * bkwh and batt > 0.0:
                batt = 0.0
            if bsoc >= 0.97 * bkwh and batt < 0.0:
                batt = 0.0

        # --- cap takes the remainder (fast part + battery overflow) ---
        cap = need - batt
        if cap > ckw:
            cap = ckw
        elif cap < -ckw:
            cap = -ckw
        if ckwh > 0:
            if csoc <= 0.03 * ckwh and cap > 0.0:
                cap = 0.0
            if csoc >= 0.97 * ckwh and cap < 0.0:
                cap = 0.0

        residual = need - batt - cap  # <0 means we still must absorb power
        burner = 0.0
        if residual < 0.0:
            burner = -residual
            headroom = float(obs.get("gpu_max_w", 0.0)) - float(obs.get("gpu_w", 0.0))
            if headroom < 0.0:
                headroom = 0.0
            if burner > headroom:
                burner = headroom
        # if residual > 0 we cannot do more; grid will deviate briefly

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
