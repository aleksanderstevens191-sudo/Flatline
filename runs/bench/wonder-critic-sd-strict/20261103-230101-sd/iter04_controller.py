import math

DESIGN = {"battery_kwh": 1000.0, "battery_kw": 2000.0, "cap_kwh": 100.0, "cap_kw": 9000.0}

class Controller:
    def __init__(self):
        self.grid_ref = None

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        gpu = float(obs.get("gpu_w", fac))
        gpu_max = float(obs.get("gpu_max_w", gpu))
        idle = 4.272e6
        train = 11.116e6
        delta_level = train - idle

        evs = []
        for ev in obs.get("events", []):
            try:
                evs.append((float(ev["t"]), ev["kind"]))
            except Exception:
                pass
        evs.sort()
        skip = [False] * len(evs)
        for i in range(len(evs)):
            if evs[i][1] == "pause_start":
                for j in range(i + 1, len(evs)):
                    if evs[j][1] == "pause_end":
                        if evs[j][0] - evs[i][0] < 75.0:
                            skip[i] = True
                            skip[j] = True
                        break
                    if evs[j][1] == "pause_start":
                        break

        Tr = 150.0
        traj = idle
        for idx in range(len(evs)):
            if skip[idx]:
                continue
            et, kind = evs[idx]
            if kind == "job_start" or kind == "pause_end":
                d = delta_level
            elif kind == "job_end" or kind == "pause_start":
                d = -delta_level
            else:
                continue
            x = (t - (et - 0.5 * Tr)) / Tr
            if x <= 0.0:
                s = 0.0
            elif x >= 1.0:
                s = 1.0
            else:
                s = 0.5 - 0.5 * math.cos(math.pi * x)
            traj += d * s

        design = obs.get("design", DESIGN)
        bkwh = float(design.get("battery_kwh", 1000.0))
        ckwh = float(design.get("cap_kwh", 100.0))
        bkw = float(design.get("battery_kw", 2000.0)) * 1000.0
        ckw = float(design.get("cap_kw", 9000.0)) * 1000.0
        bsoc = float(obs.get("battery_soc_kwh", 0.5 * bkwh))
        csoc = float(obs.get("cap_soc_kwh", 0.5 * ckwh))
        bfrac = bsoc / bkwh if bkwh > 0 else 0.5
        cfrac = csoc / ckwh if ckwh > 0 else 0.5

        # slow SOC recentering of the reference (very gentle)
        excess_kwh = (bsoc - 0.5 * bkwh) + (csoc - 0.5 * ckwh)
        corr = -1000.0 * excess_kwh
        if corr > 100000.0: corr = 100000.0
        elif corr < -100000.0: corr = -100000.0
        desired = traj + corr

        # hard slew limiter on grid reference: 85 kW/s (~0.62%/s of nameplate)
        if self.grid_ref is None:
            self.grid_ref = float(obs.get("grid_w_prev", desired))
        max_step = 85000.0 * dt
        diff = desired - self.grid_ref
        if diff > max_step:
            self.grid_ref += max_step
        elif diff < -max_step:
            self.grid_ref -= max_step
        else:
            self.grid_ref = desired
        target = self.grid_ref

        C = fac - target
        headroom = gpu_max - gpu
        if headroom < 0.0: headroom = 0.0

        burner = 0.0
        if C < 0.0:
            A = -C
            # available charging power, derated when nearly full
            avail_b = bkw if bfrac < 0.92 else 0.0
            avail_c = ckw if cfrac < 0.92 else 0.0
            avail = avail_b + avail_c
            if A > avail:
                burner = A - avail
                if burner > headroom: burner = headroom
        S = C + burner

        batt = S
        if batt > bkw: batt = bkw
        elif batt < -bkw: batt = -bkw
        cap = S - batt
        if cap > ckw: cap = ckw
        elif cap < -ckw: cap = -ckw

        # keep cap usable: if very low, shift discharge to battery if spare
        if cfrac < 0.35 and cap > 0.0:
            spare = bkw - batt
            if spare > 0.0:
                shift = cap if cap < spare else spare
                batt += shift
                cap -= shift

        if bsoc <= 0.003 * max(bkwh, 1.0) and batt > 0: batt = 0.0
        if bsoc >= 0.997 * max(bkwh, 1.0) and batt < 0: batt = 0.0
        if csoc <= 0.003 * max(ckwh, 1.0) and cap > 0: cap = 0.0
        if csoc >= 0.997 * max(ckwh, 1.0) and cap < 0: cap = 0.0

        resid = S - (batt + cap)
        if resid < 0.0:
            hr = headroom - burner
            if hr > 0.0:
                extra = -resid
                if extra > hr: extra = hr
                burner += extra
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
