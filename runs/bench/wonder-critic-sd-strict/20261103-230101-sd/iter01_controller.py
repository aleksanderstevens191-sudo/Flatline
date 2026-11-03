import math

DESIGN = {"battery_kwh": 500.0, "battery_kw": 1000.0, "cap_kwh": 40.0, "cap_kw": 5000.0}

class Controller:
    def __init__(self):
        self.idle_est = 4.272e6
        self.train_est = 11.116e6
        self.batt_lp = 0.0
        self.t_prev = None

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        # adapt level estimates slowly when clearly in a regime
        if fac > 9.0e6:
            self.train_est += 0.001 * (fac - self.train_est)
        elif fac < 6.0e6:
            self.idle_est += 0.001 * (fac - self.idle_est)
        delta_level = self.train_est - self.idle_est
        if delta_level < 1.0e6:
            delta_level = 1.0e6

        Tr = 170.0
        traj = self.idle_est
        for ev in obs.get("events", []):
            try:
                et = float(ev["t"])
                kind = ev["kind"]
            except Exception:
                continue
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
        bkwh = float(design.get("battery_kwh", 500.0))
        ckwh = float(design.get("cap_kwh", 40.0))
        bkw = float(design.get("battery_kw", 1000.0)) * 1000.0
        ckw = float(design.get("cap_kw", 5000.0)) * 1000.0
        bsoc = float(obs.get("battery_soc_kwh", 0.5 * bkwh))
        csoc = float(obs.get("cap_soc_kwh", 0.5 * ckwh))

        # slow SOC recentering (fights planned swings only weakly)
        excess_kwh = (bsoc - 0.5 * bkwh) + (csoc - 0.5 * ckwh)
        corr = -3000.0 * excess_kwh
        if corr > 200000.0:
            corr = 200000.0
        elif corr < -200000.0:
            corr = -200000.0
        target = traj + corr

        C = fac - target  # required storage discharge (+)

        # battery takes low-frequency part
        tau_b = 25.0
        alpha = dt / (tau_b + dt)
        self.batt_lp += alpha * (C - self.batt_lp)
        batt = self.batt_lp
        if batt > bkw:
            batt = bkw
        elif batt < -bkw:
            batt = -bkw
        # SOC guards for battery
        if bsoc <= 0.002 * max(bkwh, 1.0) and batt > 0:
            batt = 0.0
        if bsoc >= 0.998 * max(bkwh, 1.0) and batt < 0:
            batt = 0.0

        cap = C - batt
        if cap > ckw:
            cap = ckw
        elif cap < -ckw:
            cap = -ckw
        if csoc <= 0.002 * max(ckwh, 1.0) and cap > 0:
            cap = 0.0
        if csoc >= 0.998 * max(ckwh, 1.0) and cap < 0:
            cap = 0.0

        total = batt + cap
        residual = C - total  # >0 discharge shortfall; <0 charge shortfall
        burner = 0.0
        if residual < 0.0:
            burner = -residual
            # burner limited by plant to gpu_max-gpu_w; let plant clip if needed
            if burner < 0.0:
                burner = 0.0
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
