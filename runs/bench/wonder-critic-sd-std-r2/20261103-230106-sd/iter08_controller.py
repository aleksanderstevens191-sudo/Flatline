import math

DESIGN = {"battery_kwh": 2000, "battery_kw": 4000, "cap_kwh": 40, "cap_kw": 9000}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.base = None
        self.seen = set()
        self.trans = []
        self.batt_lp = 0.0
        self.cap_kwh = 40.0
        self.batt_kwh = 2000.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        cap_kw_w = 9000000.0
        batt_kw_w = 4000000.0

        if self.target is None:
            self.target = fac
            self.lp = fac
            self.base = fac

        tau_lp = 15.0
        a = dt / (tau_lp + dt)
        self.lp += a * (fac - self.lp)

        for e in obs.get("events", []) or []:
            try:
                kind = e["kind"]; te = float(e["t"])
            except Exception:
                continue
            key = (kind, te)
            if key in self.seen:
                continue
            self.seen.add(key)
            if kind in ("job_start", "pause_end"):
                delta = 6.85e6
            elif kind in ("job_end", "pause_start"):
                delta = -6.85e6
            else:
                continue
            self.trans.append([te, delta])
        self.trans.sort(key=lambda d: d[0])

        D = 60.0
        half = 0.5 * D
        while self.trans and t >= self.trans[0][0] + half:
            self.base += self.trans[0][1]
            self.trans.pop(0)

        frozen = bool(self.trans) and (t >= self.trans[0][0] - half)
        if not frozen:
            self.base = self.lp
            plan = self.lp
        else:
            plan = self.base
            for te, delta in self.trans:
                s = (t - (te - half)) / D
                if s <= 0.0:
                    continue
                elif s >= 1.0:
                    plan += delta
                else:
                    plan += delta * s * s * (3.0 - 2.0 * s)
            lo = float(obs.get("base_w", 2.294e6)) * 0.85
            hi = nameplate * 0.93
            if plan < lo:
                plan = lo
            elif plan > hi:
                plan = hi

        cap_soc = float(obs.get("cap_soc_kwh", 0.5 * self.cap_kwh))
        batt_soc = float(obs.get("battery_soc_kwh", 0.5 * self.batt_kwh))
        # Stronger SoC-aware plan shift: pull grid draw up well before the
        # cap can hit empty (and down before it fills).
        adj = -30000.0 * (cap_soc - 0.5 * self.cap_kwh) - 500.0 * (batt_soc - 0.5 * self.batt_kwh)
        if adj > 900000.0:
            adj = 900000.0
        elif adj < -900000.0:
            adj = -900000.0
        plan += adj

        slew = 0.0135 * nameplate
        max_step = slew * dt
        diff = plan - self.target
        if diff > max_step:
            diff = max_step
        elif diff < -max_step:
            diff = -max_step
        self.target += diff

        need = fac - self.target

        # Priority split: the cap is asked only to re-centre itself
        # (charge when low, discharge when high, up to 2 MW); the battery
        # takes everything else, almost instantly (tau 0.4 s). Whatever the
        # battery cannot take spills to the cap.
        cap_desired = (0.5 * self.cap_kwh - cap_soc) * 80000.0
        if cap_desired > 2000000.0:
            cap_desired = 2000000.0
        elif cap_desired < -2000000.0:
            cap_desired = -2000000.0
        # cap_desired here is the battery-side transfer: if cap is low we
        # want cap_w negative (charging), i.e. battery supplies need + charge.
        batt_desired = need - (-cap_desired) if False else need + cap_desired
        # Smooth the battery command only very slightly (edge duty for cap).
        ab = dt / (0.4 + dt)
        self.batt_lp += ab * (batt_desired - self.batt_lp)
        batt = self.batt_lp
        if batt > batt_kw_w:
            batt = batt_kw_w
        elif batt < -batt_kw_w:
            batt = -batt_kw_w
        # Battery rail guards: hand its share to the cap.
        if batt > 0.0 and batt_soc < 0.03 * self.batt_kwh:
            batt = 0.0
        elif batt < 0.0 and batt_soc > 0.97 * self.batt_kwh:
            batt = 0.0

        cap = need - batt
        burner = 0.0
        if cap < 0.0 and cap_soc > 0.97 * self.cap_kwh:
            # Stores full on charge side: burn the surplus on GPUs.
            gpu = float(obs.get("gpu_w", 0.0))
            gpu_max = float(obs.get("gpu_max_w", gpu))
            head = gpu_max - gpu
            if head > 0.0:
                burner = -cap if -cap < head else head
                cap += burner

        if batt > batt_kw_w: batt = batt_kw_w
        elif batt < -batt_kw_w: batt = -batt_kw_w
        if cap > cap_kw_w: cap = cap_kw_w
        elif cap < -cap_kw_w: cap = -cap_kw_w
        if burner < 0.0: burner = 0.0
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
