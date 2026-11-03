import math

DESIGN = {"battery_kwh": 2500.0, "battery_kw": 5000.0, "cap_kwh": 0.0, "cap_kw": 0.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.batt_kwh = 2500.0
        self.batt_kw_w = 5000.0e3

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

        if self.target is None:
            self.target = fac
            self.lp = fac

        self.lp += (fac - self.lp) * (1.0 - math.exp(-dt / 30.0))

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

        horizon = 60.0
        if tev is not None and 0.0 <= (tev - t) < horizon:
            post = (0.81 if up else 0.28) * nameplate
            progress = 1.0 - (tev - t) / horizon
            w = 0.75 * progress
            desired = desired * (1.0 - w) + post * w

        slew = 0.014 * nameplate
        d = desired - self.target
        mx = slew * dt
        if d > mx:
            d = mx
        elif d < -mx:
            d = -mx
        self.target += d

        comp = fac - self.target

        batt = comp
        if batt > self.batt_kw_w:
            batt = self.batt_kw_w
        elif batt < -self.batt_kw_w:
            batt = -self.batt_kw_w
        if batt > 0.0 and b_soc <= 0.001 * self.batt_kwh:
            batt = 0.0
        if batt < 0.0 and b_soc >= 0.999 * self.batt_kwh:
            batt = 0.0

        resid = comp - batt
        burner = 0.0
        if resid < 0.0:
            burner = -resid
            head = gpu_max - gpu
            if head < 0.0:
                head = 0.0
            if burner > head:
                burner = head

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": 0.0}
