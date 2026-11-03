import math

DESIGN = {"battery_kwh": 1000.0, "battery_kw": 2000.0, "cap_kwh": 25.0, "cap_kw": 6000.0}

class Controller:
    def __init__(self):
        self.events = {}
        self.ref = None
        self.d_lp = 0.0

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
        b_kw = float(design.get("battery_kw", DESIGN["battery_kw"]))*1000.0
        c_cap = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
        c_kw = float(design.get("cap_kw", DESIGN["cap_kw"]))*1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_cap))
        c_soc = float(obs.get("cap_soc_kwh", 0.5*c_cap))
        if b_cap > 10.0 and 0.0 <= b_soc <= 1.5:
            b_soc = b_soc*b_cap
        if c_cap > 50.0 and 0.0 <= c_soc <= 1.5:
            c_soc = c_soc*c_cap

        if self.ref is None:
            self.ref = fac
            self.d_lp = 0.0

        for e in (obs.get("events") or []):
            te = self._get(e, "t", "time", "t_s", "event_t")
            kind = self._get(e, "kind", "type", "name")
            if te is None or kind is None:
                continue
            try:
                te = float(te)
            except Exception:
                continue
            self.events[(round(te, 3), str(kind))] = (te, str(kind))
        parsed = sorted(self.events.values())

        HIGH = 11.116e6
        LOW = 4.285e6
        if abs(nameplate-13.763e6) > 1.0:
            HIGH = 0.8076*nameplate
            LOW = 0.3113*nameplate

        if parsed:
            first_kind = parsed[0][1]
            base = LOW if first_kind in ("job_start", "pause_end") else HIGH
            target = base
            T = 150.0
            span = HIGH-LOW
            for te, kind in parsed:
                if kind in ("job_start", "pause_end"):
                    delta = span
                elif kind in ("job_end", "pause_start"):
                    delta = -span
                else:
                    continue
                target += delta*self._smooth((t-(te-0.5*T))/T)
            self.ref = target
        else:
            a = 1.0-math.exp(-dt/40.0)
            self.ref += a*(fac-self.ref)
            target = self.ref

        if b_cap > 0:
            corr = (0.5*b_cap-b_soc)*1000.0*3600.0/2400.0
            if corr > 30000.0:
                corr = 30000.0
            elif corr < -30000.0:
                corr = -30000.0
            target += corr

        D = fac-target

        # low-pass share for battery
        a_lp = 1.0-math.exp(-dt/4.0)
        self.d_lp += a_lp*(D-self.d_lp)

        def clamp_store(cmd, kw_w, soc, capkwh):
            if kw_w <= 0.0 or capkwh <= 0.0:
                return 0.0
            if cmd > kw_w:
                cmd = kw_w
            elif cmd < -kw_w:
                cmd = -kw_w
            if cmd > 0.0 and soc <= 0.005*capkwh:
                cmd = 0.0
            if cmd < 0.0 and soc >= 0.995*capkwh:
                cmd = 0.0
            return cmd

        # cap SoC restoring offset (positive = needs charge => negative cap_w)
        cap_corr = 0.0
        if c_cap > 0:
            cap_corr = (0.5*c_cap-c_soc)*1000.0*3600.0/30.0
            if cap_corr > 500000.0:
                cap_corr = 500000.0
            elif cap_corr < -500000.0:
                cap_corr = -500000.0

        cap_des = (D-self.d_lp)-cap_corr
        batt_des = D-cap_des  # battery cancels cap_corr, carries low-pass share

        batt = clamp_store(batt_des, b_kw, b_soc, b_cap)
        cap = clamp_store(D-batt, c_kw, c_soc, c_cap)
        # if cap saturated (power/SoC), battery takes the residual instead
        batt = clamp_store(D-cap, b_kw, b_soc, b_cap)
        cap = clamp_store(D-batt, c_kw, c_soc, c_cap)

        rem = D-batt-cap
        burner = 0.0
        if rem < -1.0:
            burner = -rem
            head = gpu_max-gpu
            if head < 0.0:
                head = 0.0
            if burner > head:
                burner = head
        return {"burner_w": float(max(0.0, burner)), "battery_w": float(batt), "cap_w": float(cap)}
