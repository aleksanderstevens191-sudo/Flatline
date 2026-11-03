import math

DESIGN = {"battery_kwh": 1800.0, "battery_kw": 3600.0, "cap_kwh": 15.0, "cap_kw": 9000.0}

class Controller:
    def __init__(self):
        self.g = None
        self.ema = None
        self.b_lp = 0.0
        self.rate = 110000.0

    def _step_event(self, obs):
        t = obs["t"]
        evs = sorted(obs.get("events", []), key=lambda e: e.get("t", 0.0))
        best = None
        for i, ev in enumerate(evs):
            te = ev.get("t", 0.0); kind = ev.get("kind", "")
            if te < t - 90.0:
                continue
            if kind in ("job_start", "job_end"):
                pass
            elif kind == "pause_start":
                dur = None
                for ev2 in evs[i+1:]:
                    if ev2.get("kind") == "pause_end":
                        dur = ev2.get("t", te) - te; break
                if dur is None or dur < 45.0:
                    continue
            elif kind == "pause_end":
                dur = None
                for ev2 in reversed(evs[:i]):
                    if ev2.get("kind") == "pause_start":
                        dur = te - ev2.get("t", te); break
                if dur is None or dur < 45.0:
                    continue
            else:
                continue
            if best is None or te < best.get("t", 1e18):
                best = ev
        return best

    def step(self, obs):
        t = obs["t"]; dt = obs["dt"] if obs["dt"] > 0 else 0.02
        fac = obs["facility_w"]; name = obs["nameplate_w"]
        dsgn = obs["design"]
        cap_kwh = float(dsgn["cap_kwh"]); cap_kw = float(dsgn["cap_kw"])*1000.0
        bat_kwh = float(dsgn["battery_kwh"]); bat_kw = float(dsgn["battery_kw"])*1000.0
        if self.g is None:
            self.g = fac; self.ema = fac
        a = dt/(45.0+dt)
        self.ema += (fac-self.ema)*a

        train = 10223000.0; idle = 4285000.0
        target = self.ema
        ev = self._step_event(obs)
        event_mode = False
        if ev is not None:
            te = ev.get("t", t); kind = ev.get("kind", "")
            up = kind in ("job_start", "pause_end")
            post = train if up else idle
            pre = idle if up else train
            mid = 0.5*(pre+post)
            dte = te - t
            if dte >= 0.0:
                arrive = abs(mid-self.g)/self.rate + 2.0
                if dte <= arrive:
                    target = mid; event_mode = True
            elif dte > -90.0:
                target = post; event_mode = True

        if not event_mode:
            bias = 0.0
            if cap_kwh > 0:
                bias += (obs["cap_soc_kwh"]/cap_kwh-0.5)*800000.0
            if bat_kwh > 0:
                bias += (obs["battery_soc_kwh"]/bat_kwh-0.5)*1500000.0
            target -= bias
            stepv = (target-self.g)*dt/15.0
            mx = self.rate*dt
            if stepv > mx: stepv = mx
            elif stepv < -mx: stepv = -mx
            self.g += stepv
        else:
            d = target-self.g
            mx = self.rate*dt
            if d > mx: d = mx
            elif d < -mx: d = -mx
            self.g += d

        e = fac - self.g
        # battery low-pass component, tau 4 s
        ab = dt/(4.0+dt)
        self.b_lp += (e-self.b_lp)*ab

        cap_frac = obs["cap_soc_kwh"]/cap_kwh if cap_kwh > 0 else 0.5
        bat_frac = obs["battery_soc_kwh"]/bat_kwh if bat_kwh > 0 else 0.5

        # desired cap: high-pass remainder + SoC correction (battery absorbs correction)
        cap_des = (e - self.b_lp) + (cap_frac-0.5)*4000000.0
        cap = cap_des
        if cap > cap_kw: cap = cap_kw
        elif cap < -cap_kw: cap = -cap_kw
        if cap > 0:
            mxp = obs["cap_soc_kwh"]*3600000.0/dt*0.98
            if cap > mxp: cap = mxp
        elif cap < 0:
            mxp = (cap_kwh-obs["cap_soc_kwh"])*3600000.0/dt*0.98
            if -cap > mxp: cap = -mxp

        bat = e - cap
        if bat > bat_kw: bat = bat_kw
        elif bat < -bat_kw: bat = -bat_kw
        if bat > 0:
            mxp = obs["battery_soc_kwh"]*3600000.0/dt*0.98
            if bat > mxp: bat = mxp
        elif bat < 0:
            mxp = (bat_kwh-obs["battery_soc_kwh"])*3600000.0/dt*0.98
            if -bat > mxp: bat = -mxp

        # cap takes whatever battery could not
        cap = e - bat
        if cap > cap_kw: cap = cap_kw
        elif cap < -cap_kw: cap = -cap_kw
        if cap > 0:
            mxp = obs["cap_soc_kwh"]*3600000.0/dt*0.98
            if cap > mxp: cap = mxp
        elif cap < 0:
            mxp = (cap_kwh-obs["cap_soc_kwh"])*3600000.0/dt*0.98
            if -cap > mxp: cap = -mxp

        rem = e - bat - cap
        burner = 0.0
        if rem < 0.0:
            burner = -rem
            head = obs["gpu_max_w"]-obs["gpu_w"]
            if burner > head: burner = head
            if burner < 0.0: burner = 0.0
        return {"burner_w": float(burner), "battery_w": float(bat), "cap_w": float(cap)}
