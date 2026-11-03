import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 70, "cap_kw": 9500}

class Controller:
    def __init__(self):
        self.G = None
        self.Gv = 0.0
        self.wn = 0.075
        self.lead = 18.0
        self.cap_kwh = 70.0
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
        try:
            events = obs.get("events") or []
        except Exception:
            events = []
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

        acc = self.wn * self.wn * (u - self.G) - 2.0 * self.wn * self.Gv
        self.Gv += acc * dt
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

        soc = float(obs.get("cap_soc_kwh", 0.5 * self.cap_kwh))
        err = soc - 0.5 * self.cap_kwh
        bias = -8000.0 * err
        if bias > 150000.0:
            bias = 150000.0
        elif bias < -150000.0:
            bias = -150000.0
        g_eff = self.G + bias

        C = g_eff - fac
        burner = 0.0
        cap = 0.0
        if C >= 0.0:
            charge = C
            if charge > self.cap_kw_w:
                charge = self.cap_kw_w
            if soc > 0.97 * self.cap_kwh and charge > 0.0:
                burner = charge
                charge = 0.0
            cap = -charge
            excess = C - charge
            if excess > burner:
                burner = excess
        else:
            dis = -C
            if dis > self.cap_kw_w:
                dis = self.cap_kw_w
            cap = dis

        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
