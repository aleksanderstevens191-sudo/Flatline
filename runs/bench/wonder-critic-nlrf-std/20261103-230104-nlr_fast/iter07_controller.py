import math

DESIGN = {"battery_kwh": 2500.0, "battery_kw": 5000.0, "cap_kwh": 15.0, "cap_kw": 7000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.batt_kwh = 2500.0
        self.batt_kw_w = 5000.0e3
        self.cap_kwh = 15.0
        self.cap_kw_w = 7000.0e3

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        gpu = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * self.batt_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * self.cap_kwh))

        if self.target is None:
            self.target = fac
            self.lp = fac

        # very slow target: kills 0.56 Hz pulses and 0.1 Hz wander
        self.lp += (fac - self.lp) * (1.0 - math.exp(-dt / 90.0))

        tev = None
        up = True
        try:
            for ev in obs.get("events", []) or []:
                et = float(ev.get("t", 1e18))
                if et > t - 0.5 and (tev is None or et < tev):
                    tev = et
                    up = ev.get("kind", "") in ("job_start", "pause_end")
        except Exception:
            tev = None

        soc_frac = b_soc / self.batt_kwh if self.batt_kwh > 0 else 0.5
        adj = (0.5 - soc_frac) * 6.0e6
        if adj > 1.5e6:
            adj = 1.5e6
        elif adj < -1.5e6:
            adj = -1.5e6
        desired = self.lp + adj

        # modest pre-ramp only for upward events (burner/charge can supply it)
        if tev is not None and up and 0.0 <= (tev - t) < 25.0:
            post = 0.80 * nameplate
            progress = 1.0 - (tev - t) / 25.0
            w = 0.5 * progress
            desired = desired * (1.0 - w) + post * w

        slew = 0.016 * nameplate
        d = desired - self.target
        mx = slew * dt
        if d > mx:
            d = mx
        elif d < -mx:
            d = -mx
        self.target += d

        comp = fac - self.target

        def clamp(cmd, kw_w, soc, kwh):
            if cmd > kw_w:
                cmd = kw_w
            elif cmd < -kw_w:
                cmd = -kw_w
            if cmd > 0.0 and soc <= 0.001 * kwh:
                cmd = 0.0
            if cmd < 0.0 and soc >= 0.999 * kwh:
                cmd = 0.0
            return cmd

        batt = clamp(comp, self.batt_kw_w, b_soc, self.batt_kwh)
        resid = comp - batt
        cap = clamp(resid, self.cap_kw_w, c_soc, self.cap_kwh)
        resid -= cap

        # grid-neutral cap re-centering through battery when battery has room
        tr = (c_soc - 0.5 * self.cap_kwh) * 40000.0
        if tr > 5.0e5:
            tr = 5.0e5
        elif tr < -5.0e5:
            tr = -5.0e5
        nb = clamp(batt - tr, self.batt_kw_w, b_soc, self.batt_kwh)
        nc = clamp(cap + tr, self.cap_kw_w, c_soc, self.cap_kwh)
        # only apply the part that stays grid-neutral
        applied = nc - cap
        if abs((nb - batt) + applied) < 1.0:
            batt, cap = nb, nc
            resid = comp - (batt + cap)

        burner = 0.0
        if resid < 0.0:
            burner = -resid
            head = gpu_max - gpu
            if head < 0.0:
                head = 0.0
            if burner > head:
                burner = head

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
