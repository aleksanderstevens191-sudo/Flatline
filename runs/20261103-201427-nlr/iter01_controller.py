import math

DESIGN = {"battery_kwh": 200.0, "battery_kw": 400.0, "cap_kwh": 25.0, "cap_kw": 5000.0}

class Controller:
    def __init__(self):
        self.init = False
        self.f1 = 0.0
        self.f2 = 0.0
        self.g = 0.0
        self.bf = 0.0
        self.t_prev = None

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0 or dt > 1.0:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        f = float(obs.get("facility_w", 0.0))
        gpu_w = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        design = obs.get("design") or DESIGN
        b_cap = float(design.get("battery_kwh", 200.0)) * 1000.0  # Wh-scale not used directly
        b_kw = float(design.get("battery_kw", 400.0)) * 1000.0
        c_kw = float(design.get("cap_kw", 5000.0)) * 1000.0
        b_kwh = float(design.get("battery_kwh", 200.0))
        c_kwh = float(design.get("cap_kwh", 25.0))
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        if not self.init:
            self.f1 = f
            self.f2 = f
            self.g = f
            self.bf = 0.0
            self.init = True

        # Two-stage low-pass of facility demand (heavy attenuation >=0.05 Hz)
        tau = 18.0
        a = 1.0 - math.exp(-dt / tau)
        self.f1 += a * (f - self.f1)
        self.f2 += a * (self.f1 - self.f2)

        desired = self.f2

        # --- Scheduler-event anticipation: centre a rate-limited ramp on the event ---
        ramp_rate = 90000.0  # W/s, below 137.6 kW/s limit and 10s swing limit
        events = obs.get("events") or []
        best = None
        best_dt_ev = None
        for ev in events:
            try:
                te = float(ev.get("t", 0.0))
            except Exception:
                continue
            dte = te - t
            if -90.0 <= dte <= 120.0:
                if best is None or abs(dte) < abs(best_dt_ev):
                    best = ev
                    best_dt_ev = dte
        if best is not None:
            kind = best.get("kind", "")
            if kind in ("job_start", "pause_end"):
                post = 0.90 * nameplate
            elif kind in ("job_end", "pause_start"):
                post = 0.28 * nameplate
            else:
                post = None
            if post is not None:
                pre = self.f2
                D = post - pre
                if abs(D) > 0.5e6:
                    lead = abs(D) * 0.5 / ramp_rate
                    if 0.0 <= best_dt_ev <= lead + 2.0:
                        desired = 0.5 * (pre + post)
                    elif -lead - 30.0 <= best_dt_ev < 0.0:
                        desired = post

        # --- Slow SoC restoration bias (well below 0.05 Hz band) ---
        tot_kwh = b_kwh + c_kwh
        if tot_kwh > 0:
            soc_frac = (b_soc + c_soc) / tot_kwh
            bias = (0.5 - soc_frac) * 2.0e6
            if bias > 400000.0:
                bias = 400000.0
            elif bias < -400000.0:
                bias = -400000.0
            desired += bias

        # Rate-limit grid target
        dg = desired - self.g
        max_dg = ramp_rate * dt
        if dg > max_dg:
            dg = max_dg
        elif dg < -max_dg:
            dg = -max_dg
        self.g += dg
        g = self.g

        # Storage power needed: positive = discharge
        S = f - g

        # Battery takes low-frequency part of S
        ab = 1.0 - math.exp(-dt / 8.0)
        self.bf += ab * (S - self.bf)
        b = self.bf
        if b > b_kw:
            b = b_kw
        elif b < -b_kw:
            b = -b_kw
        # Battery SoC guards
        if b_kwh > 0:
            if b > 0 and b_soc < 0.06 * b_kwh:
                b *= max(0.0, b_soc / (0.06 * b_kwh))
            if b < 0 and b_soc > 0.94 * b_kwh:
                b *= max(0.0, (b_kwh - b_soc) / (0.06 * b_kwh))
        c = S - b
        if c > c_kw:
            c = c_kw
        elif c < -c_kw:
            c = -c_kw
        if c_kwh > 0:
            if c > 0 and c_soc < 0.05 * c_kwh:
                c *= max(0.0, c_soc / (0.05 * c_kwh))
            if c < 0 and c_soc > 0.95 * c_kwh:
                c *= max(0.0, (c_kwh - c_soc) / (0.05 * c_kwh))
        # Residual after cap clamp -> try battery fast headroom
        resid = S - b - c
        if resid != 0.0:
            b2 = b + resid
            if b2 > b_kw:
                b2 = b_kw
            elif b2 < -b_kw:
                b2 = -b_kw
            # respect battery SoC hard-ish guard
            if b_kwh > 0:
                if b2 > 0 and b_soc <= 0.01 * b_kwh:
                    b2 = b
                if b2 < 0 and b_soc >= 0.99 * b_kwh:
                    b2 = b
            c += (b2 - b)  # keep bookkeeping simple: fold into recompute below
            # Actually apply extra to battery, recompute residual
            resid = S - b2 - c
            b = b2
        burner = 0.0
        if resid < 0.0:
            # Cannot absorb enough (need grid above facility): burn filler power
            # resid = S-b-c negative means b+c > S, grid would be below g; burner raises it
            burner = -resid
            head = gpu_max - gpu_w
            if burner > head:
                burner = head
            if burner < 0.0:
                burner = 0.0
        return {"burner_w": float(burner), "battery_w": float(b), "cap_w": float(c)}
