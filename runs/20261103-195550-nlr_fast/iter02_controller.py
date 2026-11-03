import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 70.0, "cap_kw": 11000.0}

class Controller:
    def __init__(self):
        self.G = None
        self.lp = None

    def step(self, obs):
        dt = float(obs.get("dt", 0.02) or 0.02)
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        F = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        base = float(obs.get("base_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        d = obs.get("design") or {}
        cap_kwh = float(d.get("cap_kwh", 70.0))
        cap_kw = float(d.get("cap_kw", 11000.0))
        soc = float(obs.get("cap_soc_kwh", 0.5 * cap_kwh))
        soc_frac = soc / cap_kwh if cap_kwh > 1e-9 else 0.5
        t = float(obs.get("t", 0.0))

        if self.G is None:
            self.G = F
            self.lp = F

        alpha = 1.0 - math.exp(-dt / 7.0)
        self.lp += (F - self.lp) * alpha

        bias = -(soc_frac - 0.5) * 8.0e5
        desired = self.lp + bias

        R = 0.017 * nameplate  # W/s, under 0.02 limit
        # Centered event ramp: start moving only need_time/2 before the
        # event, so the SoC excursion on each side is ~delta*T/8.
        events = obs.get("events") or []
        for ev in events:
            try:
                te = float(ev.get("t", 1e30))
                kind = ev.get("kind", "")
            except Exception:
                continue
            dt_ev = te - t
            if dt_ev < -25.0:
                continue
            if kind in ("job_start", "pause_end"):
                tgt = 0.81 * nameplate
            elif kind == "job_end":
                tgt = 3.6e6
            elif kind == "pause_start":
                tgt = 4.0e6
            else:
                continue
            if dt_ev >= 0.0:
                need_time = abs(tgt - self.G) / R if R > 0 else 0.0
                if dt_ev <= 0.55 * need_time + 0.5:
                    desired = tgt
                    break
            else:
                desired = tgt
                break

        dG = desired - self.G
        max_d = R * dt
        if dG > max_d:
            dG = max_d
        elif dG < -max_d:
            dG = -max_d
        self.G += dG

        N = self.G - F  # burner - cap_w = N
        burner = 0.0
        if N > 0.0 and soc_frac > 0.85:
            frac_burn = (soc_frac - 0.85) / 0.15
            if frac_burn > 1.0:
                frac_burn = 1.0
            burner = N * frac_burn
        cap_w = burner - N
        pmax = cap_kw * 1000.0
        if cap_w > pmax:
            cap_w = pmax
        elif cap_w < -pmax:
            cap_w = -pmax
        head = float(obs.get("gpu_max_w", 0.0)) - float(obs.get("gpu_w", 0.0))
        if burner > head:
            burner = head
        if burner < 0.0:
            burner = 0.0
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_w)}
