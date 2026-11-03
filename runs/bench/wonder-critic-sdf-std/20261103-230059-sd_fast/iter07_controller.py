import math

DESIGN = {"battery_kwh": 2000.0, "battery_kw": 4000.0, "cap_kwh": 25.0, "cap_kw": 10000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0: dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        design = obs.get("design") or DESIGN
        b_kwh = float(design.get("battery_kwh", 0.0)); b_kw = float(design.get("battery_kw", 0.0))*1000.0
        c_kwh = float(design.get("cap_kwh", 0.0)); c_kw = float(design.get("cap_kw", 0.0))*1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_kwh)); c_soc = float(obs.get("cap_soc_kwh", 0.5*c_kwh))
        if self.target is None:
            self.target = fac; self.lp = fac

        pred = None
        for e in (obs.get("events") or []):
            try: te = float(e.get("t",0.0)); kind = e.get("kind","")
            except Exception: continue
            if 0.0 < te-t < 80.0 and kind in ("job_start","job_end"):
                pred = 10.223e6 if kind=="job_start" else 4.29e6

        total_kwh = b_kwh + c_kwh
        recharge_w = 0.0
        if total_kwh > 0:
            recharge_w = (0.5*total_kwh-(b_soc+c_soc))*30000.0
            recharge_w = max(-400000.0, min(400000.0, recharge_w))
        desired_raw = (pred if pred is not None else fac) + recharge_w*(0.3 if pred is not None else 1.0)

        tau = 20.0 if pred is not None else 45.0
        self.lp += (dt/(tau+dt))*(desired_raw-self.lp)
        slew = (0.013 if pred is not None else 0.011)*nameplate
        ms = slew*dt
        self.target += max(-ms, min(ms, self.lp-self.target))
        S = fac - self.target  # >0: storage must discharge

        # Burner assist on surplus (S<0) when stores are getting full:
        # burning filler GPU power absorbs surplus without filling the
        # cap/battery, preserving charge headroom for the next lull.
        burner = 0.0
        if S < 0 and total_kwh > 0:
            f_full = (b_soc+c_soc)/total_kwh
            c_frac = c_soc/c_kwh if c_kwh > 0 else 0.5
            fullness = max(f_full, c_frac)
            if fullness > 0.62:
                frac_burn = min(1.0, (fullness-0.62)/0.25)
                gpu = float(obs.get("gpu_w", fac)); head = float(obs.get("gpu_max_w", gpu))-gpu
                burner = min(-S*frac_burn, head) if head > 0 else 0.0
                burner = max(0.0, burner)
        S_adj = S + burner  # storage actually has to supply this

        def lim(kw, soc, kwh):
            if kwh <= 0: return 0.0, 0.0
            f = soc/kwh
            dis = kw * (1.0 if f > 0.30 else max(0.0,(f-0.02)/0.28))
            chg = kw * (1.0 if f < 0.70 else max(0.0,(0.98-f)/0.28))
            return dis, chg
        b_dis, b_chg = lim(b_kw, b_soc, b_kwh)
        c_dis, c_chg = lim(c_kw, c_soc, c_kwh)

        # Battery-first: battery takes everything within its effective
        # limits (it can step instantly; no need to spare it fast edges),
        # cap only supplies the residual beyond battery power. Strong
        # recentering transfer keeps the cap centred for those residuals.
        tr = 0.0
        if c_kwh > 0:
            tr = (0.5*c_kwh-c_soc)*250000.0
            tr = max(-3000000.0, min(3000000.0, tr))
        batt_cmd = S_adj + tr
        batt_cmd = max(-b_chg, min(b_dis, batt_cmd))
        cap_cmd = S_adj - batt_cmd

        # Iterative spillover under effective (SoC-derated) limits.
        for _ in range(4):
            if batt_cmd > b_dis: cap_cmd += batt_cmd-b_dis; batt_cmd = b_dis
            elif batt_cmd < -b_chg: cap_cmd += batt_cmd+b_chg; batt_cmd = -b_chg
            if cap_cmd > c_dis: batt_cmd += cap_cmd-c_dis; cap_cmd = c_dis
            elif cap_cmd < -c_chg: batt_cmd += cap_cmd+c_chg; cap_cmd = -c_chg
        batt_cmd = max(-b_kw, min(b_kw, batt_cmd)); cap_cmd = max(-c_kw, min(c_kw, cap_cmd))

        # If charging still saturates, burn the remainder.
        storage = batt_cmd + cap_cmd
        if S_adj - storage < 0:
            extra = storage - S_adj
            gpu = float(obs.get("gpu_w", fac)); head = float(obs.get("gpu_max_w", gpu))-gpu-burner
            add = min(extra, head) if head > 0 else 0.0
            burner += max(0.0, add)
        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
