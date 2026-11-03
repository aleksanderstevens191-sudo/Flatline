import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 15, "cap_kw": 6000}

class Controller:
    def __init__(self):
        self.t_prev = None
        self.base = None
        self.ema_slow = None
        self.ema_fast = None
        self.learned_high = None
        self.learned_low = None
        self.seen = set()
        self.plan = None
        self.plan_done_base = None

    def _current_target(self, t):
        if self.plan is not None:
            p = self.plan
            if t <= p["start"]:
                return p["s_level"]
            if t >= p["end"]:
                return p["e_level"]
            u = (t - p["start"]) / max(1.0, p["end"] - p["start"])
            s = 0.5 - 0.5 * math.cos(math.pi * u)
            return p["s_level"] + (p["e_level"] - p["s_level"]) * s
        return self.base

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        fac = float(obs["facility_w"]); nameplate = float(obs["nameplate_w"])
        cap_kwh = float(obs["design"]["cap_kwh"]); cap_soc = float(obs["cap_soc_kwh"])

        if self.base is None:
            self.base = fac
            self.ema_slow = fac
            self.ema_fast = fac
            self.learned_high = 0.898 * nameplate
            self.learned_low = 0.28 * nameplate
            self.t_prev = t

        # EMAs
        a_s = 1.0 - math.exp(-dt / 90.0)
        a_f = 1.0 - math.exp(-dt / 3.0)
        self.ema_slow += (fac - self.ema_slow) * a_s
        self.ema_fast += (fac - self.ema_fast) * a_f

        # Discover newly announced events
        for ev in obs.get("events", []):
            key = (ev["kind"], float(ev["t"]))
            if key in self.seen:
                continue
            self.seen.add(key)
            kind = ev["kind"]; ev_t = float(ev["t"])
            # capture pre-event level
            mid = 0.5 * (self.learned_high + self.learned_low)
            if kind in ("job_end", "pause_start"):
                if self.ema_slow > mid:
                    self.learned_high = self.ema_slow
                guess = self.learned_low
            else:
                if self.ema_slow < mid:
                    self.learned_low = self.ema_slow
                guess = self.learned_high
            cur = self._current_target(t)
            self.plan = {"start": t, "end": ev_t + 20.0, "s_level": cur,
                         "e_level": guess, "ev_t": ev_t, "kind": kind, "revised": False}

        # Revise plan level once post-event level is observable
        if self.plan is not None:
            p = self.plan
            if (not p["revised"]) and t > p["ev_t"] + 4.0:
                if abs(self.ema_fast - p["e_level"]) > 150000.0:
                    cur = self._current_target(t)
                    dur = max(45.0, abs(self.ema_fast - cur) / 70000.0)
                    self.plan = {"start": t, "end": t + dur, "s_level": cur,
                                 "e_level": self.ema_fast, "ev_t": p["ev_t"],
                                 "kind": p["kind"], "revised": True}
                    p = self.plan

        # Target evolution
        if self.plan is not None and t >= self.plan["end"]:
            self.base = self.plan["e_level"]
            self.plan = None
        if self.plan is not None:
            target0 = self._current_target(t)
        else:
            # slow tracking of sustained mean (second-order-slow, no oscillation feedthrough)
            self.base += (self.ema_slow - self.base) * (1.0 - math.exp(-dt / 25.0))
            target0 = self.base

        # SoC droop: let grid share a little of sustained excursions to recentre cap
        err_kwh = cap_soc - 0.5 * cap_kwh
        target = target0 - 25000.0 * err_kwh
        if target < 0.0:
            target = 0.0

        need = fac - target  # >0: discharge storage, <0: charge storage
        cap_kw = float(obs["design"]["cap_kw"])
        cap_w = need
        if cap_w > cap_kw * 1000.0:
            cap_w = cap_kw * 1000.0
        if cap_w < -cap_kw * 1000.0:
            cap_w = -cap_kw * 1000.0
        # self SoC limits (keep small margin)
        if dt > 0:
            if cap_w > 0:
                max_w = max(0.0, (cap_soc - 0.02) * 3600000.0 / dt)
                if cap_w > max_w: cap_w = max_w
            elif cap_w < 0:
                max_w = max(0.0, (cap_kwh - cap_soc - 0.02) * 3600000.0 / dt)
                if cap_w < -max_w: cap_w = -max_w
        burner = cap_w - need  # needed if cap could not charge enough
        if burner < 0.0:
            burner = 0.0
        max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
        if burner > max_burn: burner = max(0.0, max_burn)
        self.t_prev = t
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_w)}
