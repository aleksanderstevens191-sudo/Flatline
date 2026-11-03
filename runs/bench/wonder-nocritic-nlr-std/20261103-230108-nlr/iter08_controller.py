import math

DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 20.0, "cap_kw": 9000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp1 = None
        self.lp2 = None
        self.events = {}
        self.latched = {}  # event key -> pre-move goal (W)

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

        d = obs.get("design") or DESIGN
        c_kwh = float(d.get("cap_kwh", 0) or 0.0)
        c_kw = float(d.get("cap_kw", 0) or 0.0) * 1000.0
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        rate_event = 0.016 * nameplate
        rate_norm = 0.013 * nameplate
        up_level = 0.898 * nameplate
        down_level = 0.261 * nameplate

        # --- determine event goal (partial pre-positioning) ---
        goal = None
        event_active = False
        for key in list(self.events.keys()):
            kind, te = key
            if te < t - 120.0:
                del self.events[key]
                self.latched.pop(key, None)
                continue
            is_up = kind in ("job_start", "pause_end")
            is_down = kind in ("job_end", "pause_start")
            if not (is_up or is_down):
                continue
            final = up_level if is_up else down_level
            if t < te:
                # latch pre-move goal when we must start moving
                if key not in self.latched:
                    if is_up and self.target < final - 10000.0:
                        e_avail = max(0.0, 0.95 * c_kwh - c_soc) if c_kwh > 0 else 0.0
                        a_mw = math.sqrt(1.584 * e_avail) * 1000000.0
                        gap = final - self.target
                        if a_mw > 0.55 * gap: a_mw = 0.55 * gap
                        g = self.target + a_mw
                        if (te - t) <= (g - self.target) / rate_event + 1.0:
                            self.latched[key] = g
                    elif is_down and self.target > final + 10000.0:
                        e_avail = max(0.0, c_soc - 0.06 * c_kwh) if c_kwh > 0 else 0.0
                        a_mw = math.sqrt(1.584 * e_avail) * 1000000.0
                        gap = self.target - final
                        if a_mw > 0.55 * gap: a_mw = 0.55 * gap
                        g = self.target - a_mw
                        if (te - t) <= (self.target - g) / rate_event + 1.0:
                            self.latched[key] = g
                if key in self.latched:
                    goal = self.latched[key]
                    event_active = True
            else:
                # after the step: head for the final level
                if t <= te + 60.0:
                    if is_up and self.target < final - 5000.0:
                        goal = final; event_active = True
                    elif is_down and self.target > final + 5000.0:
                        goal = final; event_active = True

        if goal is not None:
            step = goal - self.target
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

        corr = 0.0
        if c_kwh > 0 and not event_active:
            corr = (c_soc - 0.45 * c_kwh) * 25000.0
            if corr > 350000.0: corr = 350000.0
            elif corr < -350000.0: corr = -350000.0
        D = C + corr

        if c_kw <= 0 or c_kwh <= 0:
            cap = 0.0
        else:
            f = c_soc / c_kwh
            dmax = c_kw * min(1.0, max(0.0, (f - 0.02) / 0.10))
            cmax = c_kw * min(1.0, max(0.0, (0.995 - f) / 0.075))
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
