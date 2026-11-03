import math

DESIGN = {"battery_kwh": 1000.0, "battery_kw": 2000.0, "cap_kwh": 30.0, "cap_kw": 2500.0}

class Controller:
    def __init__(self):
        self.init = False
        self.high = None
        self.low = None
        self.d_low = 0.0
        self.prev_t = None

    def _smooth(self, u):
        if u <= 0.0:
            return 0.0
        if u >= 1.0:
            return 1.0
        return u*u*(3.0-2.0*u)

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
        b_cap = float(design.get("battery_kwh", DESIGN["battery_kwh"]))
        b_kw = float(design.get("battery_kw", DESIGN["battery_kw"]))
        c_cap = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
        c_kw = float(design.get("cap_kw", DESIGN["cap_kw"]))
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_cap))
        c_soc = float(obs.get("cap_soc_kwh", 0.5*c_cap))

        if not self.init:
            self.high = 0.808*nameplate
            self.low = 0.310*nameplate
            self.d_low = 0.0
            self.init = True

        events = obs.get("events") or []
        # parse events
        parsed = []
        for e in events:
            try:
                parsed.append((float(e.get("t", 0.0)), str(e.get("kind", ""))))
            except Exception:
                pass
        parsed.sort()

        PRE = 78.0
        POST = 78.0
        DUR = PRE + POST

        # regime from last past event, else inferred
        regime_high = None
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
            regime_high = fac > 0.5*(self.high+self.low)

        # update level estimates when far from any event
        near_event = False
        for te, kind in parsed:
            if abs(t-te) < 95.0:
                near_event = True
                break
        if not near_event:
            alpha = 1.0 - math.exp(-dt/25.0)
            if regime_high:
                # only update if fac is plausibly near high (avoid transients)
                if fac > 0.6*nameplate:
                    self.high += alpha*(fac-self.high)
            else:
                if fac < 0.55*nameplate:
                    self.low += alpha*(fac-self.low)
            # keep sane ordering
            if self.high < self.low + 0.2*nameplate:
                self.high = self.low + 0.2*nameplate

        # target from active transition, else regime level
        target = self.high if regime_high else self.low
        active = False
        # choose active event with smallest distance to t within window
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
            if kind == "job_start" or kind == "pause_end":
                before, after = self.low, self.high
            elif kind == "job_end" or kind == "pause_start":
                before, after = self.high, self.low
            else:
                before = after = target
            u = (t-(te-PRE))/DUR
            target = before + (after-before)*self._smooth(u)
            active = True

        # slow SoC recentering when not in a transition: raise/lower target a little
        corr = 0.0
        if not active:
            # total equivalent error, dominated by battery (main energy store)
            err_w = 0.0
            if b_cap > 0:
                err_w += (0.5*b_cap - b_soc)  # kWh, positive means need charge
            if c_cap > 0:
                err_w += (0.5*c_cap - c_soc)
            # charge power to correct over ~20 min, capped small vs band/ramp
            corr = err_w*1000.0*3600.0/1200.0  # W
            if corr > 60000.0:
                corr = 60000.0
            elif corr < -60000.0:
                corr = -60000.0
        target += corr

        D = fac - target  # >0 need discharge, <0 need charge/burn

        # frequency split: battery takes low-pass, cap takes remainder
        tau = 6.0
        a = 1.0 - math.exp(-dt/tau)
        self.d_low += a*(D - self.d_low)
        batt_cmd = self.d_low
        cap_cmd = D - self.d_low

        # helpers to clamp by power and SoC
        def clamp_store(cmd, kw, soc, capkwh):
            if kw <= 0 or capkwh <= 0:
                return 0.0
            if cmd > kw:
                cmd = kw
            elif cmd < -kw:
                cmd = -kw
            # SoC gates with small margins; allow tiny discharge/charge near limits
            if cmd > 0 and soc <= 0.002*capkwh:
                cmd = 0.0
            if cmd < 0 and soc >= 0.998*capkwh:
                cmd = 0.0
            return cmd

        cap_cmd = clamp_store(cap_cmd, c_kw, c_soc, c_cap)
        # remainder to battery
        rem = D - cap_cmd
        batt_cmd = clamp_store(rem, b_kw, b_soc, b_cap)
        rem = D - cap_cmd - batt_cmd
        # remainder back to cap if it has headroom
        if abs(rem) > 1.0:
            extra_cap = clamp_store(cap_cmd + rem, c_kw, c_soc, c_cap)
            rem = D - extra_cap - batt_cmd
            cap_cmd = extra_cap
        burner = 0.0
        if rem < -1.0:
            # need extra load: burn GPU filler
            burner = -rem
            head = gpu_max - gpu
            if head < 0.0:
                head = 0.0
            if burner > head:
                burner = head
            rem = rem + burner  # rem negative leftover means grid below target unavoidably
        # if rem>0: cannot reduce grid further (no negative burner); storage saturated

        if burner < 0.0:
            burner = 0.0
        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
