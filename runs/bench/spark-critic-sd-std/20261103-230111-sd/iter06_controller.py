import math
DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 80.0, "cap_kw": 8000.0}
class Controller:
    def __init__(self):
        self.slow = None
        self.tgt = None
        self.high = 11.116e6
        self.low = 4.30e6
        self.RMAX = 200.0e3
        self.CAP = 80.0
        self.SOC_T = 40.0
        self.off_f = 0.0
        self.BUF = 2.0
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
            self.high += (fac - self.high) * dt / 180.0
        else:
            self.low += (fac - self.low) * dt / 180.0
        # parse events
        try:
            evs = obs.get("events", [])
        except Exception:
            evs = []
        last_job_t = None
        last_job_k = None
        last_pause_t = None
        last_pause_k = None
        next_down_dt = None
        next_down_F = None
        # mid from current high/low
        mid = (self.high + self.low) * 0.5
        for e in evs:
            try:
                te = float(e["t"]); k = e["kind"]
            except Exception:
                continue
            d = te - t
            if d <= 0:
                # past
                if k == "job_start" or k == "job_end":
                    if last_job_t is None or te > last_job_t:
                        last_job_t = te; last_job_k = k
                elif k == "pause_start" or k == "pause_end":
                    if last_pause_t is None or te > last_pause_t:
                        last_pause_t = te; last_pause_k = k
            else:
                # future: only consider announced (they all are) within 95s
                if d > 95.0:
                    continue
                if k == "job_end":
                    F = self.low
                    is_down = True
                elif k == "pause_start":
                    F = mid
                    is_down = True
                elif k == "job_start":
                    # up: post-ramp, ignore for pre
                    continue
                elif k == "pause_end":
                    # up: post-ramp, ignore
                    continue
                else:
                    continue
                if is_down:
                    if next_down_dt is None or d < next_down_dt:
                        next_down_dt = d
                        next_down_F = F
        if last_job_k == "job_start":
            in_job = True
        elif last_job_k == "job_end":
            in_job = False
        else:
            # no job event yet: infer from level
            in_job = fac > 8.0e6
        if last_pause_k == "pause_start":
            in_pause = True
        elif last_pause_k == "pause_end":
            in_pause = False
        else:
            in_pause = False
        # base desired (post-ramp for ups)
        if not in_job:
            des = self.low
        else:
            if in_pause:
                des = mid
            else:
                des = self.high
        # just-in-time pre-ramp for down steps only
        if next_down_dt is not None and next_down_F is not None:
            need = abs(next_down_F - self.tgt) / self.RMAX
            if next_down_dt <= need + self.BUF:
                des = next_down_F
        # rate limit
        dd = des - self.tgt
        mx = self.RMAX * dt
        if dd > mx:
            dd = mx
        elif dd < -mx:
            dd = -mx
        self.tgt += dd
        # slow SoC recentering
        cap_soc = obs["cap_soc_kwh"]
        off_raw = (self.SOC_T - cap_soc) * 1200.0
        if off_raw > 60.0e3:
            off_raw = 60.0e3
        elif off_raw < -60.0e3:
            off_raw = -60.0e3
        ao = dt / (30.0 + dt)
        self.off_f += (off_raw - self.off_f) * ao
        tgt_eff = self.tgt + self.off_f
        net = fac - tgt_eff
        cap_cmd = net
        if cap_cmd > 8000.0e3:
            cap_cmd = 8000.0e3
        elif cap_cmd < -8000.0e3:
            cap_cmd = -8000.0e3
        # SoC derate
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
