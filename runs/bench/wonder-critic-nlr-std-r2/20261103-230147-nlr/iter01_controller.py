import math

DESIGN = {"battery_kwh": 600.0, "battery_kw": 1200.0, "cap_kwh": 35.0, "cap_kw": 5500.0}

class Controller:
    def __init__(self):
        self.f1 = None
        self.f2 = None
        self.target = None
        self.sb = 0.0
        self.t_prev = None
        self.ev_active = False
        self.ev_id = None
        self.ev_te = 0.0
        self.ev_start = 0.0
        self.ev_end = 0.0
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
        b_kw = float(design.get("battery_kw", DESIGN["battery_kw"])) * 1000.0 if float(design.get("battery_kw", 0)) < 10000 else float(design.get("battery_kw", DESIGN["battery_kw"]))
        # design values are in kW/kWh units per spec
        b_kw = float(design.get("battery_kw", DESIGN["battery_kw"])) * 1000.0
        c_kw = float(design.get("cap_kw", DESIGN["cap_kw"])) * 1000.0
        c_kwh = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        if self.f1 is None:
            self.f1 = fac
            self.f2 = fac
            self.target = fac
            self.sb = 0.0

        # --- second-order low-pass of facility (tau=6s per stage) ---
        tau = 6.0
        a = dt / (tau + dt)
        self.f1 += a * (fac - self.f1)
        self.f2 += a * (self.f1 - self.f2)

        # --- event anticipation ---
        # find nearest published future event
        ev = None
        ev_dt = 1e18
        try:
            for e in (obs.get("events") or []):
                te = float(e.get("t", 0.0))
                d = te - t
                if d > -30.0 and d < ev_dt:
                    ev_dt = d
                    ev = e
        except Exception:
            ev = None

        if (not self.ev_active) and ev is not None and ev_dt > 0.0:
            kind = str(ev.get("kind", ""))
            if kind in ("job_start", "pause_end"):
                post = base + 0.88 * gpu_max
            elif kind == "job_end":
                post = base + 0.11 * gpu_max
            elif kind == "pause_start":
                post = base + 0.15 * gpu_max
            else:
                post = self.f2
            delta = abs(post - self.target)
            if delta > 200000.0:
                vmax = 230000.0
                dur = delta * math.pi / (2.0 * vmax)
                if dur < 25.0:
                    dur = 25.0
                if dur > 85.0:
                    dur = 85.0
                if ev_dt <= 0.5 * dur + 2.0:
                    self.ev_active = True
                    self.ev_id = (float(ev.get("t", 0.0)), kind)
                    self.ev_te = float(ev.get("t", 0.0))
                    self.ev_dur = dur
                    self.ev_start = self.ev_te - 0.5 * dur
                    self.ev_end = self.ev_te + 0.5 * dur
                    self.ev_from = self.target
                    self.ev_to = post

        # aggregate SoC fraction (energy weighted)
        tot_kwh = b_kwh + c_kwh
        if tot_kwh > 1e-9:
            soc_frac = (b_soc + c_soc) / tot_kwh
        else:
            soc_frac = 0.5

        # --- desired grid target ---
        if self.ev_active:
            u = (t - self.ev_start) / self.ev_dur
            if u >= 1.0:
                self.ev_active = False
                desired = self.f2
            else:
                if u < 0.0:
                    u = 0.0
                s = 0.5 - 0.5 * math.cos(math.pi * u)
                desired = self.ev_from + (self.ev_to - self.ev_from) * s
        else:
            desired = self.f2

        # SoC recentering bias: high SoC -> lower grid target (discharge more)
        desired -= (soc_frac - 0.5) * 600000.0
        if desired < 0.0:
            desired = 0.0
        if desired > nameplate:
            desired = nameplate

        # rate-limit target to 0.24 MW/s (< 0.275 MW/s limit)
        max_d = 240000.0 * dt
        d = desired - self.target
        if d > max_d:
            d = max_d
        elif d < -max_d:
            d = -max_d
        self.target += d

        # --- total storage power needed: + discharge ---
        S = fac - self.target

        # battery takes low-passed share
        ab = dt / (4.0 + dt)
        self.sb += ab * (S - self.sb)
        batt = self.sb
        if batt > b_kw:
            batt = b_kw
        elif batt < -b_kw:
            batt = -b_kw
        cap = S - batt

        # shift load between stores to recenter supercap SoC (net zero on grid)
        if c_kwh > 1e-9:
            c_frac = c_soc / c_kwh
        else:
            c_frac = 0.5
        shift = (c_frac - 0.5) * 2500.0 * 1000.0 / 1000.0  # kW-ish scaled below
        shift = (c_frac - 0.5) * 2000000.0
        if shift > 1200000.0:
            shift = 1200000.0
        elif shift < -1200000.0:
            shift = -1200000.0
        cap += shift
        batt -= shift

        # enforce per-store power limits, spilling excess to the other store
        if cap > c_kw:
            batt += cap - c_kw
            cap = c_kw
        elif cap < -c_kw:
            batt += cap + c_kw
            cap = -c_kw
        if batt > b_kw:
            cap += batt - b_kw
            batt = b_kw
        elif batt < -b_kw:
            cap += batt + b_kw
            batt = -b_kw
        if cap > c_kw:
            cap = c_kw
        elif cap < -c_kw:
            cap = -c_kw

        # SoC edge protection: avoid commanding into a full/empty store
        burner = 0.0
        if b_kwh > 1e-9:
            bf = b_soc / b_kwh
            if bf <= 0.02 and batt > 0.0:
                batt = 0.0
            if bf >= 0.98 and batt < 0.0:
                burner += -batt
                batt = 0.0
        if c_kwh > 1e-9:
            cf = c_soc / c_kwh
            if cf <= 0.02 and cap > 0.0:
                cap = 0.0
            if cf >= 0.98 and cap < 0.0:
                burner += -cap
                cap = 0.0

        # if storage charging saturated, burner makes up the grid shortfall
        total_cmd = batt + cap
        need = S  # desired storage discharge
        short = need - total_cmd  # >0 means we need more discharge (cannot fix with burner)
        if short < 0.0:
            # need more charging than available: burner supplies grid directly
            burner += -short

        # burner limited by GPU headroom
        gpu_w = float(obs.get("gpu_w", fac - base))
        head = gpu_max - gpu_w
        if head < 0.0:
            head = 0.0
        if burner > head:
            burner = head
        if burner < 0.0:
            burner = 0.0

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
