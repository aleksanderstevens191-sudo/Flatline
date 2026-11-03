import math

DESIGN = {"battery_kwh": 600.0, "battery_kw": 1200.0, "cap_kwh": 15.0, "cap_kw": 9000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp1 = None
        self.lp2 = None
        self.batt_lp = 0.0
        self.events = {}

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        gpu = float(obs["gpu_w"])
        gpu_max = float(obs["gpu_max_w"])
        nameplate = float(obs["nameplate_w"])

        evs = obs.get("events") or []
        for e in evs:
            try:
                self.events[(e.get("kind"), float(e.get("t", 0.0)))] = e
            except Exception:
                pass

        if self.target is None:
            self.target = fac
            self.lp1 = fac
            self.lp2 = fac

        rate_event = 0.016 * nameplate
        rate_norm = 0.013 * nameplate
        anticipated = 0.898 * nameplate
        pre = False
        for key in list(self.events.keys()):
            kind, te = key
            if te < t - 300.0:
                del self.events[key]
                continue
            if kind in ("job_start", "pause_end") and te >= t:
                if self.target < anticipated - 5000.0:
                    need = (anticipated - self.target) / rate_event
                    if (te - t) <= need + 2.0:
                        pre = True

        if pre:
            step = anticipated - self.target
            mx = rate_event * dt
            if step > mx: step = mx
            elif step < -mx: step = -mx
            self.target += step
            self.lp1 = self.target
            self.lp2 = self.target
        else:
            a = dt / (6.0 + dt)
            self.lp1 += (fac - self.lp1) * a
            self.lp2 += (self.lp1 - self.lp2) * a
            step = self.lp2 - self.target
            mx = rate_norm * dt
            if step > mx: step = mx
            elif step < -mx: step = -mx
            self.target += step

        C = fac - self.target  # >0: discharge, <0: charge/burn

        ab = dt / (6.0 + dt)
        self.batt_lp += (C - self.batt_lp) * ab

        d = obs.get("design") or DESIGN
        b_kwh = float(d.get("battery_kwh", 0) or 0.0)
        b_kw = float(d.get("battery_kw", 0) or 0.0) * 1000.0
        c_kwh = float(d.get("cap_kwh", 0) or 0.0)
        c_kw = float(d.get("cap_kw", 0) or 0.0) * 1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        def limits(kw, soc, kwh):
            if kw <= 0 or kwh <= 0:
                return 0.0, 0.0
            f = soc / kwh
            # discharge max fades below 25% SoC, charge max fades above 75%
            dmax = kw * min(1.0, max(0.0, (f - 0.03) / 0.22))
            cmax = kw * min(1.0, max(0.0, (0.97 - f) / 0.22))
            return dmax, cmax

        def clamp(p, kw, soc, kwh):
            dmax, cmax = limits(kw, soc, kwh)
            if p > dmax: p = dmax
            elif p < -cmax: p = -cmax
            return p

        # SoC recentering: transfer between stores (sum-neutral before burner)
        corr_c = 0.0
        if c_kwh > 0:
            corr_c = (c_soc - 0.5 * c_kwh) * 40000.0
            if corr_c > 400000.0: corr_c = 400000.0
            elif corr_c < -400000.0: corr_c = -400000.0
        corr_b = 0.0
        if b_kwh > 0:
            corr_b = (b_soc - 0.5 * b_kwh) * 2000.0
            if corr_b > 150000.0: corr_b = 150000.0
            elif corr_b < -150000.0: corr_b = -150000.0

        batt_d = self.batt_lp + corr_b - corr_c
        # If total correction is negative and large (pre-ramp/post-drop),
        # don't force stores to absorb it all: cap the charging they take,
        # burner will pick up remainder smoothly via rem logic below.
        batt = clamp(batt_d, b_kw, b_soc, b_kwh)
        cap_d = C - batt
        cap = clamp(cap_d, c_kw, c_soc, c_kwh)

        rem = C - batt - cap
        burner = 0.0
        if rem > 0:
            # exhaust remaining discharge headroom (with tapers)
            bd, _ = limits(b_kw, b_soc, b_kwh)
            add = rem if rem < bd - batt else bd - batt
            if add > 0: batt += add; rem -= add
            cd, _ = limits(c_kw, c_soc, c_kwh)
            add = rem if rem < cd - cap else cd - cap
            if add > 0: cap += add; rem -= add
        elif rem < 0:
            need = -rem
            # first try extra charging headroom
            _, bc = limits(b_kw, b_soc, b_kwh)
            add = need if need < batt + bc else batt + bc
            if add > 0: batt -= add; need -= add
            _, cc = limits(c_kw, c_soc, c_kwh)
            add = need if need < cap + cc else cap + cc
            if add > 0: cap -= add; need -= add
            if need > 0:
                head = gpu_max - gpu
                if head < 0: head = 0.0
                burner = need if need < head else head

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
