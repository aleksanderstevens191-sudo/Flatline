import math

DESIGN = {"battery_kwh": 1200.0, "battery_kw": 2400.0, "cap_kwh": 30.0, "cap_kw": 6000.0}

class Controller:
    def __init__(self):
        self.init=False
        self.f=[0.0]*6
        self.grid=0.0
        self.batt_f=0.0
        self.b_frac=0.5
        self.c_frac=0.5
        self.b_mode=0  # 0=kwh 1=frac 2=wh
        self.c_mode=0
        self.prev_G=None
        self.fb=0.0

    def _detect(self, raw, kwh):
        if raw is None: return 0
        try: v=float(raw)
        except Exception: return 0
        if kwh>10 and 0.35<=v<=0.65: return 1
        if abs(v-0.5*kwh)<=0.25*kwh: return 0
        if abs(v-500.0*kwh)<=250.0*kwh: return 2
        return 0
    def _conv(self, raw, kwh, mode, fallback):
        if raw is None or kwh<=0: return fallback
        try: v=float(raw)
        except Exception: return fallback
        if mode==1: return max(0.0,min(1.0,v))
        if mode==2: return max(0.0,min(1.0,v/(1000.0*kwh)))
        if 0.0<=v<=kwh*1.3: return v/kwh
        return fallback

    def step(self, obs):
        dt=float(obs.get("dt",0.02) or 0.02)
        if dt<=0 or dt>1.0: dt=0.02
        fac=float(obs["facility_w"])
        nameplate=float(obs.get("nameplate_w",0.0) or 0.0)
        if nameplate<=0: nameplate=13.763
        bkwh=1200.0; bkw=2400.0; ckwh=30.0; ckw=6000.0
        kw=nameplate/13.763  # obs units per kW? power in obs units = kW * kw ; if obs MW kw=0.001
        bkw_o=bkw*kw; ckw_o=ckw*kw
        t=float(obs.get("t",0.0))
        if not self.init:
            self.b_mode=self._detect(obs.get("battery_soc_kwh"), bkwh)
            self.c_mode=self._detect(obs.get("cap_soc_kwh"), ckwh)
        self.b_frac=self._conv(obs.get("battery_soc_kwh"), bkwh, self.b_mode, self.b_frac)
        self.c_frac=self._conv(obs.get("cap_soc_kwh"), ckwh, self.c_mode, self.c_frac)
        if not self.init:
            for i in range(6): self.f[i]=fac
            self.grid=fac; self.init=True; self.prev_G=fac
        # events
        vin=fac; events=obs.get("events") or []; best=1e18; exp=None
        for e in events:
            try: te=float(e.get("t",0.0)); kind=e.get("kind","")
            except Exception: continue
            dte=te-t
            if 0.0<dte<best:
                best=dte
                if kind=="job_start" or kind=="pause_end": exp=0.81*nameplate
                elif kind=="job_end": exp=0.261*nameplate
                elif kind=="pause_start": exp=0.30*nameplate
                else: exp=None
        if exp is not None and best<=92.0: vin=exp
        a=dt/(6.0+dt)
        x=vin
        for i in range(6):
            self.f[i]+=a*(x-self.f[i]); x=self.f[i]
        # SoC recentering bias
        bias=(0.5-self.c_frac)*0.025*nameplate + (0.5-self.b_frac)*0.010*nameplate
        lim=0.02*nameplate
        if bias>lim: bias=lim
        if bias<-lim: bias=-lim
        desired=x+bias
        max_d=0.007*nameplate*dt; d=desired-self.grid
        if d>max_d: d=max_d
        elif d<-max_d: d=-max_d
        self.grid+=d; G=self.grid
        S=fac-G
        # feedback from actual grid
        gp=obs.get("grid_w_prev")
        if gp is not None and self.prev_G is not None:
            try:
                err=float(gp)-self.prev_G
                if err==err and abs(err)<0.5*nameplate:
                    self.fb+= (dt/(1.0+dt))*(err-self.fb)
            except Exception: pass
        S+=0.6*self.fb
        self.prev_G=G
        # battery slow, cap fast
        ab=dt/(2.5+dt); self.batt_f+=ab*(S-self.batt_f)
        batt=self.batt_f
        # SoC tapers
        bf=self.b_frac; cf=self.c_frac
        if batt>0:  # discharge
            if bf<0.25: batt*=max(0.0,(bf-0.02)/0.23)
        else:
            if bf>0.75: batt*=max(0.0,(0.98-bf)/0.23)
        if batt>bkw_o: batt=bkw_o
        if batt<-bkw_o: batt=-bkw_o
        cap=S-batt
        if cap>0:
            if cf<0.25: cap*=max(0.0,(cf-0.02)/0.23)
        else:
            if cf>0.75: cap*=max(0.0,(0.98-cf)/0.23)
        if cap>ckw_o: cap=ckw_o
        if cap<-ckw_o: cap=-ckw_o
        resid=S-batt-cap
        # use battery leftover for resid
        if resid!=0.0:
            nb=batt+resid
            if nb>bkw_o: nb=bkw_o
            if nb<-bkw_o: nb=-bkw_o
            if resid>0 and bf<0.05: nb=batt
            if resid<0 and bf>0.95: nb=batt
            resid-=(nb-batt); batt=nb
        burner=0.0
        if resid<0.0:
            gpu=float(obs.get("gpu_w",0.0)); gmax=float(obs.get("gpu_max_w",gpu)); head=gmax-gpu
            if head>0:
                burner=-resid
                if burner>head: burner=head
        # internal soc fallback update
        self.b_frac=max(0.0,min(1.0,self.b_frac-batt*dt/3600.0/(bkwh*kw)))
        self.c_frac=max(0.0,min(1.0,self.c_frac-cap*dt/3600.0/(ckwh*kw)))
        return {"burner_w":float(burner),"battery_w":float(batt*1000.0),"cap_w":float(cap*1000.0)}
