import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 45, "cap_kw": 9000}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.seen = set()
        self.trans = []  # dicts: kind, te, pre, post
        self.cap_kwh = 45.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        cap_kw_w = 9000.0 * 1000.0

        if self.target is None:
            self.target = fac
            self.lp = fac

        # slow low-pass of facility: tracks steady level, rejects 0.117 Hz
        tau_lp = 15.0
        a = dt / (tau_lp + dt)
        self.lp += a * (fac - self.lp)

        # register announced events
        for e in obs.get("events", []) or []:
            try:
                kind = e["kind"]; te = float(e["t"])
            except Exception:
                continue
            key = (kind, te)
            if key in self.seen:
                continue
            self.seen.add(key)
            delta = 0.0
            if kind in ("job_start", "pause_end"):
                delta = 6.85e6
            elif kind in ("job_end", "pause_start"):
                delta = -6.85e6
            else:
                continue
            self.trans.append({"kind": kind, "te": te, "delta": delta, "pre": None, "post": None})
        self.trans.sort(key=lambda d: d["te"])

        D = 70.0
        half = 0.5 * D
        # prune finished transitions
        self.trans = [tr for tr in self.trans if t < tr["te"] + half + 5.0]

        plan = self.lp
        in_transition = False
        active = None
        for tr in self.trans:
            if t >= tr["te"] - half - 1.0 and t <= tr["te"] + half + 5.0:
                active = tr
                break
            if tr["te"] - half > t:
                break

        if active is not None:
            in_transition = True
            if active["pre"] is None:
                # capture pre level from low-pass (still at old level at window start)
                pre = self.lp
                # for chained events, previous post would be better, lp is close
                active["pre"] = pre
                post = pre + active["delta"]
                # clamp to plausible facility range
                lo = float(obs.get("base_w", 2.294e6)) * 0.9
                hi = nameplate * 0.92
                if post < lo:
                    post = lo
                if post > hi:
                    post = hi
                active["post"] = post
            start = active["te"] - half
            end = active["te"] + half
            if t <= start:
                plan = active["pre"]
            elif t >= end:
                plan = active["post"]
            else:
                s = (t - start) / D
                sm = s * s * (3.0 - 2.0 * s)
                plan = active["pre"] + (active["post"] - active["pre"]) * sm
        # else plan = lp

        # rate-limit target motion (0.013 frac/s < 0.02 limit, margin for tracking)
        slew = 0.013 * nameplate
        max_step = slew * dt
        diff = plan - self.target
        if diff > max_step:
            diff = max_step
        elif diff < -max_step:
            diff = -max_step
        self.target += diff

        # SOC recentering (disabled during transitions so it does not fight plan)
        recenter = 0.0
        if not in_transition and self.cap_kwh > 0:
            soc = float(obs.get("cap_soc_kwh", 0.5 * self.cap_kwh))
            excess = soc - 0.5 * self.cap_kwh
            recenter = excess * 8000.0  # W per kWh excess; discharges if high
            if recenter > 200000.0:
                recenter = 200000.0
            elif recenter < -200000.0:
                recenter = -200000.0

        need = fac - self.target + recenter  # = discharge - burner required
        burner = 0.0
        cap = 0.0
        if need >= 0.0:
            cap = need if need < cap_kw_w else cap_kw_w
        else:
            charge_needed = -need
            soc = float(obs.get("cap_soc_kwh", 0.5 * self.cap_kwh))
            # if cap nearly full, burn instead of charging
            if soc > 0.97 * self.cap_kwh and self.cap_kwh > 0:
                gpu = float(obs.get("gpu_w", 0.0))
                gpu_max = float(obs.get("gpu_max_w", gpu))
                head = gpu_max - gpu
                if head < 0:
                    head = 0.0
                burner = charge_needed if charge_needed < head else head
                rem = charge_needed - burner
                cap = -rem
            else:
                if charge_needed <= cap_kw_w:
                    cap = -charge_needed
                else:
                    cap = -cap_kw_w
                    rem = charge_needed - cap_kw_w
                    gpu = float(obs.get("gpu_w", 0.0))
                    gpu_max = float(obs.get("gpu_max_w", gpu))
                    head = gpu_max - gpu
                    if head > 0:
                        burner = rem if rem < head else head
        if burner < 0:
            burner = 0.0
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
