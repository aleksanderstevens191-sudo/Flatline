import math

DESIGN = {"battery_kwh": 600.0, "battery_kw": 1200.0, "cap_kwh": 70.0, "cap_kw": 8000.0}

class Controller:
    def __init__(self):
        self.init = False
        self.f1 = 0.0
        self.f2 = 0.0
        self.f3 = 0.0
        self.g = 0.0
        self.bf = 0.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0 or dt > 1.0:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        f = float(obs.get("facility_w", 0.0))
        gpu_w = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        design = obs.get("design") or DESIGN
        b_kw = float(design.get("battery_kw", 1200.0)) * 1000.0
        c_kw = float(design.get("cap_kw", 8000.0)) * 1000.0
        b_kwh = float(design.get("battery_kwh", 600.0))
        c_kwh = float(design.get("cap_kwh", 70.0))
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        if not self.init:
            self.f1 = f; self.f2 = f; self.f3 = f; self.g = f; self.bf = 0.0; self.init = True

        # Three cascaded low-pass stages, tau=20s each: far stronger
        # attenuation at 0.05-0.3Hz than two stages, with less DC lag.
        tau = 20.0
        a = 1.0 - math.exp(-dt / tau)
        self.f1 += a * (f - self.f1)
        self.f2 += a * (self.f1 - self.f2)
        self.f3 += a * (self.f2 - self.f3)
        desired = self.f3

        # Event handling (nearest announced event)
        ramp_rate = 40000.0
        events = obs.get("events") or []
        best = None; best_dte = None
        for ev in events:
            try:
                te = float(ev.get("t", 0.0))
            except Exception:
                continue
            dte = te - t
            if -150.0 <= dte <= 95.0:
                if best is None or abs(dte) < abs(best_dte):
                    best = ev; best_dte = dte
        if best is not None:
            kind = best.get("kind", "")
            if kind in ("job_start", "pause_end"):
                desired = 0.90 * nameplate
                if best_dte > 0:
                    ramp_rate = 100000.0
            elif kind in ("job_end", "pause_start"):
                if best_dte > 0.0:
                    desired = self.f3
                else:
                    desired = 0.29 * nameplate

        # Slow battery SoC restoration via grid bias
        if b_kwh > 0:
            bias = (0.5 - b_soc / b_kwh) * 600000.0
            if bias > 250000.0: bias = 250000.0
            elif bias < -250000.0: bias = -250000.0
            desired += bias

        dg = desired - self.g
        md = ramp_rate * dt
        if dg > md: dg = md
        elif dg < -md: dg = -md
        self.g += dg
        g = self.g

        S = f - g

        # Split: battery = low-passed S (tau 8s), cap takes fast remainder
        ab = 1.0 - math.exp(-dt / 8.0)
        self.bf += ab * (S - self.bf)
        b = self.bf

        # Cap SoC centring, grid-neutral via battery (stronger, empties cap
        # faster after sustained charges so band windows near events stay clean)
        if c_kwh > 0:
            tr = (c_soc / c_kwh - 0.5) * 5000000.0
            if tr > 1800000.0: tr = 1800000.0
            elif tr < -1800000.0: tr = -1800000.0
            b -= tr

        if b > b_kw: b = b_kw
        elif b < -b_kw: b = -b_kw
        if b_kwh > 0:
            if b > 0 and b_soc < 0.05 * b_kwh: b *= max(0.0, b_soc/(0.05*b_kwh))
            if b < 0 and b_soc > 0.95 * b_kwh: b *= max(0.0, (b_kwh-b_soc)/(0.05*b_kwh))
        c = S - b
        if c > c_kw: c = c_kw
        elif c < -c_kw: c = -c_kw
        if c_kwh > 0:
            if c > 0 and c_soc < 0.04 * c_kwh: c *= max(0.0, c_soc/(0.04*c_kwh))
            if c < 0 and c_soc > 0.96 * c_kwh: c *= max(0.0, (c_kwh-c_soc)/(0.04*c_kwh))

        resid = S - b - c
        burner = 0.0
        if resid < 0.0:
            burner = -resid
            head = gpu_max - gpu_w
            if burner > head: burner = head
            if burner < 0.0: burner = 0.0
        elif resid > 0.0:
            extra = b_kw - b
            if extra > 0:
                add = resid if resid < extra else extra
                b += add
        return {"burner_w": float(burner), "battery_w": float(b), "cap_w": float(c)}
