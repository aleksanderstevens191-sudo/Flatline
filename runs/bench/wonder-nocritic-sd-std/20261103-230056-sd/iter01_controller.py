import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 70, "cap_kw": 9500}

class Controller:
    def __init__(self):
        self.G = None
        self.Gv = 0.0
        self.wn = 0.075
        self.lead = 18.0
        self.cap_kwh = 70.0
        self.cap_kw = 9500.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13.763e6))

        if self.G is None:
            self.G = fac
            self.Gv = 0.0

        # Preview: if an announced event is within lead time, feed the
        # tracker the predicted post-event facility level instead of the
        # current one. This centres the smooth transition on the step:
        # grid pre-ramps (charging the cap) and post-ramps (discharging),
        # halving peak storage power and energy versus a reactive filter.
        u = fac
        try:
            events = obs.get("events") or []
        except Exception:
            events = []
        # events are few; find the soonest future event
        best_dt = None
        best_kind = None
        for ev in events:
            try:
                te = float(ev.get("t", 1e18))
                kind = ev.get("kind", "")
            except Exception:
                continue
            dte = te - t
            if dte >= -2.0 and dte <= self.lead:
                if best_dt is None or dte < best_dt:
                    best_dt = dte
                    best_kind = kind
        if best_kind is not None:
            if best_kind in ("job_start", "pause_end"):
                pred = 0.8076 * nameplate
                if pred > u:
                    u = pred
            elif best_kind in ("job_end", "pause_start"):
                pred = 0.3115 * nameplate
                if pred < u:
                    u = pred

        # Critically damped 2nd-order tracker for grid target.
        # Max slope for a step D is D*wn/e (~188 kW/s for 6.8 MW),
        # safely under the 275 kW/s ramp limit; corner frequencies are
        # far below the 0.1 Hz band edge.
        acc = self.wn * self.wn * (u - self.G) - 2.0 * self.wn * self.Gv
        self.Gv += acc * dt
        # hard velocity safety clamp
        vmax = 240000.0
        if self.Gv > vmax:
            self.Gv = vmax
        elif self.Gv < -vmax:
            self.Gv = -vmax
        self.G += self.Gv * dt
        if self.G < 0.0:
            self.G = 0.0
        elif self.G > nameplate:
            self.G = nameplate

        # Slow SoC recentring: bias grid target a few tens of kW so the
        # cap drifts back to 50% SoC (bias slew is W/s-scale, invisible
        # to ramp/band checks).
        soc = float(obs.get("cap_soc_kwh", 0.5 * self.cap_kwh))
        err = soc - 0.5 * self.cap_kwh
        bias = -8000.0 * err
        if bias > 150000.0:
            bias = 150000.0
        elif bias < -150000.0:
            bias = -150000.0
        g_eff = self.G + bias

        # Net compensation needed: C = grid - facility = burner - storage
        C = g_eff - fac
        burner = 0.0
        cap = 0.0
        if C >= 0.0:
            # Need extra load: charge cap first; burner only as overflow
            # (e.g. cap full / power-limited on a downward step).
            charge = C
            if charge > self.cap_kw:
                charge = self.cap_kw
            # soft SoC headroom: if nearly full, spill to burner
            if soc > 0.97 * self.cap_kwh and charge > 0.0:
                burner = charge
                charge = 0.0
            cap = -charge
            excess = C - charge
            if excess > burner:
                burner = excess
        else:
            # Need supply: discharge cap.
            dis = -C
            if dis > self.cap_kw:
                dis = self.cap_kw
            cap = dis

        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
