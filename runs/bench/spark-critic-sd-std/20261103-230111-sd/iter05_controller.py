import math
DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 120.0, "cap_kw": 9500.0}
class Controller:
    def __init__(self):
        self.tau = 120.0
        self.slow = None
        self.tgt = None
        self.high = 11.116e6
        self.low = 4.30e6
        self.RMAX = 200.0e3
        self.CAP = 120.0
        self.SOC_T = 72.0
        self.off_f = 0.0
        self.TAU_OFF = 30.0
        self.GAIN = 1500.0
        self.OFF_LIM = 100.0e3
    def step(self, obs):
        fac = obs["facility_w"]
        dt = obs["dt"]
        t = obs["t"]
        if dt <= 0:
            dt = 0.02
        if self.slow is None:
            self.slow = fac
            self.tgt = fac
        if fac > 8.0e6:
            self.high += (fac - self.high) * dt / 180.0
        else:
            self.low += (fac - self.low) * dt / 180.0
        a = dt / (self.tau + dt)
        self.slow += (fac - self.slow) * a
        des = self.slow
        try:
            evs = obs.get("events", [])
        except Exception:
            evs = []
        nd = None
        nk = None
        for e in evs:
            try:
                te = float(e["t"]); k = e["kind"]
            except Exception:
                continue
            if k != "job_start" and k != "job_end":
                continue
            d = te - t
            if d < 0 or d > 95.0:
                continue
            if nd is None or d < nd:
                nd = d; nk = k
        if nk is not None:
            F = self.high if nk == "job_start" else self.low
            need = abs(F - self.tgt) / self.RMAX
            # start ramp just in time (+3 s buffer)
            if nd <= need + 3.0:
                des = F
            else:
                des = self.slow
        dd = des - self.tgt
        mx = self.RMAX * dt
        if dd > mx:
            dd = mx
        elif dd < -mx:
            dd = -mx
        self.tgt += dd
        cap_soc = obs["cap_soc_kwh"]
        off_raw = (self.SOC_T - cap_soc) * self.GAIN
        if off_raw > self.OFF_LIM:
            off_raw = self.OFF_LIM
        elif off_raw < -self.OFF_LIM:
            off_raw = -self.OFF_LIM
        ao = dt / (self.TAU_OFF + dt)
        self.off_f += (off_raw - self.off_f) * ao
        tgt_eff = self.tgt + self.off_f
        net = fac - tgt_eff
        cap_cmd = net
        if cap_cmd > 9500.0e3:
            cap_cmd = 9500.0e3
        elif cap_cmd < -9500.0e3:
            cap_cmd = -9500.0e3
        if cap_cmd > 0:
            if cap_soc < 3.0:
                cap_cmd *= max(cap_soc / 3.0, 0.0)
                if cap_soc <= 0.02:
                    cap_cmd = 0.0
        else:
            head = self.CAP - cap_soc
            if head < 3.0:
                cap_cmd *= max(head / 3.0, 0.0)
                if head <= 0.02:
                    cap_cmd = 0.0
        uncovered = net - cap_cmd
        burner = 0.0
        if uncovered < 0:
            need_b = -uncovered
            mb = obs["gpu_max_w"] - obs["gpu_w"]
            if mb < 0:
                mb = 0.0
            if need_b > mb:
                need_b = mb
            burner = need_b
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_cmd)}
