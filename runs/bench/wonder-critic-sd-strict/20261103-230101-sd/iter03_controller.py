import math

DESIGN = {"battery_kwh": 1000.0, "battery_kw": 2000.0, "cap_kwh": 100.0, "cap_kw": 9000.0}

class Controller:
    def __init__(self):
        self.idle_est = 4.272e6
        self.train_est = 11.116e6

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        gpu = float(obs.get("gpu_w", fac))
        gpu_max = float(obs.get("gpu_max_w", gpu))
        if fac > 9.0e6:
            self.train_est += 0.001 * (fac - self.train_est)
        elif fac < 6.0e6:
            self.idle_est += 0.001 * (fac - self.idle_est)
        delta_level = self.train_est - self.idle_est
        if delta_level < 1.0e6:
            delta_level = 1.0e6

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
        traj = self.idle_est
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

        excess_kwh = (bsoc - 0.5 * bkwh) + (csoc - 0.5 * ckwh)
        corr = -3000.0 * excess_kwh
        if corr > 200000.0: corr = 200000.0
        elif corr < -200000.0: corr = -200000.0
        target = traj + corr

        C = fac - target
        headroom = gpu_max - gpu
        if headroom < 0.0: headroom = 0.0

        burner = 0.0
        if C < 0.0:
            A = -C
            # Charge storage to restore SOC, cap first, then battery; burner takes the rest.
            charge_cap = 0.0
            charge_batt = 0.0
            if cfrac < 0.55:
                charge_cap = min(A, ckw, max(0.0, (0.55 - cfrac) * ckwh * 3600.0 / 20.0) + 500000.0)
            rem = A - charge_cap
            if bfrac < 0.55 and rem > 0.0:
                charge_batt = min(rem, bkw, max(0.0, (0.55 - bfrac) * bkwh * 3600.0 / 120.0) + 300000.0)
            rem -= charge_batt
            burner = rem if rem < headroom else headroom
            S = C + burner  # storage discharge required (negative = charging)
        else:
            S = C

        # Battery-first instantaneous split (plant has no battery slew limit)
        batt = S
        if batt > bkw: batt = bkw
        elif batt < -bkw: batt = -bkw
        cap = S - batt
        if cap > ckw: cap = ckw
        elif cap < -ckw: cap = -ckw

        # If cap is low, shift its discharge burden to battery / recharge cap from battery
        if cfrac < 0.45 and cap > 0.0:
            spare = bkw - batt
            if spare > 0.0:
                shift = cap if cap < spare else spare
                batt += shift
                cap -= shift
        if cfrac < 0.45 and bfrac > 0.25:
            # battery->cap transfer at up to 0.8 MW while preserving net storage S
            transfer = 800000.0
            room_b = bkw - batt
            room_c = ckw + cap  # cap can move down by this before hitting -ckw
            if room_b > 0.0 and room_c > 0.0:
                tr = min(transfer, room_b, room_c)
                # only if it does not push cap far negative when a big charge is not needed
                if cap - tr > -ckw:
                    batt += tr
                    cap -= tr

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
