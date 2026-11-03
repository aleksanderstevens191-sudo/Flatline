import math

DESIGN = {"battery_kwh": 3000, "battery_kw": 6000, "cap_kwh": 5, "cap_kw": 3000}

class Controller:
    def __init__(self):
        self.init=False
        self.g=0.0; self.f_lp=0.0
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
            self.init=True; self.g=fac; self.f_lp=fac; self.low_est=fac
            if fac>9.0e6: self.train_est=fac
        if fac>9.0e6:
            self.train_est=fac if self.train_est is None else (0.999*self.train_est+0.001*fac)
        elif fac<5.5e6:
            self.low_est=fac if self.low_est is None else (0.999*self.low_est+0.001*fac)
        self.f_lp += (fac-self.f_lp)*(dt/(90.0+dt))

        events=obs.get("events") or []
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
            g1=(self.train_est if self.train_est else 0.898*nameplate) if kind in ("job_start","pause_end") else (self.low_est if self.low_est else 0.30*nameplate)
            self.active={"key":key,"kind":kind,"start":start,"end":end,"g0":self.g,"g1":float(g1)}

        if self.active is not None:
            ac=self.active
            if t>=ac["end"]:
                self.active=None
                g_des=self.f_lp-max(-700e3,min(700e3,(b_soc-0.5*b_kwh)*2000.0))
            else:
                p=max(0.0,min(1.0,(t-ac["start"])/(ac["end"]-ac["start"])))
                s=0.5-0.5*math.cos(math.pi*p)
                g_des=ac["g0"]+(ac["g1"]-ac["g0"])*s
        else:
            g_des=self.f_lp-max(-700e3,min(700e3,(b_soc-0.5*b_kwh)*2000.0))

        dg=g_des-self.g
        max_dg=60000.0*dt
        if dg>max_dg: dg=max_dg
        elif dg<-max_dg: dg=-max_dg
        self.g+=dg

        C=fac-self.g
        b_cmd=max(-b_kw,min(b_kw,C))
        if b_soc<=0.005*b_kwh and b_cmd>0: b_cmd=0.0
        if b_soc>=0.995*b_kwh and b_cmd<0: b_cmd=0.0
        R=C-b_cmd
        cap_cmd=0.0; burner=0.0
        if R>0:
            cap_cmd=min(R,c_kw)
            if c_soc<=0.005*c_kwh: cap_cmd=0.0
            R-=cap_cmd
        elif R<0:
            # burner absorbs overflow beyond battery charging first (free, instant)
            burner=min(-R, max(0.0,gpu_max-gpu))
            R+=burner
            if R<0:
                cap_cmd=max(R,-c_kw)
                if c_soc>=0.995*c_kwh: cap_cmd=0.0
                R-=cap_cmd
        # cap SoC recentering via battery when neither saturated
        if abs(b_cmd)<0.95*b_kw and abs(cap_cmd)<0.95*c_kw:
            dev=(0.5*c_kwh-c_soc)
            if dev>0.3 or dev<-0.3:
                tr=max(-600e3,min(600e3,dev*250000.0))
                nb=max(-b_kw,min(b_kw,b_cmd+tr))
                actual=nb-b_cmd
                nc=cap_cmd-actual
                if -c_kw<=nc<=c_kw:
                    if not (c_soc<=0.005*c_kwh and nc>0) and not (c_soc>=0.995*c_kwh and nc<0):
                        if not (b_soc<=0.005*b_kwh and nb>0) and not (b_soc>=0.995*b_kwh and nb<0):
                            b_cmd,cap_cmd=nb,nc
        return {"burner_w":float(burner),"battery_w":float(b_cmd),"cap_w":float(cap_cmd)}
