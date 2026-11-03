import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 60, "cap_kw": 10000}

class Controller:
    def __init__(self):
        self.g = None
        self.fac0 = None
        self.ema_vslow = None
        self.ema_mid = None
        self.learned_high = None
        self.learned_low = None
        self.seen = set()
        self.evts = []  # dicts: kind,t,ta,level,up,revised

    def _timeline_level(self, t):
        cur = self.fac0
        for ev in self.evts:
            if ev["up"]:
                ws = ev["ta"]; we = ev["t"] + 20.0
            else:
                ws = ev["t"]; we = ev["t"] + 110.0
            if t < ws:
                return cur
            if t <= we:
                u = (t - ws) / max(1.0, we - ws)
                s = 0.5 - 0.5 * math.cos(math.pi * u)
                return cur + (ev["level"] - cur) * s
            cur = ev["level"]
        return cur

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"]); nameplate = float(obs["nameplate_w"])
        cap_kwh = float(obs["design"]["cap_kwh"]); cap_soc = float(obs["cap_soc_kwh"])
        cap_kw = float(obs["design"]["cap_kw"])

        if self.g is None:
            self.g = fac; self.fac0 = fac
            self.ema_vslow = fac; self.ema_mid = fac
            self.learned_high = 0.898 * nameplate
            self.learned_low = 0.317 * nameplate

        self.ema_vslow += (fac - self.ema_vslow) * (1.0 - math.exp(-dt / 75.0))
        self.ema_mid += (fac - self.ema_mid) * (1.0 - math.exp(-dt / 10.0))

        for ev in obs.get("events", []):
            key = (ev["kind"], float(ev["t"]))
            if key in self.seen: continue
            self.seen.add(key)
            kind = ev["kind"]; ev_t = float(ev["t"]); ta = float(ev.get("t_announce", t))
            up = kind in ("job_start", "pause_end")
            if up:
                if self.ema_vslow < 0.45 * nameplate:
                    self.learned_low = min(max(self.ema_vslow, 0.20 * nameplate), 0.40 * nameplate)
                lvl = self.learned_high
            else:
                if self.ema_vslow > 0.60 * nameplate:
                    self.learned_high = min(max(self.ema_vslow, 0.80 * nameplate), 0.95 * nameplate)
                lvl = self.learned_low
            self.evts.append({"kind": kind, "t": ev_t, "ta": ta, "level": lvl, "up": up, "revised": False})
            self.evts.sort(key=lambda e: e["t"])

        # revise each event's level once its true level is observable
        for ev in self.evts:
            if (not ev["revised"]) and t > ev["t"] + 9.0 and t < ev["t"] + 140.0:
                if abs(self.ema_mid - ev["level"]) > 250000.0:
                    ev["level"] = min(max(self.ema_mid, 0.15 * nameplate), 0.98 * nameplate)
                ev["revised"] = True

        if self.evts:
            L = self._timeline_level(t)
        else:
            L = self.ema_vslow
        if cap_kwh > 0:
            soc_frac = cap_soc / cap_kwh
        else:
            soc_frac = 0.5
        L += (0.5 - soc_frac) * 800000.0
        if L < 0.0: L = 0.0

        dg = (L - self.g) * (1.0 - math.exp(-dt / 35.0))
        max_dg = 100000.0 * dt
        if dg > max_dg: dg = max_dg
        if dg < -max_dg: dg = -max_dg
        self.g += dg
        if self.g < 0.0: self.g = 0.0

        need = fac - self.g
        cap_w = 0.0; burner = 0.0
        pmax = cap_kw * 1000.0
        if need >= 0.0:
            cap_w = need if need < pmax else pmax
            if cap_kwh > 0:
                avail = (cap_soc - 0.2) * 3600000.0 / dt
                if avail < 0.0: avail = 0.0
                if cap_w > avail: cap_w = avail
        else:
            deficit = -need
            charge = deficit if deficit < pmax else pmax
            if cap_kwh > 0:
                room = (cap_kwh - cap_soc - 0.2) * 3600000.0 / dt
                if room < 0.0: room = 0.0
                if charge > room: charge = room
            cap_w = -charge
            burner = deficit - charge
            max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
            if max_burn < 0.0: max_burn = 0.0
            if burner > max_burn: burner = max_burn
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_w)}
