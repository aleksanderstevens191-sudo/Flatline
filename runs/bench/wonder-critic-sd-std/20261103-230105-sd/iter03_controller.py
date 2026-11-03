import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 20.0, "cap_kw": 5000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.vel = 0.0
        self.slow = None
        self.events = {}
        self.rec = 0.0
        self.b_slow = 0.0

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
        if cap_kwh <= 0:
            cap_max_w = 0.0

        for e in obs.get("events", []) or []:
            try:
                self.events[(e.get("kind"), float(e.get("t", 0.0)))] = 1
            except Exception:
                pass
        if len(self.events) > 300:
            self.events = {k: 1 for k in self.events if k[1] > t - 120.0}

        if self.target is None:
            self.target = fac
            self.slow = fac

        # slow facility level
        a_slow = 1.0 - math.exp(-dt / 25.0)
        self.slow += (fac - self.slow) * a_slow

        TRAIN = 11.116e6
        vmax = 0.0180 * nameplate

        # next announced up-event
        next_up = None
        for (kind, te) in self.events:
            if kind in ("job_start", "pause_end") and te >= t - 0.001:
                if next_up is None or te < next_up:
                    next_up = te

        D = self.slow
        if next_up is not None:
            dist = TRAIN - self.target
            if dist <= 0.0:
                if next_up - t < 90.0:
                    D = TRAIN
            else:
                need = dist / vmax + 2.0
                if next_up - t <= need:
                    D = TRAIN
                # else: allow D=slow (dip between pauses / before job)

        # accel/velocity limited target tracker
        amax = vmax / 2.0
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
        # gentle SoC recentring via small grid offset
        des_rec = 0.0
        if cap_kwh > 0:
            des_rec = (cap_soc - 0.5 * cap_kwh) * 15000.0
            if des_rec > 2.0e5: des_rec = 2.0e5
            elif des_rec < -2.0e5: des_rec = -2.0e5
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

        if S >= 0.0:
            f = (soc_frac - 0.05) / 0.30
            if f > 1.0: f = 1.0
            elif f < 0.0: f = 0.0
            cap = S if S < cap_max_w * f else cap_max_w * f
            self.b_slow = 0.0
        else:
            neg = -S
            # charge taper near full
            fc = (0.95 - soc_frac) / 0.30
            if fc > 1.0: fc = 1.0
            elif fc < 0.0: fc = 0.0
            charge_cap_lim = cap_max_w * fc
            # small negative offsets -> cap (ripple); sustained large -> burner
            desired_charge = neg if neg < 1.5e6 else 1.5e6
            if desired_charge > charge_cap_lim: desired_charge = charge_cap_lim
            sustained = neg - desired_charge
            a_b = 1.0 - math.exp(-dt / 4.0)
            self.b_slow += (sustained - self.b_slow) * a_b
            burner = self.b_slow
            # burner+cap must cover neg instantly (burner can step)
            if burner + charge_cap_lim < neg:
                burner = neg - charge_cap_lim
            if burner > burner_max:
                burner = burner_max
            charge = neg - burner
            if charge > charge_cap_lim:
                # need more charge than taper wants; use up to hard limit
                charge = neg - burner
                if charge > cap_max_w: charge = cap_max_w
            elif charge < 0.0:
                charge = 0.0
            cap = -charge

        if burner < 0.0: burner = 0.0
        elif burner > burner_max: burner = burner_max
        if cap > cap_max_w: cap = cap_max_w
        elif cap < -cap_max_w: cap = -cap_max_w
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
