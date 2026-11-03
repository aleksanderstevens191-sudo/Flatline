import math
DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 80.0, "cap_kw": 12000.0}
class Controller:
    def __init__(self):
        self.slow = None
        self.gref = None
        self.tau = 40.0
        self.slew = 250000.0
        self.Tpre = 20.0
        self.high_mean = 12.36e6
        self.low_mean = 4.0e6
    def step(self, obs):
        t = float(obs["t"])
        dt = float(obs["dt"])
        if dt <= 0:
            dt = 0.02
        fac = float(obs["facility_w"])
        gmax = float(obs["gpu_max_w"])
        gpu_w = float(obs["gpu_w"])
        cap_soc = float(obs["cap_soc_kwh"])
        des = obs["design"]
        cap_kwh = float(des["cap_kwh"])
        cap_kw = float(des["cap_kw"]) * 1000.0
        if self.slow is None:
            self.slow = fac
            self.gref = fac
        a = dt / self.tau
        if a > 1.0:
            a = 1.0
        self.slow += (fac - self.slow) * a
        evs = obs.get("events", [])
        nearest_dt = None
        nearest_kind = None
        for e in evs:
            try:
                te = float(e["t"])
                k = e.get("kind", "")
            except Exception:
                continue
            d = te - t
            if d < -0.001:
                continue
            if nearest_dt is None or d < nearest_dt:
                nearest_dt = d
                nearest_kind = k
        if nearest_dt is None or nearest_dt > 60.0:
            mid = (self.high_mean + self.low_mean) * 0.5
            b = dt / 60.0
            if b > 1.0:
                b = 1.0
            if fac > mid:
                self.high_mean += (fac - self.high_mean) * b
            else:
                self.low_mean += (fac - self.low_mean) * b
        if nearest_dt is not None and nearest_dt <= self.Tpre and nearest_dt >= 0:
            if nearest_kind in ("job_start", "pause_end"):
                base_target = self.high_mean
            elif nearest_kind in ("job_end", "pause_start"):
                base_target = self.low_mean
            else:
                base_target = self.slow
        else:
            base_target = self.slow
        # gentle SoC centering to 50%
        if cap_kwh > 0:
            soc_frac = cap_soc / cap_kwh if cap_kwh > 0 else 0.5
            err = 0.5 - soc_frac
            corr = err * 1000000.0
            if corr > 150000.0:
                corr = 150000.0
            elif corr < -150000.0:
                corr = -150000.0
            base_target += corr
        max_step = self.slew * dt
        dref = base_target - self.gref
        if dref > max_step:
            dref = max_step
        elif dref < -max_step:
            dref = -max_step
        self.gref += dref
        if self.gref < 0:
            self.gref = 0.0
        need = self.gref - fac
        burner = 0.0
        capw = 0.0
        soc_frac = cap_soc / cap_kwh if cap_kwh > 0 else 0.5
        avail_kwh = cap_soc - 0.02 * cap_kwh
        if avail_kwh < 0:
            avail_kwh = 0.0
        room_kwh = 0.98 * cap_kwh - cap_soc
        if room_kwh < 0:
            room_kwh = 0.0
        maxdis_step = avail_kwh * 3600000.0 / dt
        maxchg_step = room_kwh * 3600000.0 / dt
        if maxdis_step > cap_kw:
            maxdis_step = cap_kw
        if maxchg_step > cap_kw:
            maxchg_step = cap_kw
        if need >= 0:
            if soc_frac > 0.93:
                bmax = gmax - gpu_w
                if bmax < 0:
                    bmax = 0.0
                burner = need
                if burner > bmax:
                    burner = bmax
                capw = 0.0
                # use cap for overflow beyond burner
                if need > bmax:
                    over = need - bmax
                    c = over
                    if c > maxchg_step:
                        c = maxchg_step
                    capw = -c
            else:
                c = need
                if c > maxchg_step:
                    c = maxchg_step
                capw = -c
                rem = need - c
                if rem > 0:
                    bmax = gmax - gpu_w
                    if bmax < 0:
                        bmax = 0.0
                    burner = rem
                    if burner > bmax:
                        burner = bmax
                else:
                    burner = 0.0
        else:
            d = -need
            if d > maxdis_step:
                d = maxdis_step
            capw = d
            burner = 0.0
        bmax = gmax - gpu_w
        if bmax < 0:
            bmax = 0.0
        if burner < 0:
            burner = 0.0
        if burner > bmax:
            burner = bmax
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(capw)}
