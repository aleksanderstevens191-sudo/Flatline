import math

DESIGN = {"battery_kwh": 1800.0, "battery_kw": 3600.0, "cap_kwh": 5.0, "cap_kw": 1000.0}

class Controller:
    def __init__(self):
        self.init = False
        self.high = None
        self.low = None
        self.events = {}
        self.ref = 0.0
        self.ref_vel = 0.0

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
            b_cap, b_kw, c_cap, c_kw = 1800.0, 3600000.0, 5.0, 1000000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_cap))
        c_soc = float(obs.get("cap_soc_kwh", 0.5*c_cap))
        if b_cap > 10.0 and b_soc <= 1.5:
            b_soc = b_soc*b_cap
        if c_cap > 1.5 and c_soc <= 1.5 and c_cap > 0:
            # cap_soc could legitimately be <=1.5 kWh; only convert if it looks like a fraction and soc never exceeds 1 in kWh terms is ambiguous.
            # Use fraction conversion only when design cap is large.
            if c_cap > 50.0:
                c_soc = c_soc*c_cap

        if not self.init:
            self.high = 0.808*nameplate
            self.low = 0.310*nameplate
            self.ref = fac
            self.ref_vel = 0.0
            self.init = True

        for e in (obs.get("events") or []):
            te = self._get(e, "t", "time", "t_s", "event_t")
            kind = self._get(e, "kind", "type", "name")
            if te is None or kind is None:
                continue
            try:
                te = float(te)
            except Exception:
                continue
            self.events[(round(te, 3), str(kind))] = te
        parsed = sorted([(v, k) for (tt, k), v in self.events.items()])

        # Level learning when far from events
        near_event = False
        for te, kind in parsed:
            if abs(t-te) < 100.0:
                near_event = True
                break
        if not near_event:
            last_kind = None
            for te, kind in parsed:
                if te <= t:
                    last_kind = kind
                else:
                    break
            if last_kind in ("job_start", "pause_end"):
                rh = True
            elif last_kind in ("job_end", "pause_start"):
                rh = False
            else:
                rh = fac > 0.5*(self.high+self.low)
            alpha = 1.0 - math.exp(-dt/25.0)
            if rh:
                if fac > 0.6*nameplate:
                    self.high += alpha*(fac-self.high)
            else:
                if fac < 0.55*nameplate:
                    self.low += alpha*(fac-self.low)
            if self.high < self.low + 0.2*nameplate:
                self.high = self.low + 0.2*nameplate

        # Desired piecewise-constant level; switches 60 s before each event.
        LEAD = 60.0
        desired = None
        # after-level of latest event whose switch time has passed
        latest = None
        for te, kind in parsed:
            if te - LEAD <= t:
                latest = kind
            else:
                break
        if latest in ("job_start", "pause_end"):
            desired = self.high
        elif latest in ("job_end", "pause_start"):
            desired = self.low
        else:
            # before first switched event: its before-level; else current fac side
            nxt = None
            for te, kind in parsed:
                if te - LEAD > t:
                    nxt = kind
                    break
            if nxt in ("job_start", "pause_end"):
                desired = self.low
            elif nxt in ("job_end", "pause_start"):
                desired = self.high
            elif latest is not None:
                desired = self.ref
            else:
                desired = self.high if fac > 0.5*(self.high+self.low) else self.low

        # Slow SoC recentering of battery, only when no transition is imminent/active
        imminent = False
        for te, kind in parsed:
            if -30.0 <= (te - t) <= 130.0 or -130.0 <= (te - t) <= 30.0:
                imminent = True
                break
        corr = 0.0
        if not imminent and b_cap > 0:
            err_kwh = 0.5*b_cap - b_soc
            corr = err_kwh*1000.0*3600.0/1800.0
            if corr > 40000.0:
                corr = 40000.0
            elif corr < -40000.0:
                corr = -40000.0
        desired_eff = desired + corr

        # Critically damped slow reference, velocity clamped. Continuous always.
        wn = 0.025
        acc = wn*wn*(desired_eff-self.ref) - 2.0*wn*self.ref_vel
        self.ref_vel += acc*dt
        vmax = 0.0040*nameplate
        if self.ref_vel > vmax:
            self.ref_vel = vmax
        elif self.ref_vel < -vmax:
            self.ref_vel = -vmax
        self.ref += self.ref_vel*dt
        target = self.ref

        D = fac - target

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
