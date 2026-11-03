import math

DESIGN = {"battery_kwh": 1200, "battery_kw": 2400, "cap_kwh": 120, "cap_kw": 9500}

class Controller:
    def __init__(self):
        self.G = None
        self.Gv = 0.0
        self.bat_lp = 0.0
        self.wn = 0.06
        self.lead = 18.0
        self.bat_kwh = 1200.0
        self.bat_kw_w = 2400000.0
        self.cap_kwh = 120.0
        self.cap_kw_w = 9500000.0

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

        u = fac
        events = obs.get("events") or []
        best_dt = None
        best_kind = None
        for ev in events:
            try:
                te = float(ev.get("t", 1e18)); kind = ev.get("kind", "")
            except Exception:
                continue
            dte = te - t
            if -2.0 <= dte <= self.lead and (best_dt is None or dte < best_dt):
                best_dt = dte; best_kind = kind
        if best_kind in ("job_start", "pause_end"):
            pred = 0.8076 * nameplate
            if pred > u: u = pred
        elif best_kind in ("job_end", "pause_start"):
            pred = 0.3115 * nameplate
            if pred < u: u = pred

        acc = self.wn*self.wn*(u - self.G) - 2.0*self.wn*self.Gv
        self.Gv += acc * dt
        vmax = 200000.0
        if self.Gv > vmax: self.Gv = vmax
        elif self.Gv < -vmax: self.Gv = -vmax
        self.G += self.Gv * dt
        if self.G < 0.0: self.G = 0.0
        elif self.G > nameplate: self.G = nameplate

        soc_c = float(obs.get("cap_soc_kwh", 0.5*self.cap_kwh))
        soc_b = float(obs.get("battery_soc_kwh", 0.5*self.bat_kwh))
        err_c = soc_c - 0.5*self.cap_kwh
        err_b = soc_b - 0.5*self.bat_kwh
        bias = -6000.0*err_c - 200.0*err_b
        if bias > 350000.0: bias = 350000.0
        elif bias < -350000.0: bias = -350000.0
        g_eff = self.G + bias

        # D > 0: storage must discharge by D. D < 0: storage must charge.
        D = fac - g_eff
        # Battery takes slow component, cap the fast remainder.
        alpha = dt / (15.0 + dt)
        self.bat_lp += (D - self.bat_lp) * alpha
        bat = self.bat_lp
        # If cap is low, shift discharge burden to battery; if cap high, shift charge to battery less.
        if err_c < -0.25*self.cap_kwh and D > bat:
            bat = D if D < self.bat_kw_w else self.bat_kw_w
        if bat > self.bat_kw_w: bat = self.bat_kw_w
        elif bat < -self.bat_kw_w: bat = -self.bat_kw_w
        # Near-empty/full battery protection
        if soc_b < 0.05*self.bat_kwh and bat > 0.0: bat = 0.0
        if soc_b > 0.95*self.bat_kwh and bat < 0.0: bat = 0.0

        cap = D - bat
        if cap > self.cap_kw_w: cap = self.cap_kw_w
        elif cap < -self.cap_kw_w: cap = -self.cap_kw_w
        if soc_c < 0.03*self.cap_kwh and cap > 0.0: cap = 0.0
        if soc_c > 0.97*self.cap_kwh and cap < 0.0: cap = 0.0

        rem = D - bat - cap  # >0 unmet discharge (cannot fix); <0 unmet charge -> burner
        burner = -rem if rem < 0.0 else 0.0
        return {"burner_w": float(burner), "battery_w": float(bat), "cap_w": float(cap)}
