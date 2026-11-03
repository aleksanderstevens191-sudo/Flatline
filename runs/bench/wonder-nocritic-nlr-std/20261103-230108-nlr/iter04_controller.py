import math

DESIGN = {"battery_kwh": 200.0, "battery_kw": 400.0, "cap_kwh": 12.0, "cap_kw": 7000.0}

class Biquad:
    __slots__ = ("b0","b1","b2","a1","a2","x1","x2","y1","y2")
    def __init__(self, fc, Q, fs, init=0.0):
        w = 2.0*math.pi*fc/fs
        cw = math.cos(w); sw = math.sin(w)
        alpha = sw/(2.0*Q)
        a0 = 1.0+alpha
        self.b0 = ((1.0-cw)/2.0)/a0
        self.b1 = (1.0-cw)/a0
        self.b2 = ((1.0-cw)/2.0)/a0
        self.a1 = (-2.0*cw)/a0
        self.a2 = (1.0-alpha)/a0
        self.x1 = init; self.x2 = init; self.y1 = init; self.y2 = init
    def step(self, x):
        y = self.b0*x + self.b1*self.x1 + self.b2*self.x2 - self.a1*self.y1 - self.a2*self.y2
        self.x2 = self.x1; self.x1 = x; self.y2 = self.y1; self.y1 = y
        return y
    def set_const(self, v):
        self.x1 = v; self.x2 = v; self.y1 = v; self.y2 = v

class Controller:
    def __init__(self):
        self.target = None
        self.f1 = None; self.f2 = None
        self.batt_lp = 0.0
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
            fs = 1.0/dt
            self.f1 = Biquad(0.04, 0.54119610, fs, fac)
            self.f2 = Biquad(0.04, 1.30656297, fs, fac)
            self.target = fac

        rate_event = 0.016 * nameplate
        rate_norm = 0.014 * nameplate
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
            self.f1.set_const(self.target); self.f2.set_const(self.target)
        else:
            filt = self.f2.step(self.f1.step(fac))
            step = filt - self.target
            mx = rate_norm * dt
            if step > mx: step = mx
            elif step < -mx: step = -mx
            self.target += step

        C = fac - self.target
        ab = dt / (12.0 + dt)
        self.batt_lp += (C - self.batt_lp) * ab

        d = obs.get("design") or DESIGN
        b_kwh = float(d.get("battery_kwh", 0) or 0.0)
        b_kw = float(d.get("battery_kw", 0) or 0.0) * 1000.0
        c_kwh = float(d.get("cap_kwh", 0) or 0.0)
        c_kw = float(d.get("cap_kw", 0) or 0.0) * 1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        def limits(kw, soc, kwh):
            if kw <= 0 or kwh <= 0: return 0.0, 0.0
            f = soc / kwh
            dmax = kw * min(1.0, max(0.0, (f - 0.03) / 0.22))
            cmax = kw * min(1.0, max(0.0, (0.97 - f) / 0.22))
            return dmax, cmax

        def clamp(p, kw, soc, kwh):
            dmax, cmax = limits(kw, soc, kwh)
            if p > dmax: p = dmax
            elif p < -cmax: p = -cmax
            return p

        corr_c = 0.0
        if c_kwh > 0:
            corr_c = (c_soc - 0.5 * c_kwh) * 50000.0
            if corr_c > 350000.0: corr_c = 350000.0
            elif corr_c < -350000.0: corr_c = -350000.0
        corr_b = 0.0
        if b_kwh > 0:
            corr_b = (b_soc - 0.5 * b_kwh) * 2000.0
            if corr_b > 120000.0: corr_b = 120000.0
            elif corr_b < -120000.0: corr_b = -120000.0

        batt = clamp(self.batt_lp + corr_b - corr_c, b_kw, b_soc, b_kwh)
        cap = clamp(C - batt, c_kw, c_soc, c_kwh)
        rem = C - batt - cap
        burner = 0.0
        if rem > 0:
            bd, _ = limits(b_kw, b_soc, b_kwh)
            add = rem if rem < bd - batt else bd - batt
            if add > 0: batt += add; rem -= add
            cd, _ = limits(c_kw, c_soc, c_kwh)
            add = rem if rem < cd - cap else cd - cap
            if add > 0: cap += add; rem -= add
        elif rem < 0:
            need = -rem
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
