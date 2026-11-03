import math

DESIGN = {"battery_kwh": 1000.0, "battery_kw": 2000.0, "cap_kwh": 30.0, "cap_kw": 4000.0}

class Controller:
    def __init__(self):
        self.init = False
        self.high = None
        self.low = None
        self.events = {}  # (t,kind) latched forever
        self.ref = None
        self.ref_vel = 0.0

    def _smooth(self, u):
        if u <= 0.0:
            return 0.0
        if u >= 1.0:
            return 1.0
        return u*u*(3.0-2.0*u)

    def _get(self, e, *names):
        for n in names:
            try:
                v = e.get(n)
            except Exception:
                try:
                    v = getattr(e, n)
                except Exception:
                    v = None
            if v is not None:
                return v
        return None

    def step(self, obs):
        t = float(obs.get("t", 0.0))
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 1.0:
            dt = 0.02
        fac = float(obs["facility_w"])
        gpu = float(obs.get("gpu_w", fac))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        design = obs.get("design") or DESIGN
        try:
            b_cap = float(design.get("battery_kwh", DESIGN["battery_kwh"]))
            b_kw = float(design.get("battery_kw", DESIGN["battery_kw"]))*1000.0
            c_cap = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
            c_kw = float(design.get("cap_kw", DESIGN["cap_kw"]))*1000.0
        except Exception:
            b_cap, b_kw, c_cap, c_kw = 1000.0, 2000000.0, 30.0, 4000000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_cap))
        c_soc = float(obs.get("cap_soc_kwh", 0.5*c_cap))
        # If SoC appears to be a fraction (<=1.5 while capacity large), convert
        if b_cap > 10.0 and b_soc <= 1.5:
            b_soc = b_soc*b_cap
        if c_cap > 10.0 and c_soc <= 1.5:
            c_soc = c_soc*c_cap

        if not self.init:
            self.high = 0.808*nameplate
            self.low = 0.310*nameplate
            self.ref = fac
            self.ref_vel = 0.0
            self.init = True

        # latch events
        evs = obs.get("events") or []
        for e in evs:
            te = self._get(e, "t", "time", "t_s", "event_t")
            kind = self._get(e, "kind", "type", "name")
            if te is None or kind is None:
                continue
            try:
                te = float(te)
            except Exception:
                continue
            self.events[(round(te, 3), str(kind))] = te
        parsed = sorted([(te, kind) for (te, kind) in [(v, k) for (tt, k), v in self.events.items()]])
        # parsed entries are (t, kind)
        parsed = sorted([(v, k) for (tt, k), v in self.events.items()])

        PRE = 85.0
        POST = 85.0
        DUR = PRE + POST

        # regime from last latched past event
        last_kind = None
        for te, kind in parsed:
            if te <= t:
                last_kind = kind
            else:
                break
        if last_kind in ("job_start", "pause_end"):
            regime_high = True
        elif last_kind in ("job_end", "pause_start"):
            regime_high = False
        else:
            regime_high = None

        near_event = False
        for te, kind in parsed:
            if abs(t-te) < 100.0:
                near_event = True
                break

        if not near_event:
            alpha = 1.0 - math.exp(-dt/25.0)
            # infer regime from fac only for level learning
            rh = regime_high
            if rh is None:
                rh = fac > 0.5*(self.high+self.low)
            if rh:
                if fac > 0.6*nameplate:
                    self.high += alpha*(fac-self.high)
            else:
                if fac < 0.55*nameplate:
                    self.low += alpha*(fac-self.low)
            if self.high < self.low + 0.2*nameplate:
                self.high = self.low + 0.2*nameplate

        # scheduled target if any latched event in window
        sched = None
        best = None
        best_dist = 1e18
        for te, kind in parsed:
            if te-PRE <= t <= te+POST:
                d = abs(t-te)
                if d < best_dist:
                    best_dist = d
                    best = (te, kind)
        if best is not None:
            te, kind = best
            if kind in ("job_start", "pause_end"):
                before, after = self.low, self.high
            elif kind in ("job_end", "pause_start"):
                before, after = self.high, self.low
            else:
                before = after = None
            if before is not None:
                u = (t-(te-PRE))/DUR
                sched = before + (after-before)*self._smooth(u)

        if sched is not None:
            target = sched
            self.ref = sched
            self.ref_vel = 0.0
        else:
            # fallback: 2nd-order critically damped slow tracking of fac
            # desired long-term level: after-level of last event if known
            if regime_high is True:
                desired = self.high
            elif regime_high is False:
                desired = self.low
            else:
                desired = fac
            wn = 0.035
            acc = wn*wn*(desired-self.ref) - 2.0*wn*self.ref_vel
            self.ref_vel += acc*dt
            # slope clamp 0.45% nameplate/s
            vmax = 0.0045*nameplate
            if self.ref_vel > vmax:
                self.ref_vel = vmax
            elif self.ref_vel < -vmax:
                self.ref_vel = -vmax
            self.ref += self.ref_vel*dt
            target = self.ref
            # slow SoC recentering only in fallback (steady) mode
            if b_cap > 0:
                err_kwh = 0.5*b_cap - b_soc
                corr = err_kwh*1000.0*3600.0/1800.0
                if corr > 40000.0:
                    corr = 40000.0
                elif corr < -40000.0:
                    corr = -40000.0
                target += corr

        D = fac - target  # >0 discharge, <0 charge/burn

        # Battery FIRST (direct), cap takes overflow, burner takes negative overflow
        def clamp_store(cmd, kw_w, soc, capkwh):
            if kw_w <= 0.0 or capkwh <= 0.0:
                return 0.0
            if cmd > kw_w:
                cmd = kw_w
            elif cmd < -kw_w:
                cmd = -kw_w
            if cmd > 0.0 and soc <= 0.01*capkwh:
                cmd = 0.0
            if cmd < 0.0 and soc >= 0.99*capkwh:
                cmd = 0.0
            return cmd

        batt = clamp_store(D, b_kw, b_soc, b_cap)
        rem = D - batt
        cap = clamp_store(rem, c_kw, c_soc, c_cap)
        rem = D - batt - cap
        burner = 0.0
        if rem < -1.0:
            burner = -rem
            head = gpu_max - gpu
            if head < 0.0:
                head = 0.0
            if burner > head:
                burner = head
        if burner < 0.0:
            burner = 0.0
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
