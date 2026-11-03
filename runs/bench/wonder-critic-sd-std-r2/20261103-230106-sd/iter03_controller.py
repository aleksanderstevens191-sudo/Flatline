import math

DESIGN = {"battery_kwh": 1500, "battery_kw": 3500, "cap_kwh": 60, "cap_kw": 9000}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.base = None
        self.seen = set()
        self.trans = []
        self.batt_lp = 0.0
        self.cap_kwh = 60.0
        self.batt_kwh = 1500.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        cap_kw_w = 9000000.0
        batt_kw_w = 3500000.0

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

        # SoC-aware target shift: low stored energy -> raise grid target
        # (charge / discharge less); high -> lower it. Prevents hard empty cliff.
        cap_soc = float(obs.get("cap_soc_kwh", 0.5 * self.cap_kwh))
        batt_soc = float(obs.get("battery_soc_kwh", 0.5 * self.batt_kwh))
        adj = -9000.0 * (cap_soc - 0.5 * self.cap_kwh) - 250.0 * (batt_soc - 0.5 * self.batt_kwh)
        if adj > 600000.0:
            adj = 600000.0
        elif adj < -600000.0:
            adj = -600000.0
        plan += adj

        slew = 0.0135 * nameplate
        max_step = slew * dt
        diff = plan - self.target
        if diff > max_step:
            diff = max_step
        elif diff < -max_step:
            diff = -max_step
        self.target += diff

        need = fac - self.target  # discharge(+) - charge(-) required

        # Battery takes the slow component of need; cap takes the rest.
        ab = dt / (2.0 + dt)
        self.batt_lp += ab * (need - self.batt_lp)
        batt = self.batt_lp
        if batt > batt_kw_w:
            batt = batt_kw_w
        elif batt < -batt_kw_w:
            batt = -batt_kw_w
        # Battery SoC guard: shift its share to the cap near the rails.
        if batt > 0.0 and batt_soc < 0.06 * self.batt_kwh:
            batt = 0.0
        elif batt < 0.0 and batt_soc > 0.94 * self.batt_kwh:
            batt = 0.0

        cap = need - batt
        burner = 0.0
        # Cap SoC guard: shift overflow to battery (beyond its LP share).
        if cap > cap_kw_w:
            extra = cap - cap_kw_w
            cap = cap_kw_w
            room = batt_kw_w - batt
            if extra > 0.0 and room > 0.0 and batt_soc > 0.02 * self.batt_kwh:
                add = extra if extra < room else room
                batt += add; cap -= add  # cap here is residual command recompute below
                cap = need - batt
        elif cap < -cap_kw_w:
            cap = -cap_kw_w

        if cap > 0.0 and cap_soc < 0.02 * self.cap_kwh:
            # cap empty: push everything possible to battery
            shift = cap
            room = batt_kw_w - batt
            if room > 0.0 and batt_soc > 0.02 * self.batt_kwh:
                add = shift if shift < room else room
                batt += add
            cap = need - batt
        if cap < 0.0 and cap_soc > 0.98 * self.cap_kwh:
            room = -batt_kw_w - batt  # negative
            if room < 0.0 and batt_soc < 0.98 * self.batt_kwh:
                batt += room if (need - (batt + room)) >= -cap_kw_w else 0.0
            cap = need - batt
            if cap < 0.0:
                # still need to absorb power but stores full: burn it
                gpu = float(obs.get("gpu_w", 0.0))
                gpu_max = float(obs.get("gpu_max_w", gpu))
                head = gpu_max - gpu
                absorb = -cap
                if head > 0.0:
                    burner = absorb if absorb < head else head
                cap = -(absorb - burner)
                if cap < -cap_kw_w:
                    cap = -cap_kw_w

        if burner < 0.0:
            burner = 0.0
        if batt > batt_kw_w: batt = batt_kw_w
        elif batt < -batt_kw_w: batt = -batt_kw_w
        if cap > cap_kw_w: cap = cap_kw_w
        elif cap < -cap_kw_w: cap = -cap_kw_w
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
