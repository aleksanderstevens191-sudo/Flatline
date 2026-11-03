import math

DESIGN = {"battery_kwh": 2000.0, "battery_kw": 4000.0, "cap_kwh": 5.0, "cap_kw": 7000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.slow = 0.0
        self.batt_kwh = 2000.0
        self.batt_kw_w = 4000.0e3
        self.cap_kwh = 5.0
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
            self.slow = 0.0

        self.lp += (fac - self.lp) * (1.0 - math.exp(-dt / 25.0))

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
        adj = (0.5 - soc_frac) * 4.0e6
        if adj > 1.0e6:
            adj = 1.0e6
        elif adj < -1.0e6:
            adj = -1.0e6
        desired = self.lp + adj

        horizon = 80.0
        if tev is not None and 0.0 <= (tev - t) < horizon:
            post = (0.80 if up else 0.27) * nameplate
            progress = 1.0 - (tev - t) / horizon
            w = 0.9 * progress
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

        # split: battery = slow share, cap = fast share
        self.slow += (comp - self.slow) * (1.0 - math.exp(-dt / 1.0))
        batt = self.slow
        cap = comp - self.slow

        # cap SoC centering via battery (grid-neutral transfer)
        tr = (c_soc - 0.5 * self.cap_kwh) * 200000.0
        if tr > 1.0e6:
            tr = 1.0e6
        elif tr < -1.0e6:
            tr = -1.0e6
        cap += tr
        batt -= tr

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

        batt = clamp(batt, self.batt_kw_w, b_soc, self.batt_kwh)
        cap = clamp(cap, self.cap_kw_w, c_soc, self.cap_kwh)

        resid = comp - (batt + cap)
        if resid != 0.0:
            add = clamp(cap + resid, self.cap_kw_w, c_soc, self.cap_kwh) - cap
            cap += add
            resid -= add
        if resid != 0.0:
            add = clamp(batt + resid, self.batt_kw_w, b_soc, self.batt_kwh) - batt
            batt += add
            resid -= add

        burner = 0.0
        if resid < 0.0:
            burner = -resid
            head = gpu_max - gpu
            if head < 0.0:
                head = 0.0
            if burner > head:
                burner = head

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
