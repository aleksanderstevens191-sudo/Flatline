import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 15.0, "cap_kw": 4000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.vel = 0.0
        self.slow = None
        self.prev_fac = None
        self.events = {}
        self.rec = 0.0

    def step(self, obs):
        t = float(obs.get("t", 0.0))
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        fac = float(obs["facility_w"])
        gpu = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", gpu))
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        dsgn = obs.get("design", {}) or {}
        cap_kwh = float(dsgn.get("cap_kwh", DESIGN["cap_kwh"]) or 0.0)
        cap_kw = float(dsgn.get("cap_kw", DESIGN["cap_kw"]) or 0.0)
        cap_soc = float(obs.get("cap_soc_kwh", 0.5 * cap_kwh))
        cap_max_w = cap_kw * 1000.0

        for e in obs.get("events", []) or []:
            try:
                self.events[(e.get("kind"), float(e.get("t", 0.0)))] = e
            except Exception:
                pass
        # prune old events occasionally
        if len(self.events) > 200:
            self.events = {k: v for k, v in self.events.items() if k[1] > t - 120.0}

        if self.target is None:
            self.target = fac
            self.slow = fac
            self.prev_fac = fac

        if self.prev_fac is not None and abs(fac - self.prev_fac) > 8.0e5:
            self.slow = fac
        else:
            a = 1.0 - math.exp(-dt / 25.0)
            self.slow += (fac - self.slow) * a

        TRAIN = 11.116e6
        IDLE = 4.285e6
        vmax = 0.0160 * nameplate
        D = self.slow
        best_up = None
        down_recent = False
        for (kind, te) in list(self.events.keys()):
            if kind in ("job_start", "pause_end"):
                if 0.0 <= te - t < 95.0 and (best_up is None or te < best_up):
                    best_up = te
            elif kind in ("job_end", "pause_start"):
                if 0.0 <= t - te < 90.0:
                    down_recent = True
        if best_up is not None:
            dist = TRAIN - self.target
            if dist <= 0.0 or (best_up - t) <= dist / vmax + 3.0:
                D = TRAIN
        if down_recent:
            D = IDLE if IDLE < self.slow + 2.0e5 else self.slow

        amax = vmax / 1.5
        des_vel = (D - self.target) / 2.0
        if des_vel > vmax: des_vel = vmax
        elif des_vel < -vmax: des_vel = -vmax
        dv = des_vel - self.vel
        lim = amax * dt
        if dv > lim: dv = lim
        elif dv < -lim: dv = -lim
        self.vel += dv
        self.target += self.vel * dt

        soc_frac = (cap_soc / cap_kwh) if cap_kwh > 0 else 0.5
        # slow SoC recentring as a small grid offset
        des_rec = 0.0
        if cap_kwh > 0:
            des_rec = (cap_soc - 0.5 * cap_kwh) * 20000.0
            if des_rec > 2.5e5: des_rec = 2.5e5
            elif des_rec < -2.5e5: des_rec = -2.5e5
        dr = des_rec - self.rec
        rlim = 5.0e4 * dt
        if dr > rlim: dr = rlim
        elif dr < -rlim: dr = -rlim
        self.rec += dr

        desired_grid = self.target - self.rec
        S = fac - desired_grid  # need cap_discharge - burner = S
        burner_max = gpu_max - gpu
        if burner_max < 0.0: burner_max = 0.0
        burner = 0.0
        cap = 0.0
        if cap_kwh <= 0:
            cap_max_w = 0.0

        if S >= 0.0:
            # discharge: taper as SoC -> 0.08 so plant never hard-clips
            f = (soc_frac - 0.08) / 0.35
            if f > 1.0: f = 1.0
            elif f < 0.0: f = 0.0
            cap = S if S < cap_max_w * f else cap_max_w * f
            # any remainder is unmet (grid above target); burner cannot help
        else:
            neg = -S
            # charge: taper as SoC -> 0.92; burner smoothly takes the rest
            f = (0.92 - soc_frac) / 0.35
            if f > 1.0: f = 1.0
            elif f < 0.0: f = 0.0
            charge = neg if neg < cap_max_w * f else cap_max_w * f
            cap = -charge
            burner = neg - charge
            if burner > burner_max:
                # burner saturated: use remaining cap charge regardless of taper
                extra = burner - burner_max
                burner = burner_max
                cap -= extra
                if cap < -cap_max_w: cap = -cap_max_w

        if burner < 0.0: burner = 0.0
        elif burner > burner_max: burner = burner_max
        if cap > cap_max_w: cap = cap_max_w
        elif cap < -cap_max_w: cap = -cap_max_w
        self.prev_fac = fac
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
