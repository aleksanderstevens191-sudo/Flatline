import math
DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 70.0, "cap_kw": 12000.0}
class Controller:
    def __init__(self):
        self.slow = None
        self.gref = None
        self.tau = 30.0
        self.slew = 200000.0  # W/s
        self.Tpre = 45.0
        self.high_mean = 12.36e6
        self.low_mean = 4.0e6
        self.soc_goal_frac = 0.5
    def step(self, obs):
        t = obs["t"]
        dt = obs["dt"]
        if dt <= 0:
            dt = 0.02
        fac = float(obs["facility_w"])
        base = float(obs["base_w"])
        gmax = float(obs["gpu_max_w"])
        gpu_w = float(obs["gpu_w"])
        cap_soc = float(obs["cap_soc_kwh"])
        des = obs["design"]
        cap_kwh = float(des["cap_kwh"])
        cap_kw = float(des["cap_kw"]) * 1000.0
        if self.slow is None:
            self.slow = fac
            self.gref = fac
        # slow average
        a = dt / self.tau
        if a > 1.0:
            a = 1.0
        self.slow += (fac - self.slow) * a
        # update high/low estimators when stable (no event within 60s)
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
        # stable update
        if nearest_dt is None or nearest_dt > 60.0:
            # decide high vs low by fac relative to midpoint
            mid = (self.high_mean + self.low_mean) * 0.5
            if fac > mid:
                # high state
                b = dt / 60.0
                if b > 1.0:
                    b = 1.0
                self.high_mean += (fac - self.high_mean) * b
            else:
                b = dt / 60.0
                if b > 1.0:
                    b = 1.0
                self.low_mean += (fac - self.low_mean) * b
        # choose base target and soc goal
        if nearest_dt is not None and nearest_dt <= self.Tpre and nearest_dt >= 0:
            if nearest_kind in ("job_start", "pause_end"):
                base_target = self.high_mean
                # want high soc before upward ramp to discharge? Actually pre-ramp up charges,
                # but to be safe want mid-high. Ramp from 0.5 to 0.75 as event approaches.
                w = 1.0 - (nearest_dt / self.Tpre)
                self.soc_goal_frac = 0.5 + 0.3 * w  # up to 0.8
            elif nearest_kind in ("job_end", "pause_start"):
                base_target = self.low_mean
                w = 1.0 - (nearest_dt / self.Tpre)
                self.soc_goal_frac = 0.5 - 0.3 * w  # down to 0.2
            else:
                base_target = self.slow
                self.soc_goal_frac = 0.5
        else:
            base_target = self.slow
            # relax soc goal to 0.5
            self.soc_goal_frac = 0.5
        # SoC restoration: small power bias
        if cap_kwh > 0:
            soc_frac = cap_soc / cap_kwh if cap_kwh > 0 else 0.5
            # P bias: if soc below goal, raise grid target (charge more)
            err = self.soc_goal_frac - soc_frac  # fraction
            # convert to watts: e.g., 10% error -> 200kW? gain
            corr = err * 2000000.0  # 2MW per 100% error
            # limit
            if corr > 300000.0:
                corr = 300000.0
            elif corr < -300000.0:
                corr = -300000.0
            base_target += corr
        # rate limit gref toward base_target
        max_step = self.slew * dt
        dref = base_target - self.gref
        if dref > max_step:
            dref = max_step
        elif dref < -max_step:
            dref = -max_step
        self.gref += dref
        if self.gref < 0:
            self.gref = 0.0
        need = self.gref - fac  # >0 need more grid
        burner = 0.0
        capw = 0.0
        if cap_kwh <= 0 or cap_kw <= 0:
            if need > 0:
                burner = need
            capw = 0.0
        else:
            soc_frac = cap_soc / cap_kwh if cap_kwh > 0 else 0.5
            # power headroom approx (leave 2% margins)
            # max discharge energy available (kWh) with margin
            avail_kwh = cap_soc - 0.02 * cap_kwh
            if avail_kwh < 0:
                avail_kwh = 0.0
            room_kwh = 0.98 * cap_kwh - cap_soc
            if room_kwh < 0:
                room_kwh = 0.0
            # convert to W limits for one step (conservative, ignore eff, /dt)
            # E(J) = kWh*3.6e6 ; P = E/dt
            maxdis_step = avail_kwh * 3600000.0 / dt
            maxchg_step = room_kwh * 3600000.0 / dt
            # also power rating
            if maxdis_step > cap_kw:
                maxdis_step = cap_kw
            if maxchg_step > cap_kw:
                maxchg_step = cap_kw
            if need >= 0:
                # need charge / burn
                # if nearly full, prefer burner
                if soc_frac > 0.93:
                    # burner first
                    burner = need
                    capw = 0.0
                    # but if burner limited, use cap for remainder
                    bmax = gmax - gpu_w
                    if bmax < 0:
                        bmax = 0.0
                    if burner > bmax:
                        over = burner - bmax
                        burner = bmax
                        # cap charge for over
                        c = over
                        if c > maxchg_step:
                            c = maxchg_step
                        capw = -c
                        burner += (over - c)  # unmet? actually burner already max, rest unmet -> grid low; keep burner max
                        burner = bmax
                        # unmet part will cause grid below gref (acceptable small)
                else:
                    c = need
                    if c > maxchg_step:
                        c = maxchg_step
                    capw = -c
                    rem = need - c
                    if rem > 0:
                        # use burner for remainder
                        bmax = gmax - gpu_w
                        if bmax < 0:
                            bmax = 0.0
                        burner = rem
                        if burner > bmax:
                            burner = bmax
                    else:
                        burner = 0.0
            else:
                # need discharge
                d = -need
                if d > maxdis_step:
                    d = maxdis_step
                capw = d
                burner = 0.0
                # unmet (d < -need) will cause grid above gref; unavoidable
        # clip burner
        bmax = gmax - gpu_w
        if bmax < 0:
            bmax = 0.0
        if burner < 0:
            burner = 0.0
        if burner > bmax:
            burner = bmax
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(capw)}
