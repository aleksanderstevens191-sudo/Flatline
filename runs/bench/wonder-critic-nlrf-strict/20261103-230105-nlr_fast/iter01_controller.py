import math

DESIGN = {"battery_kwh": 500.0, "battery_kw": 1000.0, "cap_kwh": 90.0, "cap_kw": 7000.0}

class Controller:
    def __init__(self):
        self.init = False
        self.f1 = 0.0; self.f2 = 0.0; self.f3 = 0.0; self.f4 = 0.0
        self.grid = 0.0
        self.batt_f = 0.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02) or 0.02)
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0) or 13763000.0)
        design = obs.get("design") or DESIGN
        bkwh = float(design.get("battery_kwh", 500.0)); bkw = float(design.get("battery_kw", 1000.0))
        ckwh = float(design.get("cap_kwh", 90.0)); ckw = float(design.get("cap_kw", 7000.0))
        bsoc = float(obs.get("battery_soc_kwh", 0.5*bkwh))
        csoc = float(obs.get("cap_soc_kwh", 0.5*ckwh))
        t = float(obs.get("t", 0.0))

        if not self.init:
            self.f1=self.f2=self.f3=self.f4=fac
            self.grid=fac
            self.batt_f=0.0
            self.init=True

        # --- event feedforward: virtual facility input ---
        vin = fac
        events = obs.get("events") or []
        best_dt = 1e18; exp_level = None
        for e in events:
            try:
                te = float(e.get("t", 0.0)); kind = e.get("kind","")
            except Exception:
                continue
            dte = te - t
            if 0.0 < dte < best_dt:
                best_dt = dte
                if kind == "job_start" or kind == "pause_end":
                    exp_level = 0.81*nameplate
                elif kind == "job_end":
                    exp_level = 0.26*nameplate
                elif kind == "pause_start":
                    exp_level = 0.30*nameplate
                else:
                    exp_level = None
        if exp_level is not None and best_dt <= 38.0:
            vin = exp_level

        # --- 4-stage low-pass, tau=4s each ---
        tau = 4.0
        a = dt/(tau+dt)
        self.f1 += a*(vin-self.f1)
        self.f2 += a*(self.f1-self.f2)
        self.f3 += a*(self.f2-self.f3)
        self.f4 += a*(self.f3-self.f4)

        # --- SoC recentering bias (W) ---
        bias = 0.0
        if ckwh > 0:
            bias += (0.5*ckwh - csoc)*25000.0
        if bkwh > 0:
            bias += (0.5*bkwh - bsoc)*1500.0
        if bias > 350000.0: bias = 350000.0
        if bias < -350000.0: bias = -350000.0

        desired = self.f4 + bias

        # --- slew-limit grid target: 0.0075 frac/s ---
        max_rate = 0.0075*nameplate
        max_d = max_rate*dt
        d = desired - self.grid
        if d > max_d: d = max_d
        elif d < -max_d: d = -max_d
        self.grid += d
        G = self.grid

        # --- total storage needed ---
        S = fac - G  # battery+cap discharge power

        # battery takes slow component
        ab = dt/(6.0+dt)
        self.batt_f += ab*(S-self.batt_f)
        batt = self.batt_f
        if batt > bkw: batt = bkw
        if batt < -bkw: batt = -bkw
        # SoC soft limits for battery
        if bkwh > 0:
            if bsoc <= 0.01*bkwh and batt > 0: batt = 0.0
            if bsoc >= 0.99*bkwh and batt < 0: batt = 0.0
            # keep some discharge/charge headroom rate based on soc/dt handled by plant clip; soften near edges
            if bsoc < 0.05*bkwh and batt > 0: batt *= max(0.0, bsoc/(0.05*bkwh))
            if bsoc > 0.95*bkwh and batt < 0: batt *= max(0.0, (bkwh-bsoc)/(0.05*bkwh))
        else:
            batt = 0.0

        cap = S - batt
        if cap > ckw: cap = ckw
        if cap < -ckw: cap = -ckw
        if ckwh > 0:
            if csoc <= 0.005*ckwh and cap > 0: cap = 0.0
            if csoc >= 0.995*ckwh and cap < 0: cap = 0.0
            if csoc < 0.05*ckwh and cap > 0: cap *= max(0.0, csoc/(0.05*ckwh))
            if csoc > 0.95*ckwh and cap < 0: cap *= max(0.0, (ckwh-csoc)/(0.05*ckwh))
        else:
            cap = 0.0

        # residual after cap clamp -> shift to battery if room
        resid = S - batt - cap
        if resid != 0.0 and bkw > 0:
            add = resid
            nb = batt + add
            if nb > bkw: nb = bkw
            if nb < -bkw: nb = -bkw
            # respect soft soc again roughly
            if not (bkwh>0 and ((bsoc<=0.01*bkwh and nb>0) or (bsoc>=0.99*bkwh and nb<0))):
                cap_resid_used = nb - batt
                batt = nb
                resid -= cap_resid_used

        burner = 0.0
        # if still need more charging (resid<0 means grid below target), burner fills grid up
        if resid < 0.0:
            gpu = float(obs.get("gpu_w", 0.0)); gmax = float(obs.get("gpu_max_w", gpu))
            head = gmax - gpu
            if head > 0:
                burner = -resid
                if burner > head: burner = head
        # if resid>0 (need more discharge) burner cannot help

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
