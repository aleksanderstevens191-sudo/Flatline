import math
DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 120.0, "cap_kw": 12000.0}
class Controller:
    def __init__(self):
        self.slow = None
        self.gref = None
        self.tau = 40.0
        self.slew = 200000.0
        self.Tpre = 18.0
        self.Tpost = 90.0
        self.high_mean = 12.36e6
        self.low_mean = 4.0e6
        self.known = {}  # t -> kind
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
        # remember all announced events
        try:
            evs = obs.get("events", [])
        except Exception:
            evs = []
        for e in evs:
            try:
                te = float(e["t"])
                k = e.get("kind", "")
                if te not in self.known:
                    self.known[te] = k
                else:
                    self.known[te] = k
            except Exception:
                continue
        # find nearest future and most recent past from known
        fut_dt = None
        fut_kind = None
        past_dt = None
        past_kind = None
        for te, k in self.known.items():
            d = te - t
            if d >= 0:
                if fut_dt is None or d < fut_dt:
                    fut_dt = d
                    fut_kind = k
            else:
                age = -d
                if past_dt is None or age < past_dt:
                    past_dt = age
                    past_kind = k
        # learn means only when far from any transition
        far_future = (fut_dt is None or fut_dt > 60.0)
        far_past = (past_dt is None or past_dt > 60.0)
        if far_future and far_past:
            mid = (self.high_mean + self.low_mean) * 0.5
            b = dt / 60.0
            if b > 1.0:
                b = 1.0
            if fac > mid:
                self.high_mean += (fac - self.high_mean) * b
            else:
                self.low_mean += (fac - self.low_mean) * b
        # update slow average
        a = dt / self.tau
        if a > 1.0:
            a = 1.0
        self.slow += (fac - self.slow) * a
        # choose base target
        base_target = self.slow
        if fut_dt is not None and fut_dt <= self.Tpre:
            if fut_kind in ("job_start", "pause_end"):
                base_target = self.high_mean
            elif fut_kind in ("job_end", "pause_start"):
                base_target = self.low_mean
        elif past_dt is not None and past_dt <= self.Tpost:
            if past_kind in ("job_start", "pause_end"):
                base_target = self.high_mean
            elif past_kind in ("job_end", "pause_start"):
                base_target = self.low_mean
            # if both far, slow already; but post takes precedence over slow
        else:
            base_target = self.slow
        # gentle SoC centering
        if cap_kwh > 0:
            soc_frac = cap_soc / cap_kwh if cap_kwh > 0 else 0.5
            err = 0.5 - soc_frac
            corr = err * 800000.0
            if corr > 100000.0:
                corr = 100000.0
            elif corr < -100000.0:
                corr = -100000.0
            base_target += corr
        # slew limit gref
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
        soc_frac = cap_soc / cap_kwh if cap_kwh > 0 else 0.5
        if need >= 0:
            if soc_frac > 0.93:
                bmax = gmax - gpu_w
                if bmax < 0:
                    bmax = 0.0
                burner = need
                if burner > bmax:
                    burner = bmax
                capw = 0.0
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
