import math
DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 70.0, "cap_kw": 9000.0}
class Controller:
    def __init__(self):
        self.tgt = None
        self.job_mean = 11.116e6
        self.low = 4.30e6
        self.RMAX = 200.0e3
        self.CAP = 70.0
        self.SOC_T = 35.0
        self.off_f = 0.0
        self.BUF = 2.0
    def step(self, obs):
        fac = obs["facility_w"]
        dt = obs["dt"]
        t = obs["t"]
        if dt <= 0:
            dt = 0.02
        if self.tgt is None:
            self.tgt = fac
        try:
            evs = obs.get("events", [])
        except Exception:
            evs = []
        # last job event in past
        last_job_t = None
        last_job_k = None
        next_end_d = None
        for e in evs:
            try:
                te = float(e["t"]); k = e["kind"]
            except Exception:
                continue
            d = te - t
            if d <= 0:
                if k == "job_start" or k == "job_end":
                    if last_job_t is None or te > last_job_t:
                        last_job_t = te; last_job_k = k
            else:
                if d > 95.0:
                    continue
                if k == "job_end":
                    if next_end_d is None or d < next_end_d:
                        next_end_d = d
        if last_job_k == "job_start":
            in_job = True
        elif last_job_k == "job_end":
            in_job = False
        else:
            in_job = fac > 8.0e6
        # adapt estimators
        if in_job:
            self.job_mean += (fac - self.job_mean) * dt / 60.0
        else:
            self.low += (fac - self.low) * dt / 60.0
        # desired base
        if in_job:
            des = self.job_mean
        else:
            des = self.low
        # just-in-time pre-ramp for job_end (down) only
        if next_end_d is not None and in_job:
            need = abs(self.low - self.tgt) / self.RMAX
            if next_end_d <= need + self.BUF:
                des = self.low
        # rate limit
        dd = des - self.tgt
        mx = self.RMAX * dt
        if dd > mx:
            dd = mx
        elif dd < -mx:
            dd = -mx
        self.tgt += dd
        # slow SoC recentering (small)
        cap_soc = obs["cap_soc_kwh"]
        off_raw = (self.SOC_T - cap_soc) * 1000.0
        if off_raw > 50.0e3:
            off_raw = 50.0e3
        elif off_raw < -50.0e3:
            off_raw = -50.0e3
        ao = dt / (30.0 + dt)
        self.off_f += (off_raw - self.off_f) * ao
        tgt_eff = self.tgt + self.off_f
        net = fac - tgt_eff
        cap_cmd = net
        if cap_cmd > 9000.0e3:
            cap_cmd = 9000.0e3
        elif cap_cmd < -9000.0e3:
            cap_cmd = -9000.0e3
        if cap_cmd > 0:
            if cap_soc < 2.0:
                cap_cmd *= max(cap_soc / 2.0, 0.0)
                if cap_soc <= 0.02:
                    cap_cmd = 0.0
        else:
            head = self.CAP - cap_soc
            if head < 2.0:
                cap_cmd *= max(head / 2.0, 0.0)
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
