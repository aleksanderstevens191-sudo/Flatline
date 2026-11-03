import math

DESIGN = {"battery_kwh": 250.0, "battery_kw": 600.0, "cap_kwh": 35.0, "cap_kw": 8000.0}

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

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"]); nameplate = float(obs["nameplate_w"])
        if self.target is None:
            self.target = fac; self.lp1 = fac; self.lp2 = fac
            self.high_est = 0.8077 * nameplate
            self.low_est = 0.3115 * nameplate
        # cascaded smoothing of facility: kills the ~0.05 Hz square-wave ripple
        self.lp1 += (dt/(40.0+dt))*(fac-self.lp1)
        self.lp2 += (dt/(90.0+dt))*(self.lp1-self.lp2)

        # only job start/end get preview ramps; pauses (incl. rapid batch
        # cycling) are absorbed by storage around the smoothed mean
        for ev in obs.get("events", []):
            try:
                kind = ev["kind"]; te = float(ev["t"])
            except Exception:
                continue
            if kind not in ("job_start", "job_end"):
                continue
            key = (kind, te)
            if key in self.seen: continue
            self.seen.add(key)
            if te > t:
                dur = 180.0
                dest = self.high_est if kind == "job_start" else self.low_est
                self.pending.append({"kind": kind, "start": te-dur*0.5,
                                       "end": te+dur*0.5, "dest": dest, "from": None})
        self.pending.sort(key=lambda d: d["start"])

        if self.active is None and self.pending and self.pending[0]["start"] <= t:
            self.active = self.pending.pop(0)
            self.active["from"] = self.target
            self.active["dest"] = self.high_est if self.active["kind"] == "job_start" else self.low_est

        if self.active is not None:
            seg = self.active
            p = (t - seg["start"]) / max(1.0, seg["end"]-seg["start"])
            if p >= 1.0:
                self.target = seg["dest"]; self.active = None
                # reseed smoothers at the new level so they do not drag back
                self.lp1 = seg["dest"]; self.lp2 = seg["dest"]
            else:
                if p < 0.0: p = 0.0
                s = 0.5 - 0.5*math.cos(math.pi*p)
                self.target = seg["from"] + (seg["dest"]-seg["from"])*s
        else:
            design = obs["design"]
            # storage-SoC feedback: full stores -> lower target (discharge more),
            # empty stores -> raise target (charge more); ~5 min timescale
            edev = 0.0
            bkwh = float(design.get("battery_kwh",0.0)); ckwh = float(design.get("cap_kwh",0.0))
            if bkwh > 0: edev += float(obs["battery_soc_kwh"]) - 0.5*bkwh
            if ckwh > 0: edev += float(obs["cap_soc_kwh"]) - 0.5*ckwh
            goal = self.lp2 - edev*12000.0  # W per kWh of deviation
            diff = goal - self.target
            maxstep = 15000.0*dt
            if diff > maxstep: diff = maxstep
            elif diff < -maxstep: diff = -maxstep
            self.target += diff
            # track steady levels only when facility is stable and near target
            if abs(fac - self.lp2) < 0.02*nameplate:
                if fac > 0.55*nameplate:
                    self.high_est += (dt/(60.0+dt))*(self.lp2-self.high_est)
                elif fac < 0.45*nameplate:
                    self.low_est += (dt/(60.0+dt))*(self.lp2-self.low_est)

        delta = self.target - fac          # burner - storage_discharge
        s_des = -delta                     # desired total storage discharge
        a_b = dt/(20.0+dt)
        self.batt_lp += a_b*(s_des-self.batt_lp)
        batt_cmd = self.batt_lp
        cap_cmd = s_des - batt_cmd

        design = obs["design"]
        bkwh = float(design.get("battery_kwh",0.0)); bkw = float(design.get("battery_kw",0.0))*1000.0
        ckwh = float(design.get("cap_kwh",0.0)); ckw = float(design.get("cap_kw",0.0))*1000.0

        # rebalance cap SoC toward mid with the battery (total power unchanged)
        if ckwh > 0 and bkwh > 0:
            dev_c = float(obs["cap_soc_kwh"]) - 0.5*ckwh
            reb = dev_c*3600.0/30.0*1000.0
            if reb > 500000.0: reb = 500000.0
            elif reb < -500000.0: reb = -500000.0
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
