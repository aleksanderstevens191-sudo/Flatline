import math

DESIGN = {"battery_kwh": 1000.0, "battery_kw": 2000.0, "cap_kwh": 25.0, "cap_kw": 6000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp1 = None
        self.lp2 = None
        self.batt_lp = 0.0
        self.seen = set()
        self.pending = []
        self.active = None
        self.high_est = None
        self.low_est = None
        self.pause_starts = []
        self.in_pause = False
        self.pause_since = None
        self.long_pause_ramped = False
        self.known = []  # (t_event, kind)

    def _schedule(self, start, end, dest):
        # drop queued segments that would start before this one ends (stale)
        self.pending.append({"start": start, "end": end, "dest": dest, "from": None})
        self.pending.sort(key=lambda d: d["start"])

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"]); nameplate = float(obs["nameplate_w"])
        if self.target is None:
            self.target = fac; self.lp1 = fac; self.lp2 = fac
            self.high_est = 0.8077 * nameplate
            self.low_est = 0.3115 * nameplate
        self.lp1 += (dt/(40.0+dt))*(fac-self.lp1)
        self.lp2 += (dt/(90.0+dt))*(self.lp1-self.lp2)

        # ---- ingest events ----
        new_long_end = []
        for ev in obs.get("events", []):
            try:
                kind = ev["kind"]; te = float(ev["t"])
            except Exception:
                continue
            key = (kind, te)
            if key in self.seen:
                continue
            self.seen.add(key)
            self.known.append((te, kind))
            if kind == "pause_start":
                self.pause_starts.append(te)
            elif kind in ("job_start", "job_end"):
                if te > t:
                    dest = self.high_est if kind == "job_start" else self.low_est
                    self._schedule(te-90.0, te+90.0, dest)
            elif kind == "pause_end" and te > t:
                # matching start = latest pause_start before te
                st = None
                for s in self.pause_starts:
                    if s < te and (st is None or s > st): st = s
                dur = (te - st) if st is not None else 0.0
                if dur >= 45.0:
                    new_long_end.append(te)
        # schedule up-ramp for a long pause only if we have actually dropped
        for te in new_long_end:
            if self.target < self.high_est - 1200000.0 or (self.active is not None and self.active["dest"] < self.low_est + 500000.0):
                self._schedule(te-90.0, te+90.0, self.high_est)

        # ---- track pause state from known event times ----
        # determine latest event at or before t
        latest_kind = None; latest_te = -1.0
        for (te, kind) in self.known:
            if te <= t and te > latest_te:
                latest_te = te; latest_kind = kind
        if latest_kind in ("pause_start",):
            if not self.in_pause:
                self.in_pause = True; self.pause_since = latest_te; self.long_pause_ramped = False
        elif latest_kind in ("pause_end", "job_start", "job_end"):
            self.in_pause = False; self.pause_since = None

        # long pause: no end in sight 40 s after start -> ramp down to low
        if self.in_pause and not self.long_pause_ramped and self.pause_since is not None:
            if t - self.pause_since > 40.0:
                has_end = any(k == "pause_end" and te > self.pause_since for (te, k) in self.known)
                if not has_end:
                    self.active = None
                    self.pending = [p for p in self.pending if p["dest"] > self.low_est + 500000.0]
                    self._schedule(t, t+180.0, self.low_est)
                    self.long_pause_ramped = True

        if self.active is None and self.pending and self.pending[0]["start"] <= t:
            self.active = self.pending.pop(0)
            self.active["from"] = self.target

        if self.active is not None:
            seg = self.active
            p = (t - seg["start"]) / max(1.0, seg["end"]-seg["start"])
            if p >= 1.0:
                self.target = seg["dest"]; self.active = None
                self.lp1 = seg["dest"]; self.lp2 = seg["dest"]
            else:
                if p < 0.0: p = 0.0
                s = 0.5 - 0.5*math.cos(math.pi*p)
                self.target = seg["from"] + (seg["dest"]-seg["from"])*s
        else:
            design = obs["design"]
            edev = 0.0
            bkwh = float(design.get("battery_kwh",0.0)); ckwh = float(design.get("cap_kwh",0.0))
            if bkwh > 0: edev += float(obs["battery_soc_kwh"]) - 0.5*bkwh
            if ckwh > 0: edev += float(obs["cap_soc_kwh"]) - 0.5*ckwh
            soc_off = -edev*2000.0
            if soc_off > 600000.0: soc_off = 600000.0
            elif soc_off < -600000.0: soc_off = -600000.0
            goal = self.lp2 + soc_off
            diff = goal - self.target
            maxstep = 70000.0*dt
            if diff > maxstep: diff = maxstep
            elif diff < -maxstep: diff = -maxstep
            self.target += diff
            if abs(fac - self.lp2) < 0.02*nameplate:
                if fac > 0.55*nameplate:
                    self.high_est += (dt/(60.0+dt))*(self.lp2-self.high_est)
                elif fac < 0.45*nameplate:
                    self.low_est += (dt/(60.0+dt))*(self.lp2-self.low_est)

        delta = self.target - fac
        s_des = -delta
        # battery picks up share quickly (tau 6 s); cap handles the transient
        a_b = dt/(6.0+dt)
        self.batt_lp += a_b*(s_des-self.batt_lp)
        batt_cmd = self.batt_lp
        cap_cmd = s_des - batt_cmd

        design = obs["design"]
        bkwh = float(design.get("battery_kwh",0.0)); bkw = float(design.get("battery_kw",0.0))*1000.0
        ckwh = float(design.get("cap_kwh",0.0)); ckw = float(design.get("cap_kw",0.0))*1000.0

        # shift load off a nearly full/empty cap onto the battery
        if ckwh > 0:
            cf = float(obs["cap_soc_kwh"])/ckwh
            if cf > 0.8 and cap_cmd < 0.0:
                shift = min(-cap_cmd, (cf-0.8)*ckwh*360000.0)
                cap_cmd += shift; batt_cmd -= shift
            elif cf < 0.2 and cap_cmd > 0.0:
                shift = min(cap_cmd, (0.2-cf)*ckwh*360000.0)
                cap_cmd -= shift; batt_cmd += shift
        # rebalance cap SoC toward mid with battery (total unchanged)
        if ckwh > 0 and bkwh > 0:
            dev_c = float(obs["cap_soc_kwh"]) - 0.5*ckwh
            reb = dev_c*3600.0/60.0*1000.0
            if reb > 800000.0: reb = 800000.0
            elif reb < -800000.0: reb = -800000.0
            cap_cmd += reb; batt_cmd -= reb

        def clip(cmd, kw, soc, kwh):
            if kw <= 0 or kwh <= 0: return 0.0
            if cmd > kw: cmd = kw
            elif cmd < -kw: cmd = -kw
            if cmd > 0:
                mx = soc*3.6e6/dt*0.98
                if cmd > mx: cmd = mx
            elif cmd < 0:
                mx = (kwh-soc)*3.6e6/dt*0.98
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
