import math

DESIGN = {"battery_kwh": 250.0, "battery_kw": 500.0, "cap_kwh": 12.0, "cap_kw": 7000.0}

class Controller:
    def __init__(self):
        self.f1 = None
        self.f2 = None
        self.target = None
        self.sb = 0.0
        self.ev_active = False
        self.ev_start = 0.0
        self.ev_dur = 1.0
        self.ev_from = 0.0
        self.ev_to = 0.0

    def step(self, obs):
        t = float(obs.get("t", 0.0))
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        fac = float(obs["facility_w"])
        gpu_max = float(obs.get("gpu_max_w", 11469000.0))
        base = float(obs.get("base_w", 2294000.0))
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        design = obs.get("design") or DESIGN
        b_kwh = float(design.get("battery_kwh", DESIGN["battery_kwh"]))
        c_kwh = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
        b_kw = float(design.get("battery_kw", DESIGN["battery_kw"])) * 1000.0
        c_kw = float(design.get("cap_kw", DESIGN["cap_kw"])) * 1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        if self.f1 is None:
            self.f1 = fac; self.f2 = fac; self.target = fac; self.sb = 0.0

        # shallower filter: spend band margin (was 2x) to cut storage throughput
        a = dt / (4.0 + dt)
        self.f1 += a * (fac - self.f1)
        self.f2 += a * (self.f1 - self.f2)

        if not self.ev_active:
            try:
                for e in (obs.get("events") or []):
                    kind = str(e.get("kind", ""))
                    if kind not in ("job_start", "job_end"):
                        continue
                    te = float(e.get("t", 0.0))
                    d = te - t
                    if d <= 0.0:
                        continue
                    if kind == "job_start":
                        post = base + 0.88 * gpu_max
                    else:
                        post = base + 0.11 * gpu_max
                    delta = abs(post - self.target)
                    if delta < 200000.0:
                        continue
                    vmax = 230000.0
                    dur = delta * math.pi / (2.0 * vmax)
                    if dur < 25.0: dur = 25.0
                    if dur > 85.0: dur = 85.0
                    if d <= 0.5 * dur + 2.0:
                        self.ev_active = True
                        self.ev_dur = dur
                        self.ev_start = te - 0.5 * dur
                        self.ev_from = self.target
                        self.ev_to = post
                    break
            except Exception:
                pass

        tot_kwh = b_kwh + c_kwh
        soc_frac = (b_soc + c_soc) / tot_kwh if tot_kwh > 1e-9 else 0.5

        if self.ev_active:
            u = (t - self.ev_start) / self.ev_dur
            if u >= 1.0:
                self.ev_active = False
                desired = self.f2
            else:
                if u < 0.0: u = 0.0
                s = 0.5 - 0.5 * math.cos(math.pi * u)
                desired = self.ev_from + (self.ev_to - self.ev_from) * s
        else:
            desired = self.f2

        desired -= (soc_frac - 0.5) * 800000.0
        if desired < 0.0: desired = 0.0
        if desired > nameplate: desired = nameplate

        max_d = 245000.0 * dt
        d = desired - self.target
        if d > max_d: d = max_d
        elif d < -max_d: d = -max_d
        self.target += d

        S = fac - self.target

        ab = dt / (0.5 + dt)
        self.sb += ab * (S - self.sb)

        b_frac = b_soc / b_kwh if b_kwh > 1e-9 else 0.5
        c_frac = c_soc / c_kwh if c_kwh > 1e-9 else 0.5
        b_dis = b_kw * min(1.0, max(0.0, b_frac / 0.10))
        b_chg = b_kw * min(1.0, max(0.0, (1.0 - b_frac) / 0.10))
        c_dis = c_kw * min(1.0, max(0.0, c_frac / 0.08))
        c_chg = c_kw * min(1.0, max(0.0, (1.0 - c_frac) / 0.08))

        batt = self.sb
        if batt > b_dis: batt = b_dis
        elif batt < -b_chg: batt = -b_chg
        cap = S - batt
        if cap > c_dis: cap = c_dis
        elif cap < -c_chg: cap = -c_chg
        rem = S - batt - cap
        if rem != 0.0:
            b2 = batt + rem
            if b2 > b_dis: b2 = b_dis
            elif b2 < -b_chg: b2 = -b_chg
            batt = b2
            rem = S - batt - cap
            if rem != 0.0:
                c2 = cap + rem
                if c2 > c_dis: c2 = c_dis
                elif c2 < -c_chg: c2 = -c_chg
                cap = c2

        # grid-neutral recentering of supercap via battery
        shift = (c_frac - 0.5) * 3000000.0
        if shift > 1500000.0: shift = 1500000.0
        elif shift < -1500000.0: shift = -1500000.0
        if shift != 0.0:
            nb = batt - shift
            nc = cap + shift
            if -b_chg <= nb <= b_dis and -c_chg <= nc <= c_dis:
                batt = nb; cap = nc

        burner = 0.0
        gpu_w = float(obs.get("gpu_w", fac - base))
        head = gpu_max - gpu_w
        if head < 0.0: head = 0.0

        # If supercap is getting full and we still need to charge, burn GPU
        # headroom instead (free capex; preserves cap headroom, grid unchanged)
        if cap < 0.0 and c_frac > 0.70:
            use = -cap * min(1.0, (c_frac - 0.70) / 0.20)
            if use > head: use = head
            if use > 0.0:
                cap += use
                burner += use
                head -= use

        short = S - batt - cap - burner
        if short < 0.0:
            add = -short
            if add > head: add = head
            burner += add
        if burner > gpu_max - gpu_w: burner = max(0.0, gpu_max - gpu_w)
        if burner < 0.0: burner = 0.0

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
