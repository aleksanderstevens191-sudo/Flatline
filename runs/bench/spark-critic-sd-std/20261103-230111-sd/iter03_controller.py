import math
DESIGN = {"battery_kwh": 350.0, "battery_kw": 700.0, "cap_kwh": 30.0, "cap_kw": 9000.0}
class Controller:
    def __init__(self):
        self.tau_slow = 80.0
        self.slow = None
        self.tgt = None
        self.batt_lp = 0.0
        self.high = 11.12e6
        self.low = 4.30e6
        self.RMAX = 240.0e3
        self.TAU_B = 18.0
        self.BAT_KWH = 350.0
        self.CAP_KWH = 30.0
        self.BAT_T = 175.0
        self.CAP_T = 15.0
    def step(self, obs):
        fac = obs["facility_w"]
        dt = obs["dt"]
        t = obs["t"]
        if dt <= 0:
            dt = 0.02
        if self.slow is None:
            self.slow = fac
            self.tgt = fac
            self.batt_lp = 0.0
        # adapt high/low slowly
        if fac > 8.0e6:
            self.high += (fac - self.high) * dt / 120.0
        else:
            self.low += (fac - self.low) * dt / 120.0
        a = dt / (self.tau_slow + dt)
        self.slow += (fac - self.slow) * a
        # desired grid level: feedforward only for job events
        des = self.slow
        try:
            evs = obs.get("events", [])
        except Exception:
            evs = []
        # find nearest future job event
        nj = None
        njd = None
        nk = None
        for e in evs:
            try:
                te = float(e["t"]); k = e["kind"]
            except Exception:
                continue
            if k not in ("job_start", "job_end"):
                continue
            d = te - t
            if d < -120.0:
                continue
            if njd is None or d < njd:
                njd = d; nk = k
        if nk is not None and njd is not None and njd < 92.0:
            if nk == "job_start":
                des = self.high
            else:
                des = self.low
        # rate limit tgt toward des
        dlt = des - self.tgt
        mx = self.RMAX * dt
        if dlt > mx:
            dlt = mx
        elif dlt < -mx:
            dlt = -mx
        self.tgt += dlt
        # small SoC recentering offsets
        cap_soc = obs["cap_soc_kwh"]
        bat_soc = obs["battery_soc_kwh"]
        off_b = (self.BAT_T - bat_soc) * 600.0
        if off_b > 80.0e3:
            off_b = 80.0e3
        elif off_b < -80.0e3:
            off_b = -80.0e3
        off_c = (self.CAP_T - cap_soc) * 4000.0
        if off_c > 80.0e3:
            off_c = 80.0e3
        elif off_c < -80.0e3:
            off_c = -80.0e3
        tgt_eff = self.tgt + off_b + off_c
        net = fac - tgt_eff
        # battery slow share
        ab = dt / (self.TAU_B + dt)
        self.batt_lp += (net - self.batt_lp) * ab
        batt_cmd = self.batt_lp
        # cap-centering transfer: if cap off target, shift to battery
        shift = (cap_soc - self.CAP_T) * 30000.0
        if shift > 500.0e3:
            shift = 500.0e3
        elif shift < -500.0e3:
            shift = -500.0e3
        batt_cmd = batt_cmd - shift
        if batt_cmd > 700.0e3:
            batt_cmd = 700.0e3
        elif batt_cmd < -700.0e3:
            batt_cmd = -700.0e3
        # SoC guard battery
        bf = bat_soc / self.BAT_KWH
        if batt_cmd > 0 and bf < 0.08:
            batt_cmd *= max(bf / 0.08, 0.0)
            if bat_soc <= 0.3:
                batt_cmd = 0.0 if batt_cmd > 0 else batt_cmd
        if batt_cmd < 0 and bf > 0.92:
            batt_cmd *= max((1.0 - bf) / 0.08, 0.0)
            if self.BAT_KWH - bat_soc <= 0.3:
                batt_cmd = 0.0 if batt_cmd < 0 else batt_cmd
        rem = net - batt_cmd
        # cap command = remainder, charge-first, burner only for excess when full
        cap_cmd = rem
        if cap_cmd > 9000.0e3:
            cap_cmd = 9000.0e3
        elif cap_cmd < -9000.0e3:
            cap_cmd = -9000.0e3
        cf = cap_soc / self.CAP_KWH
        if cap_cmd > 0:
            if cf < 0.03:
                cap_cmd *= max(cf / 0.03, 0.0)
            if cap_soc <= 0.05:
                cap_cmd = 0.0
        else:
            if cf > 0.97:
                cap_cmd *= max((1.0 - cf) / 0.03, 0.0)
            if self.CAP_KWH - cap_soc <= 0.05:
                cap_cmd = 0.0
        uncovered = rem - cap_cmd  # >0 discharge shortfall, <0 excess
        burner = 0.0
        if uncovered < -1.0:
            need = -uncovered
            max_burn = obs["gpu_max_w"] - obs["gpu_w"]
            if max_burn < 0:
                max_burn = 0.0
            if need > max_burn:
                need = max_burn
            burner = need
            # if burner capped, leave rest to charge (cap already max) -> grid will move, unavoidable
        # if discharge shortfall (uncovered>0), cannot use burner; grid must rise (fail). Try to boost battery discharge beyond lp? battery already max? attempt to use all available:
        # (no action)
        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
