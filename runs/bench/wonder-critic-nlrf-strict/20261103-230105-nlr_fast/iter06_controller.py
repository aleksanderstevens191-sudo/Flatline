import math

DESIGN = {"battery_kwh": 1500.0, "battery_kw": 3000.0, "cap_kwh": 40.0, "cap_kw": 6000.0}

class Controller:
    def __init__(self):
        self.init=False
        self.f=[0.0]*6
        self.grid=0.0
        self.batt_f=0.0
        self.b_frac=0.5
        self.c_frac=0.5
        self.b_mode=0
        self.c_mode=0

    def _detect(self, raw, kwh):
        if raw is None: return 0
        try: v=float(raw)
        except Exception: return 0
        if 0.2<=v<=0.8 and kwh>5: return 1
        if abs(v-500.0*kwh)<=300.0*kwh: return 2
        return 0
    def _conv(self, raw, kwh, mode, fb):
        if raw is None or kwh<=0: return fb
        try: v=float(raw)
        except Exception: return fb
        if mode==1: return max(0.0,min(1.0,v))
        if mode==2: return max(0.0,min(1.0,v/(1000.0*kwh)))
        if 0.0<=v<=kwh*1.3: return v/kwh
        return fb

    def step(self, obs):
        dt=float(obs.get("dt",0.02) or 0.02)
        if dt<=0 or dt>1.0: dt=0.02
        fac=float(obs["facility_w"])
        nameplate=float(obs.get("nameplate_w",0.0) or 0.0)
        if nameplate<=0: nameplate=13763.0
        kw=nameplate/13763.0
        bkwh=1500.0; bkw_o=3000.0*kw; ckwh=40.0; ckw_o=6000.0*kw
        t=float(obs.get("t",0.0))
        if not self.init:
            self.b_mode=self._detect(obs.get("battery_soc_kwh"), bkwh)
            self.c_mode=self._detect(obs.get("cap_soc_kwh"), ckwh)
            for i in range(6): self.f[i]=fac
            self.grid=fac; self.init=True
        self.b_frac=self._conv(obs.get("battery_soc_kwh"), bkwh, self.b_mode, self.b_frac)
        self.c_frac=self._conv(obs.get("cap_soc_kwh"), ckwh, self.c_mode, self.c_frac)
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
        a=dt/(6.0+dt); x=vin
        for i in range(6):
            self.f[i]+=a*(x-self.f[i]); x=self.f[i]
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
        ab=dt/(2.5+dt); self.batt_f+=ab*(S-self.batt_f)
        batt=self.batt_f; bf=self.b_frac; cf=self.c_frac
        if batt>0:
            if bf<0.20: batt*=max(0.0,(bf-0.02)/0.18)
        else:
            if bf>0.80: batt*=max(0.0,(0.98-bf)/0.18)
        if batt>bkw_o: batt=bkw_o
        if batt<-bkw_o: batt=-bkw_o
        cap=S-batt
        if cap>0:
            if cf<0.20: cap*=max(0.0,(cf-0.02)/0.18)
        else:
            if cf>0.80: cap*=max(0.0,(0.98-cf)/0.18)
        if cap>ckw_o: cap=ckw_o
        if cap<-ckw_o: cap=-ckw_o
        resid=S-batt-cap
        if resid!=0.0:
            nb=batt+resid
            if nb>bkw_o: nb=bkw_o
            if nb<-bkw_o: nb=-bkw_o
            if resid>0 and bf<0.04: nb=batt
            if resid<0 and bf>0.96: nb=batt
            resid-=(nb-batt); batt=nb
        burner=0.0
        if resid<0.0:
            gpu=float(obs.get("gpu_w",0.0)); gmax=float(obs.get("gpu_max_w",gpu)); head=gmax-gpu
            if head>0:
                burner=-resid
                if burner>head: burner=head
        self.b_frac=max(0.0,min(1.0,self.b_frac-batt*dt/3600.0/(bkwh*kw)))
        self.c_frac=max(0.0,min(1.0,self.c_frac-cap*dt/3600.0/(ckwh*kw)))
        return {"burner_w":float(burner),"battery_w":float(batt*1000.0),"cap_w":float(cap*1000.0)}
