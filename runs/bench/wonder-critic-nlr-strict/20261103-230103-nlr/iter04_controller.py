import math

DESIGN = {"battery_kwh": 400, "battery_kw": 800, "cap_kwh": 20, "cap_kw": 8000}

class Controller:
    def __init__(self):
        self.g = None; self.fac0 = None
        self.ema_vslow = None; self.ema_mid = None
        self.learned_high = None; self.learned_low = None
        self.seen = set(); self.evts = []
        self.batt_lp = 0.0

    def _timeline_level(self, t):
        cur = self.fac0
        for ev in self.evts:
            ws = ev["ta"] if ev["up"] else ev["t"]
            we = (ev["t"] + 20.0) if ev["up"] else (ev["t"] + 110.0)
            if t < ws: return cur
            if t <= we:
                u = (t - ws) / max(1.0, we - ws)
                s = 0.5 - 0.5 * math.cos(math.pi * u)
                return cur + (ev["level"] - cur) * s
            cur = ev["level"]
        return cur

    def _in_transition(self, t):
        for ev in self.evts:
            ws = ev["ta"] if ev["up"] else ev["t"]
            we = (ev["t"] + 25.0) if ev["up"] else (ev["t"] + 115.0)
            if ws <= t <= we: return True
        return False

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"]); nameplate = float(obs["nameplate_w"])
        dgn = obs["design"]
        cap_kwh = float(dgn["cap_kwh"]); cap_soc = float(obs["cap_soc_kwh"]); cap_kw = float(dgn["cap_kw"])
        bat_kwh = float(dgn["battery_kwh"]); bat_soc = float(obs["battery_soc_kwh"]); bat_kw = float(dgn["battery_kw"])

        if self.g is None:
            self.g = fac; self.fac0 = fac
            self.ema_vslow = fac; self.ema_mid = fac
            self.learned_high = 0.898 * nameplate; self.learned_low = 0.317 * nameplate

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

        for ev in self.evts:
            if (not ev["revised"]) and t > ev["t"] + 9.0 and t < ev["t"] + 140.0:
                if abs(self.ema_mid - ev["level"]) > 250000.0:
                    ev["level"] = min(max(self.ema_mid, 0.15 * nameplate), 0.98 * nameplate)
                ev["revised"] = True

        L = self._timeline_level(t) if self.evts else self.ema_vslow
        # combined-SoC droop (strong recentring through the grid level)
        etot = cap_kwh + bat_kwh
        if etot > 0:
            err = (cap_soc + bat_soc) - 0.5 * etot
            adj = -12000.0 * err
            if adj > 1200000.0: adj = 1200000.0
            if adj < -1200000.0: adj = -1200000.0
            L += adj
        if L < 0.0: L = 0.0

        dg = (L - self.g) * (1.0 - math.exp(-dt / 35.0))
        max_dg = 100000.0 * dt
        if dg > max_dg: dg = max_dg
        if dg < -max_dg: dg = -max_dg
        self.g += dg
        if self.g < 0.0: self.g = 0.0

        need = fac - self.g  # >0 discharge, <0 charge/burner
        pcap = cap_kw * 1000.0; pbat = bat_kw * 1000.0
        # battery low-frequency share state
        self.batt_lp += (need - self.batt_lp) * (1.0 - math.exp(-dt / 25.0))

        cap_w = 0.0; bat_w = 0.0; burner = 0.0
        if need < 0.0 and self._in_transition(t):
            # burner-first: raise/hold grid without filling storage
            max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
            if max_burn < 0.0: max_burn = 0.0
            deficit = -need
            burner = deficit if deficit < max_burn else max_burn
            deficit -= burner
            need = -deficit  # remainder to charge into storage (<=0)
            if need >= 0.0:
                return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": 0.0}

        # battery = low-pass of need, cap = rest
        bat_w = self.batt_lp
        if bat_w > pbat: bat_w = pbat
        if bat_w < -pbat: bat_w = -pbat
        cap_w = need - bat_w
        if cap_w > pcap: cap_w = pcap
        if cap_w < -pcap: cap_w = -pcap
        # redistribute overflow between stores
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
        # SoC guards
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
        # burner covers any remaining charging-side shortfall
        resid = need - bat_w - cap_w  # <0 means grid too high: burn
        if resid < 0.0:
            max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
            if max_burn < 0.0: max_burn = 0.0
            b = -resid
            burner += b if b < max_burn else max_burn
        return {"burner_w": float(burner), "battery_w": float(bat_w), "cap_w": float(cap_w)}
