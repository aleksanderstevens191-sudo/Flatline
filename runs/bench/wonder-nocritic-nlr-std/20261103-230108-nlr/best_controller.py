import math

DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 20.0, "cap_kw": 9000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp1 = None
        self.lp2 = None
        self.events = {}

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0: dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        gpu = float(obs["gpu_w"])
        gpu_max = float(obs["gpu_max_w"])
        nameplate = float(obs["nameplate_w"])

        for e in (obs.get("events") or []):
            try: self.events[(e.get("kind"), float(e.get("t", 0.0)))] = e
            except Exception: pass

        if self.target is None:
            self.target = fac; self.lp1 = fac; self.lp2 = fac

        rate_event = 0.016 * nameplate
        rate_norm = 0.013 * nameplate
        anticipated = 0.898 * nameplate
        pre = False
        for key in list(self.events.keys()):
            kind, te = key
            if te < t - 300.0:
                del self.events[key]; continue
            if kind in ("job_start", "pause_end") and te >= t and self.target < anticipated - 5000.0:
                if (te - t) <= (anticipated - self.target) / rate_event + 2.0:
                    pre = True

        if pre:
            step = anticipated - self.target
            mx = rate_event * dt
            if step > mx: step = mx
            elif step < -mx: step = -mx
            self.target += step
            self.lp1 = self.target; self.lp2 = self.target
        else:
            a = dt / (6.0 + dt)
            self.lp1 += (fac - self.lp1) * a
            self.lp2 += (self.lp1 - self.lp2) * a
            step = self.lp2 - self.target
            mx = rate_norm * dt
            if step > mx: step = mx
            elif step < -mx: step = -mx
            self.target += step

        C = fac - self.target

        d = obs.get("design") or DESIGN
        c_kwh = float(d.get("cap_kwh", 0) or 0.0)
        c_kw = float(d.get("cap_kw", 0) or 0.0) * 1000.0
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        # slow SoC recentering through the grid (sum not preserved intentionally)
        corr = 0.0
        if c_kwh > 0:
            corr = (c_soc - 0.45 * c_kwh) * 20000.0
            if corr > 400000.0: corr = 400000.0
            elif corr < -400000.0: corr = -400000.0
        D = C + corr  # desired cap discharge

        if c_kw <= 0 or c_kwh <= 0:
            cap = 0.0
        else:
            f = c_soc / c_kwh
            dmax = c_kw * min(1.0, max(0.0, (f - 0.02) / 0.18))
            cmax = c_kw * min(1.0, max(0.0, (0.98 - f) / 0.18))
            cap = D
            if cap > dmax: cap = dmax
            elif cap < -cmax: cap = -cmax

        rem = D - cap
        burner = 0.0
        if rem < 0:
            need = -rem
            head = gpu_max - gpu
            if head < 0: head = 0.0
            burner = need if need < head else head

        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
