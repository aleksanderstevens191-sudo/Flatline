import math

DESIGN = {"battery_kwh": 800.0, "battery_kw": 1600.0, "cap_kwh": 60.0, "cap_kw": 8000.0}

class Controller:
    def __init__(self):
        self.init=False
        self.f1=self.f2=self.f3=self.f4=0.0
        self.grid=0.0
        self.batt_f=0.0
        self.b_int=0.5
        self.c_int=0.5

    def _soc(self, obs, key, kwh, internal_frac):
        v = obs.get(key, None)
        if v is None or kwh<=0:
            return internal_frac*kwh
        try: v=float(v)
        except Exception: return internal_frac*kwh
        if v<0: return internal_frac*kwh
        if v<=kwh*1.2: return v
        if v<=kwh*1200.0: return v/1000.0
        return internal_frac*kwh

    def step(self, obs):
        dt=float(obs.get("dt",0.02) or 0.02)
        if dt<=0 or dt>1.0: dt=0.02
        fac=float(obs["facility_w"])
        nameplate=float(obs.get("nameplate_w",13763000.0) or 13763000.0)
        bkwh=800.0; bkw=1600.0; ckwh=60.0; ckw=8000.0
        bsoc=self._soc(obs,"battery_soc_kwh",bkwh,self.b_int)
        csoc=self._soc(obs,"cap_soc_kwh",ckwh,self.c_int)
        t=float(obs.get("t",0.0))

        if not self.init:
            self.f1=self.f2=self.f3=self.f4=fac
            self.grid=fac
            self.init=True

        # event feedforward from announcement time
        vin=fac
        events=obs.get("events") or []
        best=1e18; exp=None
        for e in events:
            try:
                te=float(e.get("t",0.0)); kind=e.get("kind","")
            except Exception: continue
            dte=te-t
            if 0.0<dte<best:
                best=dte
                if kind=="job_start" or kind=="pause_end": exp=0.81*nameplate
                elif kind=="job_end": exp=0.261*nameplate
                elif kind=="pause_start": exp=0.30*nameplate
                else: exp=None
        if exp is not None and best<=92.0:
            vin=exp

        tau=12.0; a=dt/(tau+dt)
        self.f1+=a*(vin-self.f1); self.f2+=a*(self.f1-self.f2)
        self.f3+=a*(self.f2-self.f3); self.f4+=a*(self.f3-self.f4)

        # SoC recentering: positive bias raises grid draw -> charges stores
        bias=0.0
        if ckwh>0: bias+=(0.5*ckwh-csoc)*12000.0
        if bkwh>0: bias+=(0.5*bkwh-bsoc)*800.0
        if bias>250000.0: bias=250000.0
        if bias<-250000.0: bias=-250000.0

        desired=self.f4+bias
        max_d=0.0072*nameplate*dt
        d=desired-self.grid
        if d>max_d: d=max_d
        elif d<-max_d: d=-max_d
        self.grid+=d
        G=self.grid

        S=fac-G
        # feedback: if actual previous grid above target, discharge more
        gp=obs.get("grid_w_prev",None)
        if gp is not None:
            try:
                err=float(gp)-G
                if err>0: S+=0.35*err
                elif err<0: S+=0.35*err
            except Exception: pass

        # battery slow component
        ab=dt/(10.0+dt)
        self.batt_f+=ab*(S-self.batt_f)
        batt=self.batt_f
        if batt>bkw: batt=bkw
        if batt<-bkw: batt=-bkw
        if bkwh>0:
            frac=bsoc/bkwh
            if frac<0.06 and batt>0: batt*=max(0.0,frac/0.06)
            if frac>0.94 and batt<0: batt*=max(0.0,(1.0-frac)/0.06)
        cap=S-batt
        if cap>ckw: cap=ckw
        if cap<-ckw: cap=-ckw
        if ckwh>0:
            frac=csoc/ckwh
            if frac<0.06 and cap>0: cap*=max(0.0,frac/0.06)
            if frac>0.94 and cap<0: cap*=max(0.0,(1.0-frac)/0.06)

        resid=S-batt-cap
        if resid!=0.0:
            nb=batt+resid
            if nb>bkw: nb=bkw
            if nb<-bkw: nb=-bkw
            if bkwh>0:
                frac=bsoc/bkwh
                if frac<0.03 and nb>0: nb=batt
                if frac>0.97 and nb<0: nb=batt
            resid-= (nb-batt); batt=nb

        burner=0.0
        if resid<0.0:
            gpu=float(obs.get("gpu_w",0.0)); gmax=float(obs.get("gpu_max_w",gpu))
            head=gmax-gpu
            if head>0:
                burner=-resid
                if burner>head: burner=head

        # internal soc estimates (discharge depletes)
        if bkwh>0: self.b_int=max(0.0,min(1.0,self.b_int - batt*dt/3600.0/bkwh))
        if ckwh>0: self.c_int=max(0.0,min(1.0,self.c_int - cap*dt/3600.0/ckwh))
        return {"burner_w":float(burner),"battery_w":float(batt),"cap_w":float(cap)}
