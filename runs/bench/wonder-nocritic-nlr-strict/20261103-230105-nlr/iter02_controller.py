import math

DESIGN = {"battery_kwh": 1200, "battery_kw": 2400, "cap_kwh": 12, "cap_kw": 4000}

class Controller:
    def __init__(self):
        self.init=False
        self.g=0.0; self.f_lp=0.0; self.b_f=0.0
        self.train_est=None; self.low_est=None
        self.active=None; self.handled=[]

    def step(self, obs):
        t=float(obs.get("t",0.0)); dt=float(obs.get("dt",0.02))
        if dt<=0: dt=0.02
        fac=float(obs["facility_w"]); gpu=float(obs["gpu_w"])
        gpu_max=float(obs["gpu_max_w"]); nameplate=float(obs.get("nameplate_w",13.763e6))
        b_soc=float(obs.get("battery_soc_kwh",0.0)); c_soc=float(obs.get("cap_soc_kwh",0.0))
        b_kwh=float(DESIGN["battery_kwh"]); c_kwh=float(DESIGN["cap_kwh"])
        b_kw=float(DESIGN["battery_kw"])*1000.0; c_kw=float(DESIGN["cap_kw"])*1000.0
        if not self.init:
            self.init=True; self.g=fac; self.f_lp=fac; self.b_f=0.0; self.low_est=fac
            if fac>9.0e6: self.train_est=fac
        if fac>9.0e6:
            self.train_est=fac if self.train_est is None else (0.999*self.train_est+0.001*fac)
        elif fac<5.5e6:
            self.low_est=fac if self.low_est is None else (0.999*self.low_est+0.001*fac)
        self.f_lp += (fac-self.f_lp)*(dt/(90.0+dt))

        events=obs.get("events") or []
        # find an unhandled event whose window has started; allow preemption
        cand=None
        for ev in events:
            try:
                te=float(ev.get("t",1e18)); kind=ev.get("kind","")
            except Exception:
                continue
            if kind in ("job_start","pause_end"): start=te-90.0; end=te+20.0
            elif kind in ("job_end","pause_start"): start=te-20.0; end=te+90.0
            else: continue
            key=(te,kind)
            if key in self.handled: continue
            if start<=t<end:
                cand=(key,kind,start,end); break
        if cand is not None and (self.active is None or self.active["key"]!=cand[0]):
            key,kind,start,end=cand
            self.handled.append(key)
            if len(self.handled)>50: self.handled=self.handled[-50:]
            if kind in ("job_start","pause_end"):
                g1=self.train_est if self.train_est else 0.898*nameplate
            else:
                g1=self.low_est if self.low_est else 0.30*nameplate
            self.active={"key":key,"kind":kind,"start":start,"end":end,"g0":self.g,"g1":float(g1)}

        if self.active is not None:
            ac=self.active
            if t>=ac["end"]:
                self.active=None
                soc_corr=(b_soc-0.5*b_kwh)*4000.0
                soc_corr=max(-800e3,min(800e3,soc_corr))
                self.g += ((self.f_lp-soc_corr)-self.g)*(dt/(20.0+dt))
            else:
                p=(t-ac["start"])/(ac["end"]-ac["start"])
                p=max(0.0,min(1.0,p))
                s=0.5-0.5*math.cos(math.pi*p)
                self.g=ac["g0"]+(ac["g1"]-ac["g0"])*s
        else:
            soc_corr=(b_soc-0.5*b_kwh)*4000.0
            soc_corr=max(-800e3,min(800e3,soc_corr))
            self.g += ((self.f_lp-soc_corr)-self.g)*(dt/(20.0+dt))

        C=fac-self.g
        # battery: fast low-pass of compensation; cap: exact fast residual
        self.b_f += (C-self.b_f)*(dt/(0.8+dt))
        # correct-sign cap recentering: high cap SoC -> cap discharges more, battery less
        cap_bias=(c_soc-0.5*c_kwh)*200000.0
        cap_bias=max(-700e3,min(700e3,cap_bias))
        b_cmd=self.b_f-cap_bias
        b_cmd=max(-b_kw,min(b_kw,b_cmd))
        if b_soc<=0.01*b_kwh and b_cmd>0: b_cmd=0.0
        if b_soc>=0.99*b_kwh and b_cmd<0: b_cmd=0.0
        cap_cmd=C-b_cmd
        cap_cmd=max(-c_kw,min(c_kw,cap_cmd))
        if c_soc<=0.01*c_kwh and cap_cmd>0: cap_cmd=0.0
        if c_soc>=0.99*c_kwh and cap_cmd<0: cap_cmd=0.0
        resid=C-b_cmd-cap_cmd
        burner=0.0
        if resid<0:
            burner=-resid
            bmax=max(0.0,gpu_max-gpu)
            burner=min(burner,bmax)
        return {"burner_w":float(burner),"battery_w":float(b_cmd),"cap_w":float(cap_cmd)}
