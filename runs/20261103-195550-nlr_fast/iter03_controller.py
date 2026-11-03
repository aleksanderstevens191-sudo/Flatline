import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 90.0, "cap_kw": 11000.0}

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
        cap_kwh = float(d.get("cap_kwh", 90.0))
        cap_kw = float(d.get("cap_kw", 11000.0))
        soc = float(obs.get("cap_soc_kwh", 0.5 * cap_kwh))
        soc_frac = soc / cap_kwh if cap_kwh > 1e-9 else 0.5
        t = float(obs.get("t", 0.0))

        if self.G is None:
            self.G = F
            self.lp = F

        alpha = 1.0 - math.exp(-dt / 7.0)
        self.lp += (F - self.lp) * alpha

        # strong slow SoC centring
        bias = -(soc_frac - 0.5) * 3.0e6
        if bias > 1.5e6:
            bias = 1.5e6
        elif bias < -1.5e6:
            bias = -1.5e6
        desired = self.lp + bias

        R = 0.017 * nameplate

        # parse events: nearest past and nearest future
        prev_kind = None
        prev_dt = -1e30
        next_kind = None
        next_te = 1e30
        events = obs.get("events") or []
        for ev in events:
            try:
                te = float(ev.get("t", 0.0))
                kind = ev.get("kind", "")
            except Exception:
                continue
            if te <= t and te > prev_dt:
                prev_dt = te
                prev_kind = kind
            if te > t and te < next_te:
                next_te = te
                next_kind = kind
        dt_next = next_te - t

        mid = 0.57 * nameplate          # pause hold level (~7.85 MW)
        hi = 0.81 * nameplate           # training level
        lo_end = 3.6e6

        in_pause = (prev_kind == "pause_start" and next_kind == "pause_end")

        if in_pause:
            # Hold grid mid-way: charge cap (burner if full) during the
            # pause so it is full to discharge on resume; never go low.
            desired = mid
            if soc_frac < 0.7:
                desired = mid + 5.0e5
        elif next_kind == "pause_start":
            # only ramp part-way down, centred on the drop
            need = abs(mid - self.G) / R if R > 0 else 0.0
            if dt_next <= 0.55 * need + 0.5:
                desired = mid
        elif next_kind == "pause_end" and F < 0.45 * nameplate:
            desired = mid
        elif next_kind in ("job_start",):
            need = abs(hi - self.G) / R if R > 0 else 0.0
            if dt_next <= 0.55 * need + 0.5:
                desired = hi
            elif prev_kind in ("job_end", "pause_start"):
                desired = hi
        elif next_kind == "job_end":
            need = abs(lo_end - self.G) / R if R > 0 else 0.0
            if dt_next <= 0.55 * need + 0.5:
                desired = lo_end
        elif next_kind == "pause_end":
            # resuming: go to training level (ramp centred via rate limit)
            desired = hi
        elif prev_kind == "job_end":
            desired = lo_end
        elif prev_kind == "pause_end":
            desired = hi

        # emergency recharge if nearly empty (slow ramp up of target)
        if soc_frac < 0.10:
            alt = F + 1.2e6
            if alt > desired:
                desired = alt

        dG = desired - self.G
        max_d = R * dt
        if dG > max_d:
            dG = max_d
        elif dG < -max_d:
            dG = -max_d
        self.G += dG

        N = self.G - F  # burner - cap_w = N
        burner = 0.0
        if N > 0.0 and soc_frac > 0.82:
            fb = (soc_frac - 0.82) / 0.18
            if fb > 1.0:
                fb = 1.0
            burner = N * fb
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
