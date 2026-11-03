import math

DESIGN = {"battery_kwh": 2250.0, "battery_kw": 4500.0, "cap_kwh": 30.0, "cap_kw": 9000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.s_low = 0.0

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

        # Stronger SoC recentering: if stores drift off centre, shift the
        # (slew-limited) grid target so storage stops draining/filling.
        total_kwh = b_kwh + c_kwh
        recharge_w = 0.0
        if total_kwh > 0:
            recharge_w = (0.5*total_kwh-(b_soc+c_soc))*30000.0
            recharge_w = max(-600000.0, min(600000.0, recharge_w))
        desired_raw = (pred if pred is not None else fac) + recharge_w*(0.3 if pred is not None else 1.0)

        tau = 20.0 if pred is not None else 45.0
        self.lp += (dt/(tau+dt))*(desired_raw-self.lp)
        slew = (0.013 if pred is not None else 0.011)*nameplate
        delta = self.lp-self.target
        ms = slew*dt
        self.target += max(-ms, min(ms, delta))
        S = fac - self.target

        # Faster split (0.5 s): battery assumes sustained load quickly,
        # cap only bridges edges and very fast content.
        self.s_low += (dt/(0.5+dt))*(S-self.s_low)
        batt_cmd = self.s_low
        cap_cmd = S - batt_cmd

        # Strong cap recentering through the battery (up to 3 MW).
        if c_kwh > 0:
            tr = (0.5*c_kwh-c_soc)*250000.0
            tr = max(-3000000.0, min(3000000.0, tr))
            cap_cmd -= tr; batt_cmd += tr

        def lim(kw, soc, kwh):
            if kwh <= 0: return 0.0, 0.0
            f = soc/kwh
            dis = kw * (1.0 if f > 0.25 else max(0.0,(f-0.03)/0.22))
            chg = kw * (1.0 if f < 0.75 else max(0.0,(0.97-f)/0.22))
            return dis, chg
        b_dis, b_chg = lim(b_kw, b_soc, b_kwh)
        c_dis, c_chg = lim(c_kw, c_soc, c_kwh)

        for _ in range(4):
            if batt_cmd > b_dis: cap_cmd += batt_cmd-b_dis; batt_cmd = b_dis
            elif batt_cmd < -b_chg: cap_cmd += batt_cmd+b_chg; batt_cmd = -b_chg
            if cap_cmd > c_dis: batt_cmd += cap_cmd-c_dis; cap_cmd = c_dis
            elif cap_cmd < -c_chg: batt_cmd += cap_cmd+c_chg; cap_cmd = -c_chg
        batt_cmd = max(-b_kw, min(b_kw, batt_cmd)); cap_cmd = max(-c_kw, min(c_kw, cap_cmd))

        storage = batt_cmd + cap_cmd
        burner = 0.0
        if S - storage < 0:
            burner = storage - S
            gpu = float(obs.get("gpu_w", fac)); head = float(obs.get("gpu_max_w", gpu))-gpu
            burner = min(burner, head) if head > 0 else 0.0
            burner = max(0.0, burner)
        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
