import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 30.0, "cap_kw": 6000.0}

class Controller:
    def __init__(self):
        self.g = None
        self.ema = None
        self.rate = 95000.0  # W/s, below 0.01*nameplate=137.6kW/s

    def step(self, obs):
        t = obs["t"]; dt = obs["dt"]
        fac = obs["facility_w"]; name = obs["nameplate_w"]
        cap_kwh = obs["design"]["cap_kwh"]; cap_kw = obs["design"]["cap_kw"]
        if self.g is None:
            self.g = fac; self.ema = fac
        # low-pass of facility (tau 4 s)
        a = dt/(4.0+dt)
        self.ema += (fac-self.ema)*a

        target = self.ema
        # event pre-ramp: find next future event
        nxt = None
        for ev in obs.get("events", []):
            te = ev.get("t", 0.0)
            if te >= t-0.001:
                if nxt is None or te < nxt.get("t", 1e18):
                    nxt = ev
        if nxt is not None:
            te = nxt["t"]; kind = nxt.get("kind","")
            up = kind in ("job_start","pause_end")
            down = kind in ("job_end","pause_start")
            if up or down:
                post = name*0.74 if up else name*0.31
                mid = 0.5*(self.ema+post)
                dte = te-t
                if 0.0 <= dte:
                    need = abs(mid-self.g)/self.rate
                    if dte <= need+1.0:
                        target = mid
                elif dte > -30.0:
                    target = post

        # SoC centering bias (slow, skipped when pre-ramping to mid)
        if cap_kwh > 0 and target == self.ema:
            frac = obs["cap_soc_kwh"]/cap_kwh
            target -= (frac-0.5)*600000.0

        # move grid target at limited rate
        d = target-self.g
        mx = self.rate*dt
        if d > mx: d = mx
        elif d < -mx: d = -mx
        self.g += d

        e = fac - self.g  # need battery+cap-burner = e
        burner = 0.0; cap = 0.0
        if cap_kw > 0:
            cap = e
            if cap > cap_kw: cap = cap_kw
            elif cap < -cap_kw: cap = -cap_kw
            # SoC feasibility margins
            if dt > 0 and cap_kwh > 0:
                if cap > 0:
                    mxp = obs["cap_soc_kwh"]*3600000.0/dt
                    if cap > mxp: cap = mxp
                elif cap < 0:
                    mxp = (cap_kwh-obs["cap_soc_kwh"])*3600000.0/dt
                    if -cap > mxp: cap = -mxp
            rem = e - cap
            if rem < 0.0:
                burner = -rem
                head = obs["gpu_max_w"]-obs["gpu_w"]
                if burner > head: burner = head
                if burner < 0: burner = 0.0
        else:
            if e < 0:
                burner = min(-e, max(0.0, obs["gpu_max_w"]-obs["gpu_w"]))
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
