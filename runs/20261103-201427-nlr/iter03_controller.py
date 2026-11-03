import math

DESIGN = {"battery_kwh": 400.0, "battery_kw": 800.0, "cap_kwh": 45.0, "cap_kw": 8000.0}

class Controller:
    def __init__(self):
        self.init = False
        self.f1 = 0.0
        self.f2 = 0.0
        self.g = 0.0
        self.bf = 0.0
        self.pre = 0.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0 or dt > 1.0: dt = 0.02
        t = float(obs.get("t", 0.0))
        f = float(obs.get("facility_w", 0.0))
        gpu_w = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        design = obs.get("design") or DESIGN
        b_kw = float(design.get("battery_kw", 800.0))*1000.0
        c_kw = float(design.get("cap_kw", 8000.0))*1000.0
        b_kwh = float(design.get("battery_kwh", 400.0))
        c_kwh = float(design.get("cap_kwh", 45.0))
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5*c_kwh))

        if not self.init:
            self.f1=f; self.f2=f; self.g=f; self.bf=0.0; self.pre=f; self.init=True

        # Stronger smoothing: two cascaded LP, tau=28s each (~0.006 gain at 0.09Hz for the pair squared effect)
        tau = 28.0
        a = 1.0 - math.exp(-dt/tau)
        self.f1 += a*(f-self.f1)
        self.f2 += a*(self.f1-self.f2)
        desired = self.f2

        # ---- Event analysis ----
        ramp_rate = 80000.0
        evs = []
        for ev in (obs.get("events") or []):
            try: te=float(ev.get("t",0.0))
            except Exception: continue
            evs.append((te, ev.get("kind","")))
        evs.sort()
        # short-pause detection
        short_pause_end = None
        in_short_pause = False
        next_kind = None; next_dte = None
        for i,(te,kind) in enumerate(evs):
            dte = te - t
            if dte >= -200.0 and next_kind is None and dte > 0:
                next_kind=kind; next_dte=dte
            if kind=="pause_start":
                # find following pause_end
                for te2,k2 in evs[i+1:]:
                    if k2=="pause_end":
                        if 0 < te2-te <= 240.0:
                            if te-95.0 <= t < te2:
                                in_short_pause=True; short_pause_end=te2
                        break
        cap_target = 0.5
        if in_short_pause:
            desired = self.pre
            cap_target = 0.30
        else:
            self.pre = self.f2
            if next_kind in ("job_start","pause_end") and next_dte is not None and next_dte <= 95.0:
                desired = 0.90*nameplate
                cap_target = 0.75
            elif next_kind in ("job_end","pause_start") and next_dte is not None and next_dte <= 95.0:
                desired = self.f2
                cap_target = 0.25
            else:
                # past down event with no up soon: ramp down to post level
                for te,kind in reversed(evs):
                    if te <= t and t-te < 200.0:
                        if kind in ("job_end","pause_start"):
                            desired = 0.29*nameplate
                        break

        # slow battery SoC restoration
        if b_kwh>0:
            bias=(0.5-b_soc/b_kwh)*500000.0
            if bias>200000.0: bias=200000.0
            elif bias<-200000.0: bias=-200000.0
            desired += bias

        dg = desired-self.g
        md = ramp_rate*dt
        if dg>md: dg=md
        elif dg<-md: dg=-md
        self.g += dg
        g=self.g
        S = f-g

        # Split: battery low-passed S (tau 3.5s), cap remainder
        ab = 1.0-math.exp(-dt/3.5)
        self.bf += ab*(S-self.bf)
        b=self.bf; c=S-b

        # Cap SoC centring / event pre-positioning, grid-neutral via battery
        if c_kwh>0:
            tr=(c_soc/c_kwh-cap_target)*4000000.0
            if tr>1500000.0: tr=1500000.0
            elif tr<-1500000.0: tr=-1500000.0
            c+=tr; b-=tr

        # clamp battery with SoC guards, then cap = exact remainder
        if b>b_kw: b=b_kw
        elif b<-b_kw: b=-b_kw
        if b_kwh>0:
            if b>0 and b_soc<0.05*b_kwh: b*=max(0.0,b_soc/(0.05*b_kwh))
            if b<0 and b_soc>0.95*b_kwh: b*=max(0.0,(b_kwh-b_soc)/(0.05*b_kwh))
        c=S-b
        if c>c_kw: c=c_kw
        elif c<-c_kw: c=-c_kw
        if c_kwh>0:
            if c>0 and c_soc<0.03*c_kwh: c*=max(0.0,c_soc/(0.03*c_kwh))
            if c<0 and c_soc>0.97*c_kwh: c*=max(0.0,(c_kwh-c_soc)/(0.03*c_kwh))
        resid=S-b-c
        burner=0.0
        if resid<0.0:
            burner=-resid
            head=gpu_max-gpu_w
            if burner>head: burner=head
            if burner<0.0: burner=0.0
        elif resid>0.0:
            # discharge shortfall: push extra onto battery if headroom
            extra=b_kw-b
            if extra>0:
                add=resid if resid<extra else extra
                b+=add; resid-=add
        return {"burner_w": float(burner), "battery_w": float(b), "cap_w": float(c)}
