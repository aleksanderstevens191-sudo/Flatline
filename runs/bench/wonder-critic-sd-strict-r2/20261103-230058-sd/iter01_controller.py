import math

DESIGN = {"battery_kwh": 300.0, "battery_kw": 600.0, "cap_kwh": 15.0, "cap_kw": 4500.0}

class Controller:
    def __init__(self):
        self.target = None
        self.fac_smooth = None
        self.batt_lp = 0.0
        self.seen = set()
        self.pending = []   # list of dicts
        self.active = None
        self.high_est = None
        self.low_est = None
        self.in_job = False
        self.t_prev = None

    def _dest(self, kind):
        if kind in ("job_start", "pause_end"):
            return self.high_est
        return self.low_est

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"]); nameplate = float(obs["nameplate_w"])
        if self.target is None:
            self.target = fac
            self.fac_smooth = fac
            self.high_est = 0.8077 * nameplate
            self.low_est = 0.3115 * nameplate
        # smoothed facility (slow, tau 15 s)
        a_s = dt / (15.0 + dt)
        self.fac_smooth += a_s * (fac - self.fac_smooth)

        # ingest events
        for ev in obs.get("events", []):
            try:
                kind = ev["kind"]; te = float(ev["t"])
            except Exception:
                continue
            key = (kind, te)
            if te <= t:  # update in_job from past events
                if kind in ("job_start", "pause_end"): self.in_job = True
                elif kind in ("job_end", "pause_start"): self.in_job = False
            if key in self.seen: continue
            self.seen.add(key)
            if te > t - 1.0:  # future event: schedule centred smooth ramp
                dur = 180.0
                start = te - dur * 0.5
                self.pending.append({"kind": kind, "t_event": te, "start": start,
                                       "end": te + dur * 0.5, "dest": self._dest(kind), "from": None})
        self.pending.sort(key=lambda d: d["start"])

        # adapt steady level estimates when not ramping
        if self.active is None and not self.pending:
            pass
        # activate segment
        if self.active is None and self.pending and self.pending[0]["start"] <= t:
            self.active = self.pending.pop(0)
            self.active["from"] = self.target
            # re-estimate dest at activation for freshness
            self.active["dest"] = self._dest(self.active["kind"])

        # target update
        if self.active is not None:
            seg = self.active
            p = (t - seg["start"]) / max(1.0, seg["end"] - seg["start"])
            if p >= 1.0:
                self.target = seg["dest"]
                if seg["kind"] in ("job_start", "pause_end"): self.in_job = True
                else: self.in_job = False
                self.active = None
            else:
                if p < 0.0: p = 0.0
                s = 0.5 - 0.5 * math.cos(math.pi * p)
                self.target = seg["from"] + (seg["dest"] - seg["from"]) * s
        else:
            # slow follow of smoothed facility + battery SoC recentering offset
            design = obs["design"]
            bkwh = float(design.get("battery_kwh", 0.0))
            soc_adj = 0.0
            if bkwh > 0:
                dev = float(obs["battery_soc_kwh"]) - 0.5 * bkwh  # kWh
                soc_adj = -dev * 3600.0 / 600.0 * 1000.0  # W, ~10 min recentre
                if soc_adj > 80000.0: soc_adj = 80000.0
                elif soc_adj < -80000.0: soc_adj = -80000.0
            goal = self.fac_smooth + soc_adj
            diff = goal - self.target
            maxstep = 25000.0 * dt
            if diff > maxstep: diff = maxstep
            elif diff < -maxstep: diff = -maxstep
            self.target += diff
            # adapt level estimates from stable smoothed facility
            if self.in_job:
                self.high_est += (dt / (30.0 + dt)) * (self.fac_smooth - self.high_est)
            else:
                self.low_est += (dt / (30.0 + dt)) * (self.fac_smooth - self.low_est)

        delta = self.target - fac  # burner - storage_discharge = delta
        s_des = -delta  # desired total storage discharge (W)

        # battery takes low-passed share (tau 12 s); cap takes the rest
        a_b = dt / (12.0 + dt)
        self.batt_lp += a_b * (s_des - self.batt_lp)
        batt_cmd = self.batt_lp
        cap_cmd = s_des - batt_cmd

        design = obs["design"]
        bkwh = float(design.get("battery_kwh", 0.0)); bkw = float(design.get("battery_kw", 0.0)) * 1000.0
        ckwh = float(design.get("cap_kwh", 0.0)); ckw = float(design.get("cap_kw", 0.0)) * 1000.0

        # rebalance cap SoC toward mid using battery (keeps total storage power)
        if ckwh > 0 and bkwh > 0:
            dev_c = float(obs["cap_soc_kwh"]) - 0.5 * ckwh
            reb = dev_c * 3600.0 / 25.0 * 1000.0  # W to correct in ~25 s
            if reb > 600000.0: reb = 600000.0
            elif reb < -600000.0: reb = -600000.0
            cap_cmd += reb; batt_cmd -= reb

        # clip to power and (approx) SoC energy limits
        def clip(cmd, kw, soc, kwh):
            if kw <= 0 or kwh <= 0: return 0.0
            if cmd > kw: cmd = kw
            elif cmd < -kw: cmd = -kw
            if cmd > 0:
                mx = soc * 3.6e6 / dt * 0.98
                if cmd > mx: cmd = mx
            elif cmd < 0:
                mx = (kwh - soc) * 3.6e6 / dt * 0.98
                if cmd < -mx: cmd = -mx
            return cmd
        batt_cmd = clip(batt_cmd, bkw, float(obs["battery_soc_kwh"]), bkwh)
        cap_cmd = clip(cap_cmd, ckw, float(obs["cap_soc_kwh"]), ckwh)

        burner = delta + batt_cmd + cap_cmd
        max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
        if max_burn < 0: max_burn = 0.0
        if burner < 0.0: burner = 0.0
        elif burner > max_burn: burner = max_burn
        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
