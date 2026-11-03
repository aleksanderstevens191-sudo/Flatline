import math

DESIGN = {"battery_kwh": 800.0, "battery_kw": 1600.0, "cap_kwh": 60.0, "cap_kw": 8000.0}
SCALE = 1000.0

class Controller:
    def __init__(self):
        self.init=False
        self.f1=self.f2=self.f3=self.f4=0.0
        self.grid=0.0
        self.batt_f=0.0
        self.b_frac=0.5
        self.c_frac=0.5

    def step(self, obs):
        dt=float(obs.get("dt",0.02) or 0.02)
        if dt<=0 or dt>1.0: dt=0.02
        fac=float(obs["facility_w"])
        nameplate=float(obs.get("nameplate_w",0.0) or 0.0)
        if nameplate<=fac*0.5: nameplate=fac if fac>0 else 13763000.0
        # if nameplate appears in different scale than fac, rescale it by ratio of gpu_max
        gmax0=float(obs.get("gpu_max_w",0.0) or 0.0)
        bkwh=800.0; bkw=1600.0; ckwh=60.0; ckw=8000.0
        # storage power limits expressed in fac units: convert kW->fac units.
        # fac unit is unknown; assume limit numeric in same system as returned commands later.
        # Here work in obs units assuming nameplate/fac ratio ~1, and kW limits are (kw/13763)*nameplate in MW-like scale.
        # Instead derive MW scale: nameplate corresponds to 13763 kW.
        kw_to_obs = nameplate/13763.0
        bkw_o=bkw*kw_to_obs; ckw_o=ckw*kw_to_obs
        t=float(obs.get("t",0.0))
        if not self.init:
            self.f1=self.f2=self.f3=self.f4=fac; self.grid=fac; self.init=True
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
        tau=12.0; a=dt/(tau+dt)
        self.f1+=a*(vin-self.f1); self.f2+=a*(self.f1-self.f2); self.f3+=a*(self.f2-self.f3); self.f4+=a*(self.f3-self.f4)
        bias=(0.5-self.c_frac)*0.04*nameplate + (0.5-self.b_frac)*0.01*nameplate
        if bias>0.018*nameplate: bias=0.018*nameplate
        if bias<-0.018*nameplate: bias=-0.018*nameplate
        desired=self.f4+bias
        max_d=0.0072*nameplate*dt; d=desired-self.grid
        if d>max_d: d=max_d
        elif d<-max_d: d=-max_d
        self.grid+=d; G=self.grid
        S=fac-G
        ab=dt/(10.0+dt); self.batt_f+=ab*(S-self.batt_f)
        batt=self.batt_f
        if batt>bkw_o: batt=bkw_o
        if batt<-bkw_o: batt=-bkw_o
        if self.b_frac<0.06 and batt>0: batt*=max(0.0,self.b_frac/0.06)
        if self.b_frac>0.94 and batt<0: batt*=max(0.0,(1.0-self.b_frac)/0.06)
        cap=S-batt
        if cap>ckw_o: cap=ckw_o
        if cap<-ckw_o: cap=-ckw_o
        if self.c_frac<0.06 and cap>0: cap*=max(0.0,self.c_frac/0.06)
        if self.c_frac>0.94 and cap<0: cap*=max(0.0,(1.0-self.c_frac)/0.06)
        resid=S-batt-cap
        if resid!=0.0:
            nb=batt+resid
            if nb>bkw_o: nb=bkw_o
            if nb<-bkw_o: nb=-bkw_o
            resid-=(nb-batt); batt=nb
        burner=0.0
        if resid<0.0:
            gpu=float(obs.get("gpu_w",0.0)); gmax=float(obs.get("gpu_max_w",gpu)); head=gmax-gpu
            if head>0:
                burner=-resid
                if burner>head: burner=head
        self.b_frac=max(0.0,min(1.0,self.b_frac-batt*dt/3600.0/(bkwh*kw_to_obs)))
        self.c_frac=max(0.0,min(1.0,self.c_frac-cap*dt/3600.0/(ckwh*kw_to_obs)))
        return {"burner_w":float(burner*SCALE),"battery_w":float(batt*SCALE),"cap_w":float(cap*SCALE)}
