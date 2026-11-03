import math

DESIGN = {"battery_kwh": 800.0, "battery_kw": 1600.0, "cap_kwh": 25.0, "cap_kw": 6000.0}

def _clamp(x, lo, hi):
    return lo if x < lo else (hi if x > hi else x)

class Controller:
    def __init__(self):
        self.target = None
        self.vel = 0.0
        self.slow = None
        self.events = {}
        self.rec = 0.0
        self.b_lp = 0.0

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
        batt_kwh = float(dsgn.get("battery_kwh", DESIGN["battery_kwh"]) or 0.0)
        batt_kw = float(dsgn.get("battery_kw", DESIGN["battery_kw"]) or 0.0)
        cap_soc = float(obs.get("cap_soc_kwh", 0.5 * cap_kwh))
        batt_soc = float(obs.get("battery_soc_kwh", 0.5 * batt_kwh))
        cap_max = cap_kw * 1000.0 if cap_kwh > 0 else 0.0
        batt_max = batt_kw * 1000.0 if batt_kwh > 0 else 0.0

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
        a_slow = 1.0 - math.exp(-dt / 25.0)
        self.slow += (fac - self.slow) * a_slow

        TRAIN = 11.116e6
        vmax = 0.0150 * nameplate
        next_up = None
        for (kind, te) in self.events:
            if kind in ("job_start", "pause_end") and te >= t - 0.001:
                if next_up is None or te < next_up:
                    next_up = te
        D = self.slow
        if next_up is not None:
            dist = TRAIN - self.target
            if dist <= 0.0:
                if next_up - t < 120.0:
                    D = TRAIN
            elif next_up - t <= dist / vmax + 2.0:
                D = TRAIN

        amax = vmax / 2.5
        des_vel = _clamp((D - self.target) / 2.0, -vmax, vmax)
        dv = _clamp(des_vel - self.vel, -amax * dt, amax * dt)
        self.vel += dv
        self.target += self.vel * dt

        cap_frac = (cap_soc / cap_kwh) if cap_kwh > 0 else 0.5
        batt_frac = (batt_soc / batt_kwh) if batt_kwh > 0 else 0.5

        # gentle SoC recentring via small, slow grid offset (mainly battery)
        des_rec = 0.0
        if batt_kwh > 0:
            des_rec = (batt_soc - 0.5 * batt_kwh) * 800.0
            des_rec = _clamp(des_rec, -1.2e5, 1.2e5)
        dr = _clamp(des_rec - self.rec, -3.0e4 * dt, 3.0e4 * dt)
        self.rec += dr

        desired_grid = self.target - self.rec
        S = fac - desired_grid  # need (batt+cap discharge) - burner = S
        burner_max = max(0.0, gpu_max - gpu)
        burner = 0.0
        cap = 0.0
        batt = 0.0

        # SoC tapers (fraction of max power available)
        cap_dis_f = _clamp((cap_frac - 0.04) / 0.30, 0.0, 1.0)
        cap_chg_f = _clamp((0.96 - cap_frac) / 0.30, 0.0, 1.0)
        batt_dis_f = _clamp((batt_frac - 0.04) / 0.30, 0.0, 1.0)
        batt_chg_f = _clamp((0.96 - batt_frac) / 0.30, 0.0, 1.0)

        if S >= 0.0:
            # battery takes low-passed (sustained) part, cap the fast rest
            a_b = 1.0 - math.exp(-dt / 3.0)
            self.b_lp += (S - self.b_lp) * a_b
            batt = _clamp(self.b_lp, 0.0, batt_max * batt_dis_f)
            cap = S - batt
            if cap > cap_max * cap_dis_f:
                cap = cap_max * cap_dis_f
                # shift remainder to battery up to its tapered limit
                batt = _clamp(S - cap, 0.0, batt_max * batt_dis_f)
                cap = S - batt
                if cap > cap_max * cap_dis_f:
                    cap = cap_max * cap_dis_f
            if cap < 0.0:
                cap = 0.0
                batt = _clamp(S, 0.0, batt_max * batt_dis_f)
        else:
            self.b_lp *= math.exp(-dt / 1.0)
            neg = -S
            # charge stores first (stored energy replaces future burner),
            # burner takes the remainder. Tapers make handover smooth.
            charge_cap = min(neg, cap_max * cap_chg_f)
            rem = neg - charge_cap
            charge_batt = min(rem, batt_max * batt_chg_f)
            rem -= charge_batt
            burner = rem
            if burner > burner_max:
                # burner saturated: exceed tapers up to hard limits
                extra = burner - burner_max
                burner = burner_max
                add_b = min(extra, batt_max - charge_batt)
                charge_batt += add_b
                extra -= add_b
                add_c = min(extra, cap_max - charge_cap)
                charge_cap += add_c
            cap = -charge_cap
            batt = -charge_batt

        burner = _clamp(burner, 0.0, burner_max)
        cap = _clamp(cap, -cap_max, cap_max)
        batt = _clamp(batt, -batt_max, batt_max)
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
