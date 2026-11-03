import math

DESIGN = {"battery_kwh": 1000.0, "battery_kw": 2000.0, "cap_kwh": 45.0, "cap_kw": 10000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp1 = None
        self.lp2 = None
        self.seen = set()
        self.pending = []
        self.active = None
        self.high_est = None
        self.low_est = None
        self.pause_starts = []
        self.pause_ends = []
        self.known = []

    def _schedule(self, start, end, dest, kind, ev_t):
        if end <= start: end = start + 10.0
        self.pending.append({"start": start, "end": end, "dest": dest,
                             "kind": kind, "ev_t": ev_t, "from": None})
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

        for ev in obs.get("events", []):
            try:
                kind = ev["kind"]; te = float(ev["t"])
            except Exception:
                continue
            key = (kind, te)
            if key in self.seen: continue
            self.seen.add(key)
            self.known.append((te, kind))
            if kind == "pause_start":
                self.pause_starts.append(te)
                if te > t:
                    # down-ramp only starts AT the pause; activation re-checks duration
                    self._schedule(te, te+240.0, self.low_est, kind, te)
            elif kind == "pause_end":
                self.pause_ends.append(te)
                if te > t:
                    # up-ramp finishes AT the end; pre-empts any down-ramp
                    self.active = None
                    self.pending = [p for p in self.pending if p["dest"] > self.low_est + 500000.0]
                    self._schedule(max(t, te-90.0), te, self.high_est, kind, te)
            elif kind == "job_start":
                if te > t:
                    self.active = None
                    self.pending = [p for p in self.pending if p["dest"] > self.low_est + 500000.0]
                    self._schedule(max(t, te-90.0), te, self.high_est, kind, te)
            elif kind == "job_end":
                if te > t:
                    self._schedule(te, te+240.0, self.low_est, kind, te)

        if self.active is None and self.pending and self.pending[0]["start"] <= t:
            seg = self.pending.pop(0)
            if seg["kind"] == "pause_start":
                # cancel if this turns out to be a short pause
                dur = None
                for e in self.pause_ends:
                    if e > seg["ev_t"] and (dur is None or e - seg["ev_t"] < dur):
                        dur = e - seg["ev_t"]
                if dur is not None and dur < 150.0:
                    seg = None
            if seg is not None:
                seg["from"] = self.target
                if seg["kind"] in ("job_start", "pause_end"):
                    seg["dest"] = self.high_est
                elif seg["kind"] in ("job_end", "pause_start"):
                    seg["dest"] = self.low_est
                self.active = seg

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
            bkwh = float(design.get("battery_kwh",0.0)); ckwh = float(design.get("cap_kwh",0.0))
            off = 0.0
            if bkwh > 0:
                off += -(float(obs["battery_soc_kwh"]) - 0.5*bkwh)*1500.0
            if ckwh > 0:
                off += -(float(obs["cap_soc_kwh"]) - 0.5*ckwh)*15000.0
            if off > 700000.0: off = 700000.0
            elif off < -700000.0: off = -700000.0
            goal = self.lp2 + off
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

        design = obs["design"]
        bkwh = float(design.get("battery_kwh",0.0)); bkw = float(design.get("battery_kw",0.0))*1000.0
        ckwh = float(design.get("cap_kwh",0.0)); ckw = float(design.get("cap_kw",0.0))*1000.0

        batt_cmd = s_des
        if batt_cmd > bkw: batt_cmd = bkw
        elif batt_cmd < -bkw: batt_cmd = -bkw
        cap_cmd = s_des - batt_cmd

        # rebalance cap SoC toward mid with battery, respecting battery limits
        if ckwh > 0 and bkwh > 0:
            dev_c = float(obs["cap_soc_kwh"]) - 0.5*ckwh
            reb = dev_c*3600.0/60.0*1000.0
            if reb > 800000.0: reb = 800000.0
            elif reb < -800000.0: reb = -800000.0
            # batt_cmd -= reb must stay in [-bkw, bkw]
            lo = batt_cmd - bkw; hi = batt_cmd + bkw
            if reb < lo: reb = lo
            elif reb > hi: reb = hi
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
        # cap takes whatever the (possibly SoC-clipped) battery could not
        cap_cmd = s_des - batt_cmd
        if ckwh > 0:
            dev_c = float(obs["cap_soc_kwh"]) - 0.5*ckwh
            reb = dev_c*3600.0/60.0*1000.0
            if reb > 800000.0: reb = 800000.0
            elif reb < -800000.0: reb = -800000.0
            cap_cmd += reb
        cap_cmd = clip(cap_cmd, ckw, float(obs["cap_soc_kwh"]), ckwh)

        burner = delta + batt_cmd + cap_cmd
        max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
        if max_burn < 0: max_burn = 0.0
        if burner < 0.0: burner = 0.0
        elif burner > max_burn: burner = max_burn
        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
