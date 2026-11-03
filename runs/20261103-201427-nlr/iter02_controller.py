import math

DESIGN = {"battery_kwh": 300.0, "battery_kw": 600.0, "cap_kwh": 35.0, "cap_kw": 5000.0}

class Controller:
    def __init__(self):
        self.init = False
        self.f1 = 0.0
        self.f2 = 0.0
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
        b_kw = float(design.get("battery_kw", 600.0)) * 1000.0
        c_kw = float(design.get("cap_kw", 5000.0)) * 1000.0
        b_kwh = float(design.get("battery_kwh", 300.0))
        c_kwh = float(design.get("cap_kwh", 35.0))
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        if not self.init:
            self.f1 = f; self.f2 = f; self.g = f; self.bf = 0.0; self.init = True

        # Two-stage low-pass of facility (strong attenuation above 0.05 Hz)
        tau = 22.0
        a = 1.0 - math.exp(-dt / tau)
        self.f1 += a * (f - self.f1)
        self.f2 += a * (self.f1 - self.f2)
        desired = self.f2

        # Event handling: up-steps fully pre-ramped (burner/storage raise grid
        # before the jump, then drop at the jump); down-steps not pre-ramped,
        # grid ramps down only after the drop, filled by burner/storage.
        ramp_rate = 95000.0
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
            elif kind in ("job_end", "pause_start"):
                if best_dte > 0.0:
                    desired = self.f2  # hold at pre-event level
                else:
                    desired = 0.29 * nameplate

        # Slow battery SoC restoration via grid bias (far below 0.05 Hz)
        if b_kwh > 0:
            bias = (0.5 - b_soc / b_kwh) * 600000.0
            if bias > 250000.0: bias = 250000.0
            elif bias < -250000.0: bias = -250000.0
            desired += bias

        # Slew-limit grid target
        dg = desired - self.g
        md = ramp_rate * dt
        if dg > md: dg = md
        elif dg < -md: dg = -md
        self.g += dg
        g = self.g

        S = f - g  # storage discharge (+) needed

        # Split: battery = low-passed S, cap = remainder
        ab = 1.0 - math.exp(-dt / 6.0)
        self.bf += ab * (S - self.bf)
        b = self.bf
        c = S - b

        # Cap SoC centring: transfer power between cap and battery (grid-neutral).
        # Cap too full -> cap discharges more, battery less.
        if c_kwh > 0:
            tr = (c_soc / c_kwh - 0.5) * 3000000.0
            if tr > 1200000.0: tr = 1200000.0
            elif tr < -1200000.0: tr = -1200000.0
            c += tr; b -= tr

        # Clamp battery, push overflow to cap
        if b > b_kw: b = b_kw
        elif b < -b_kw: b = -b_kw
        if b_kwh > 0:
            if b > 0 and b_soc < 0.05 * b_kwh: b *= max(0.0, b_soc/(0.05*b_kwh))
            if b < 0 and b_soc > 0.95 * b_kwh: b *= max(0.0, (b_kwh-b_soc)/(0.05*b_kwh))
        c = S - b  # recompute so total is exact before cap clamp
        if c > c_kw: c = c_kw
        elif c < -c_kw: c = -c_kw
        if c_kwh > 0:
            if c > 0 and c_soc < 0.04 * c_kwh: c *= max(0.0, c_soc/(0.04*c_kwh))
            if c < 0 and c_soc > 0.96 * c_kwh: c *= max(0.0, (c_kwh-c_soc)/(0.04*c_kwh))

        resid = S - b - c
        burner = 0.0
        if resid < 0.0:
            # Storage cannot absorb enough: burner raises grid to target
            burner = -resid
            head = gpu_max - gpu_w
            if burner > head: burner = head
            if burner < 0.0: burner = 0.0
        elif resid > 0.0:
            # Discharge shortfall: try to re-add via cap SoC transfer already done;
            # leave grid slightly high rather than burn (burner cannot lower grid)
            pass
        return {"burner_w": float(burner), "battery_w": float(b), "cap_w": float(c)}
