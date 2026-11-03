import math
DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 120.0, "cap_kw": 9500.0}
class Controller:
    def __init__(self):
        self.tau = 60.0
        self.slow = None
        self.tgt = None
        self.high = 11.116e6
        self.low = 4.30e6
        self.RMAX = 200.0e3
        self.CAP = 120.0
        self.SOC_T = 105.0
        self.OFF_LIM = 250.0e3
        self.GAIN = 8000.0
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
            self.high += (fac - self.high) * dt / 120.0
        else:
            self.low += (fac - self.low) * dt / 120.0
        # slow average
        a = dt / (self.tau + dt)
        self.slow += (fac - self.slow) * a
        # desired: pre-ramp only for job events
        des = self.slow
        try:
            evs = obs.get("events", [])
        except Exception:
            evs = []
        nd = None
        nk = None
        for e in evs:
            try:
                te = float(e["t"])
                k = e["kind"]
            except Exception:
                continue
            if k != "job_start" and k != "job_end":
                continue
            d = te - t
            if d < -120.0:
                continue
            if d > 95.0:
                continue
            if d < 0:
                continue
            if nd is None or d < nd:
                nd = d
                nk = k
        if nk == "job_start":
            des = self.high
        elif nk == "job_end":
            des = self.low
        # rate limit tgt
        dd = des - self.tgt
        mx = self.RMAX * dt
        if dd > mx:
            dd = mx
        elif dd < -mx:
            dd = -mx
        self.tgt += dd
        cap_soc = obs["cap_soc_kwh"]
        off = (self.SOC_T - cap_soc) * self.GAIN
        if off > self.OFF_LIM:
            off = self.OFF_LIM
        elif off < -self.OFF_LIM:
            off = -self.OFF_LIM
        tgt_eff = self.tgt + off
        net = fac - tgt_eff
        cap_cmd = net
        if cap_cmd > 9500.0e3:
            cap_cmd = 9500.0e3
        elif cap_cmd < -9500.0e3:
            cap_cmd = -9500.0e3
        # SoC derate near limits
        if cap_cmd > 0:
            # need energy: soc kWh -> Wh
            # linear derate in last 3 kWh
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
            need = -uncovered
            mb = obs["gpu_max_w"] - obs["gpu_w"]
            if mb < 0:
                mb = 0.0
            if need > mb:
                need = mb
            burner = need
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_cmd)}
