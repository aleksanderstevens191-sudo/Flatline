import math

DESIGN = {"battery_kwh": 1600, "battery_kw": 3200, "cap_kwh": 40, "cap_kw": 9000}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.base = None
        self.seen = set()
        self.trans = []
        self.batt_lp = 0.0
        self.cap_kwh = 40.0
        self.batt_kwh = 1600.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        cap_kw_w = 9000000.0
        batt_kw_w = 3200000.0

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

        D = 55.0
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
        adj = -8000.0 * (cap_soc - 0.5 * self.cap_kwh) - 300.0 * (batt_soc - 0.5 * self.batt_kwh)
        if adj > 500000.0:
            adj = 500000.0
        elif adj < -500000.0:
            adj = -500000.0
        plan += adj

        slew = 0.014 * nameplate
        max_step = slew * dt
        diff = plan - self.target
        if diff > max_step:
            diff = max_step
        elif diff < -max_step:
            diff = -max_step
        self.target += diff

        need = fac - self.target

        # Battery takes almost everything except sub-second edges (tau 1.5 s):
        # its energy is huge, so following the 0.117 Hz wave and pause cycling
        # costs it only a few kWh and keeps the cap centred.
        ab = dt / (1.5 + dt)
        self.batt_lp += ab * (need - self.batt_lp)
        batt = self.batt_lp
        if batt > batt_kw_w:
            batt = batt_kw_w
        elif batt < -batt_kw_w:
            batt = -batt_kw_w

        # Strong battery<->cap transfer to re-centre the cap off-grid.
        transfer = (0.5 * self.cap_kwh - cap_soc) * 60000.0
        if transfer > 1200000.0:
            transfer = 1200000.0
        elif transfer < -1200000.0:
            transfer = -1200000.0
        batt += transfer
        if batt > batt_kw_w:
            batt = batt_kw_w
        elif batt < -batt_kw_w:
            batt = -batt_kw_w

        cap = need - batt
        burner = 0.0

        if cap > cap_kw_w:
            excess = cap - cap_kw_w
            room = batt_kw_w - batt
            if room > 0.0:
                add = excess if excess < room else room
                batt += add
                cap -= add
        elif cap < -cap_kw_w:
            excess = -cap - cap_kw_w
            room = batt + batt_kw_w
            if room > 0.0:
                sub = excess if excess < room else room
                batt -= sub
                cap += sub

        if cap > 0.0 and cap_soc < 0.03 * self.cap_kwh:
            room = batt_kw_w - batt
            if room > 0.0:
                add = cap if cap < room else room
                batt += add
                cap -= add
        elif cap < 0.0 and cap_soc > 0.97 * self.cap_kwh:
            room = batt + batt_kw_w
            if room > 0.0:
                sub = -cap if -cap < room else room
                batt -= sub
                cap += sub
            if cap < 0.0:
                gpu = float(obs.get("gpu_w", 0.0))
                gpu_max = float(obs.get("gpu_max_w", gpu))
                head = gpu_max - gpu
                if head > 0.0:
                    burner = -cap if -cap < head else head
                    cap += burner

        if batt > 0.0 and batt_soc < 0.02 * self.batt_kwh:
            cap += batt
            batt = 0.0
        elif batt < 0.0 and batt_soc > 0.98 * self.batt_kwh:
            cap += batt
            batt = 0.0

        if batt > batt_kw_w: batt = batt_kw_w
        elif batt < -batt_kw_w: batt = -batt_kw_w
        if cap > cap_kw_w: cap = cap_kw_w
        elif cap < -cap_kw_w: cap = -cap_kw_w
        if burner < 0.0: burner = 0.0
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
