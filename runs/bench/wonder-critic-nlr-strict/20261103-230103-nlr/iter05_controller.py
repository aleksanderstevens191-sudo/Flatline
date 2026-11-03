import math

DESIGN = {"battery_kwh": 300, "battery_kw": 600, "cap_kwh": 15, "cap_kw": 8000}

class Controller:
    def __init__(self):
        self.g = None; self.fac0 = None
        self.ema_slow = None; self.ema_vslow = None
        self.learned_high = None; self.learned_low = None
        self.seen = set(); self.evts = []; self.batt_lp = 0.0

    def _window(self, ev):
        if ev["up"]: return (ev["ta"], ev["t"] + 20.0)
        return (ev["t"], ev["t"] + 110.0)

    def _timeline_level(self, t):
        cur = self.fac0
        for ev in self.evts:
            ws, we = self._window(ev)
            if t < ws: return cur
            if t <= we:
                u = (t - ws) / max(1.0, we - ws)
                s = 0.5 - 0.5 * math.cos(math.pi * u)
                return cur + (ev["level"] - cur) * s
            cur = ev["level"]
        return cur

    def _flags(self, t):
        intr = False; down = False
        for ev in self.evts:
            ws, we = self._window(ev)
            if ws <= t <= we:
                intr = True
                if t >= ev["t"] and not ev["up"]: down = True
        return intr, down

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"]); nameplate = float(obs["nameplate_w"])
        dgn = obs["design"]
        cap_kwh = float(dgn["cap_kwh"]); cap_soc = float(obs["cap_soc_kwh"]); cap_kw = float(dgn["cap_kw"])
        bat_kwh = float(dgn["battery_kwh"]); bat_soc = float(obs["battery_soc_kwh"]); bat_kw = float(dgn["battery_kw"])

        if self.g is None:
            self.g = fac; self.fac0 = fac
            self.ema_slow = fac; self.ema_vslow = fac
            self.learned_high = 0.898 * nameplate; self.learned_low = 0.29 * nameplate

        self.ema_slow += (fac - self.ema_slow) * (1.0 - math.exp(-dt / 60.0))
        self.ema_vslow += (fac - self.ema_vslow) * (1.0 - math.exp(-dt / 75.0))

        for ev in obs.get("events", []):
            key = (ev["kind"], float(ev["t"]))
            if key in self.seen: continue
            self.seen.add(key)
            kind = ev["kind"]; ev_t = float(ev["t"]); ta = float(ev.get("t_announce", t))
            up = kind in ("job_start", "pause_end")
            if up:
                if self.ema_vslow < 0.45 * nameplate:
                    self.learned_low = min(max(self.ema_vslow, 0.22 * nameplate), 0.38 * nameplate)
                lvl = self.learned_high
            else:
                if self.ema_vslow > 0.60 * nameplate:
                    self.learned_high = min(max(self.ema_vslow, 0.82 * nameplate), 0.95 * nameplate)
                lvl = self.learned_low
            self.evts.append({"kind": kind, "t": ev_t, "ta": ta, "level": lvl, "up": up})
            self.evts.sort(key=lambda e: e["t"])

        if self.evts:
            intr, down = self._flags(t)
            L = self._timeline_level(t) if intr else self.ema_slow
        else:
            down = False; L = self.ema_slow

        etot = cap_kwh + bat_kwh
        if etot > 0:
            err = (cap_soc + bat_soc) - 0.45 * etot
            adj = -25000.0 * err
            if adj > 1000000.0: adj = 1000000.0
            if adj < -1000000.0: adj = -1000000.0
            L += adj
        if L < 0.0: L = 0.0

        dg = (L - self.g) * (1.0 - math.exp(-dt / 35.0))
        max_dg = 110000.0 * dt
        if dg > max_dg: dg = max_dg
        if dg < -max_dg: dg = -max_dg
        self.g += dg
        if self.g < 0.0: self.g = 0.0

        need = fac - self.g
        pcap = cap_kw * 1000.0; pbat = bat_kw * 1000.0
        self.batt_lp += (need - self.batt_lp) * (1.0 - math.exp(-dt / 20.0))

        burner = 0.0
        if need < 0.0 and down:
            max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
            if max_burn < 0.0: max_burn = 0.0
            deficit = -need
            burner = deficit if deficit < max_burn else max_burn
            need += burner
            if need >= 0.0:
                return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": 0.0}

        cap_frac = (cap_soc / cap_kwh) if cap_kwh > 0 else 0.5
        bias = (0.45 - cap_frac) * 800000.0
        if bias > 500000.0: bias = 500000.0
        if bias < -500000.0: bias = -500000.0
        bat_w = self.batt_lp + bias
        if bat_w > pbat: bat_w = pbat
        if bat_w < -pbat: bat_w = -pbat
        cap_w = need - bat_w
        if cap_w > pcap: cap_w = pcap
        if cap_w < -pcap: cap_w = -pcap
        rem = need - bat_w - cap_w
        if rem != 0.0:
            bat_w += rem
            if bat_w > pbat: bat_w = pbat
            if bat_w < -pbat: bat_w = -pbat
            rem = need - bat_w - cap_w
            if rem != 0.0:
                cap_w += rem
                if cap_w > pcap: cap_w = pcap
                if cap_w < -pcap: cap_w = -pcap
        if bat_kwh > 0:
            if bat_w > 0:
                mx = (bat_soc - 1.0) * 3600000.0 / dt
                if mx < 0.0: mx = 0.0
                if bat_w > mx: bat_w = mx
            elif bat_w < 0:
                mx = (bat_kwh - bat_soc - 1.0) * 3600000.0 / dt
                if mx < 0.0: mx = 0.0
                if bat_w < -mx: bat_w = -mx
        if cap_kwh > 0:
            if cap_w > 0:
                mx = (cap_soc - 0.05) * 3600000.0 / dt
                if mx < 0.0: mx = 0.0
                if cap_w > mx: cap_w = mx
            elif cap_w < 0:
                mx = (cap_kwh - cap_soc - 0.05) * 3600000.0 / dt
                if mx < 0.0: mx = 0.0
                if cap_w < -mx: cap_w = -mx
        resid = need - bat_w - cap_w
        if resid < 0.0:
            max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
            if max_burn < 0.0: max_burn = 0.0
            b = -resid
            burner += b if b < max_burn else max_burn
        return {"burner_w": float(burner), "battery_w": float(bat_w), "cap_w": float(cap_w)}
