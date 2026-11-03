import math
DESIGN = {"battery_kwh": 600.0, "battery_kw": 1200.0, "cap_kwh": 50.0, "cap_kw": 9000.0}
class Controller:
    def __init__(self):
        self.tau_slow = 35.0
        self.slow = None
        self.tgt = None
        self.batt_lp = 0.0
        self.high = 11.1e6
        self.low = 4.3e6
        self.cap_kwh = 50.0
        self.bat_kwh = 600.0
        self.cap_t = 25.0
        self.bat_t = 300.0
        self.RMAX = 200.0e3
        self.TAU_B = 12.0
    def step(self, obs):
        fac = obs["facility_w"]
        dt = obs["dt"]
        t = obs["t"]
        if dt <= 0:
            dt = 0.02
        if self.slow is None:
            self.slow = fac
            self.tgt = fac
        # adapt high/low
        if fac > 8.0e6:
            self.high += (fac - self.high) * dt / 60.0
        else:
            self.low += (fac - self.low) * dt / 60.0
        # slow lowpass
        a = dt / (self.tau_slow + dt)
        self.slow += (fac - self.slow) * a
        # find nearest pending event
        des = self.slow
        try:
            evs = obs.get("events", [])
        except Exception:
            evs = []
        best = None
        best_d = None
        for e in evs:
            try:
                te = e["t"]
                k = e["kind"]
            except Exception:
                continue
            d = te - t
            if d < -60.0:
                continue
            if best_d is None or d < best_d:
                # only consider future-ish; if d very large keep slow? still consider nearest
                best_d = d
                best = e
        if best is not None and best_d is not None and best_d < 95.0:
            k = best["kind"]
            if k == "job_start" or k == "pause_end":
                F = self.high
            elif k == "job_end" or k == "pause_start":
                F = self.low
            else:
                F = self.slow
            # clamp F to sane range
            des = F
        # rate limit tgt toward des
        dlt = des - self.tgt
        mx = self.RMAX * dt
        if dlt > mx:
            dlt = mx
        elif dlt < -mx:
            dlt = -mx
        self.tgt += dlt
        # SoC restoration offsets (small)
        cap_soc = obs["cap_soc_kwh"]
        bat_soc = obs["battery_soc_kwh"]
        off_c = (self.cap_t - cap_soc) * 5000.0
        if off_c > 200.0e3:
            off_c = 200.0e3
        elif off_c < -200.0e3:
            off_c = -200.0e3
        off_b = (self.bat_t - bat_soc) * 800.0
        if off_b > 150.0e3:
            off_b = 150.0e3
        elif off_b < -150.0e3:
            off_b = -150.0e3
        tgt_eff = self.tgt + off_c + off_b
        net = fac - tgt_eff
        # battery slow share
        ab = dt / (self.TAU_B + dt)
        self.batt_lp += (net - self.batt_lp) * ab
        # transfer to center cap: Px positive when cap high
        px = (cap_soc - self.cap_t) * 60000.0
        if px > 800.0e3:
            px = 800.0e3
        elif px < -800.0e3:
            px = -800.0e3
        batt_cmd = self.batt_lp - px
        # clip battery power
        if batt_cmd > 1200.0e3:
            batt_cmd = 1200.0e3
        elif batt_cmd < -1200.0e3:
            batt_cmd = -1200.0e3
        # SoC derate battery near limits (linear in last 10%)
        # discharge (positive) needs soc>0
        if batt_cmd > 0:
            avail = bat_soc * 3600.0 / max(dt, 1e-3)  # W that would empty in dt (huge) -> use energy margin
            # instead derate when soc low
            frac = bat_soc / self.bat_kwh
            if frac < 0.05:
                batt_cmd *= max(frac / 0.05, 0.0)
        else:
            frac = (self.bat_kwh - bat_soc) / self.bat_kwh
            if frac < 0.05:
                batt_cmd *= max(frac / 0.05, 0.0)
        cap_need = net - batt_cmd
        cap_cmd = cap_need
        if cap_cmd > 9000.0e3:
            cap_cmd = 9000.0e3
        elif cap_cmd < -9000.0e3:
            cap_cmd = -9000.0e3
        if cap_cmd > 0:
            frac = cap_soc / self.cap_kwh
            if frac < 0.05:
                cap_cmd *= max(frac / 0.05, 0.0)
            # hard empty guard
            if cap_soc < 0.2:
                cap_cmd = 0.0 if cap_cmd > 0 else cap_cmd
        else:
            frac = (self.cap_kwh - cap_soc) / self.cap_kwh
            if frac < 0.05:
                cap_cmd *= max(frac / 0.05, 0.0)
            if self.cap_kwh - cap_soc < 0.2:
                cap_cmd = 0.0 if cap_cmd < 0 else cap_cmd
        uncovered = net - batt_cmd - cap_cmd
        burner = 0.0
        if uncovered < -1.0:
            need = -uncovered
            max_burn = obs["gpu_max_w"] - obs["gpu_w"]
            if max_burn < 0:
                max_burn = 0.0
            if need > max_burn:
                need = max_burn
            burner = need
        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
