import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 60, "cap_kw": 10000}

class Controller:
    def __init__(self):
        self.g = None
        self.ema_vslow = None
        self.ema_mid = None
        self.learned_high = None
        self.learned_low = None
        self.seen = set()
        self.pending_down = []
        self.plan_level = None
        self.plan_until = -1.0
        self.plan_ev_t = -1.0
        self.plan_revised = True

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"]); nameplate = float(obs["nameplate_w"])
        cap_kwh = float(obs["design"]["cap_kwh"]); cap_soc = float(obs["cap_soc_kwh"])
        cap_kw = float(obs["design"]["cap_kw"])

        if self.g is None:
            self.g = fac
            self.ema_vslow = fac
            self.ema_mid = fac
            self.learned_high = 0.898 * nameplate
            self.learned_low = 0.317 * nameplate

        self.ema_vslow += (fac - self.ema_vslow) * (1.0 - math.exp(-dt / 75.0))
        self.ema_mid += (fac - self.ema_mid) * (1.0 - math.exp(-dt / 10.0))

        # discover events
        for ev in obs.get("events", []):
            key = (ev["kind"], float(ev["t"]))
            if key in self.seen: continue
            self.seen.add(key)
            kind = ev["kind"]; ev_t = float(ev["t"])
            mid = 0.5 * (self.learned_high + self.learned_low)
            if kind in ("job_end", "pause_start"):
                if self.ema_vslow > mid: self.learned_high = self.ema_vslow
                self.pending_down.append((ev_t, self.learned_low))
            else:
                if self.ema_vslow < mid: self.learned_low = self.ema_vslow
                # up: start pre-ramp now
                self.plan_level = self.learned_high
                self.plan_until = ev_t + 25.0
                self.plan_ev_t = ev_t
                self.plan_revised = False

        # activate pending down-events at their time
        still = []
        for (ev_t, lvl) in self.pending_down:
            if t >= ev_t:
                self.plan_level = lvl
                self.plan_until = ev_t + 120.0
                self.plan_ev_t = ev_t
                self.plan_revised = False
            else:
                still.append((ev_t, lvl))
        self.pending_down = still

        # revise plan level shortly after the physical event using mid EMA
        if self.plan_level is not None and (not self.plan_revised) and t > self.plan_ev_t + 9.0:
            if abs(self.ema_mid - self.plan_level) > 300000.0:
                self.plan_level = self.ema_mid
            self.plan_revised = True

        if self.plan_level is not None and t > self.plan_until:
            self.plan_level = None

        # desired level
        if self.plan_level is not None:
            L = self.plan_level
        else:
            L = self.ema_vslow
        # SoC droop (keep cap near 40%: headroom to charge on down-steps)
        if cap_kwh > 0:
            soc_frac = cap_soc / cap_kwh
        else:
            soc_frac = 0.5
        L += (0.40 - soc_frac) * 1500000.0
        if L < 0.0: L = 0.0

        # move grid target: exponential approach, slew-limited to ~115 kW/s
        dg = (L - self.g) * (1.0 - math.exp(-dt / 35.0))
        max_dg = 115000.0 * dt
        if dg > max_dg: dg = max_dg
        if dg < -max_dg: dg = -max_dg
        self.g += dg
        if self.g < 0.0: self.g = 0.0

        need = fac - self.g  # >0 discharge, <0 charge/burner
        cap_w = 0.0; burner = 0.0
        pmax = cap_kw * 1000.0
        if need >= 0.0:
            cap_w = need if need < pmax else pmax
            if cap_kwh > 0:
                avail = (cap_soc - 0.5) * 3600000.0 / dt
                if avail < 0.0: avail = 0.0
                if cap_w > avail: cap_w = avail
        else:
            deficit = -need
            charge = deficit if deficit < pmax else pmax
            if cap_kwh > 0:
                room = (cap_kwh - cap_soc - 0.5) * 3600000.0 / dt
                if room < 0.0: room = 0.0
                if charge > room: charge = room
            cap_w = -charge
            burner = deficit - charge
            max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
            if max_burn < 0.0: max_burn = 0.0
            if burner > max_burn: burner = max_burn
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_w)}
