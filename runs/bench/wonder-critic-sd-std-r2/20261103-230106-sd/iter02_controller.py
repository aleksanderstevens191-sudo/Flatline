import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 45, "cap_kw": 9000}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.base = None
        self.seen = set()
        self.trans = []  # [te, delta]
        self.cap_kwh = 45.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        cap_kw_w = 9000000.0

        if self.target is None:
            self.target = fac
            self.lp = fac
            self.base = fac

        # Slow low-pass of facility: rejects 0.117 Hz oscillation.
        tau_lp = 15.0
        a = dt / (tau_lp + dt)
        self.lp += a * (fac - self.lp)

        for e in obs.get("events", []) or []:
            try:
                kind = e["kind"]; te = float(e["t"])
            except Exception:
                continue
            key = (kind, te)
            if key in self.seen:
                continue
            self.seen.add(key)
            if kind in ("job_start", "pause_end"):
                delta = 6.85e6
            elif kind in ("job_end", "pause_start"):
                delta = -6.85e6
            else:
                continue
            self.trans.append([te, delta])
        self.trans.sort(key=lambda d: d[0])

        D = 70.0
        half = 0.5 * D

        # Fold completed transitions into the frozen baseline.
        while self.trans and t >= self.trans[0][0] + half:
            self.base += self.trans[0][1]
            self.trans.pop(0)

        frozen = bool(self.trans) and (t >= self.trans[0][0] - half)

        if not frozen:
            # No transition in progress: baseline tracks slow facility level.
            self.base = self.lp
            plan = self.lp
        else:
            # Sum contributions of ALL pending transitions (handles a
            # pause_start/pause_end pair whose windows overlap).
            plan = self.base
            for te, delta in self.trans:
                s = (t - (te - half)) / D
                if s <= 0.0:
                    continue
                elif s >= 1.0:
                    plan += delta
                else:
                    plan += delta * s * s * (3.0 - 2.0 * s)
            # Clamp to plausible range.
            lo = float(obs.get("base_w", 2.294e6)) * 0.85
            hi = nameplate * 0.93
            if plan < lo:
                plan = lo
            elif plan > hi:
                plan = hi

        # Slew-limit the grid target.
        slew = 0.013 * nameplate
        max_step = slew * dt
        diff = plan - self.target
        if diff > max_step:
            diff = max_step
        elif diff < -max_step:
            diff = -max_step
        self.target += diff

        # Gentle SoC recentering only outside transitions.
        recenter = 0.0
        if not frozen and self.cap_kwh > 0:
            soc = float(obs.get("cap_soc_kwh", 22.5))
            excess = soc - 22.5
            if excess > 2.0 or excess < -2.0:
                recenter = excess * 5000.0
                if recenter > 100000.0:
                    recenter = 100000.0
                elif recenter < -100000.0:
                    recenter = -100000.0

        need = fac - self.target + recenter
        burner = 0.0
        cap = 0.0
        if need >= 0.0:
            cap = need if need < cap_kw_w else cap_kw_w
        else:
            charge_needed = -need
            soc = float(obs.get("cap_soc_kwh", 22.5))
            if charge_needed <= cap_kw_w and soc < 0.97 * self.cap_kwh:
                cap = -charge_needed
            else:
                cap = -cap_kw_w if soc < 0.97 * self.cap_kwh else 0.0
                rem = charge_needed + cap  # cap<=0, rem>=0 remaining
                if rem > 0.0:
                    gpu = float(obs.get("gpu_w", 0.0))
                    gpu_max = float(obs.get("gpu_max_w", gpu))
                    head = gpu_max - gpu
                    if head > 0.0:
                        burner = rem if rem < head else head
        if burner < 0.0:
            burner = 0.0
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
