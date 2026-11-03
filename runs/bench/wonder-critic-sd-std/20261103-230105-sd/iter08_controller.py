import math

DESIGN = {"battery_kwh": 500.0, "battery_kw": 1000.0, "cap_kwh": 50.0, "cap_kw": 7000.0}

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
        if len(self.events) > 400:
            self.events = {k: 1 for k in self.events if k[1] > t - 180.0}

        if self.target is None:
            self.target = fac
            self.slow = fac
        a_slow = 1.0 - math.exp(-dt / 12.0)
        self.slow += (fac - self.slow) * a_slow

        TRAIN = 11.116e6
        vmax = 0.0165 * nameplate
        next_up = None
        prev_down_of_up = None
        for (kind, te) in self.events:
            if kind in ("job_start", "pause_end") and te >= t - 0.001:
                if next_up is None or te < next_up:
                    next_up = te
        if next_up is not None:
            for (kind, te) in self.events:
                if kind in ("job_end", "pause_start") and te <= next_up + 0.001:
                    if prev_down_of_up is None or te > prev_down_of_up:
                        prev_down_of_up = te

        D = self.slow
        in_pause = (next_up is not None and prev_down_of_up is not None
                    and prev_down_of_up <= t <= next_up and fac < 10.0e6)
        if in_pause:
            # Triangular V-dip: descend from TRAIN at vmax for first half
            # of the pause, ascend back, arriving at TRAIN at pause_end.
            elapsed = t - prev_down_of_up
            remain = next_up - t
            depth = vmax * (elapsed if elapsed < remain else remain)
            D = TRAIN - depth
        elif next_up is not None:
            dist = TRAIN - self.target
            if dist > 0.0:
                if next_up - t <= dist / vmax + 1.0:
                    D = TRAIN
            else:
                D = TRAIN

        amax = vmax / 1.5
        des_vel = _clamp((D - self.target) / 1.0, -vmax, vmax)
        dv = _clamp(des_vel - self.vel, -amax * dt, amax * dt)
        self.vel += dv
        self.target += self.vel * dt

        cap_frac = (cap_soc / cap_kwh) if cap_kwh > 0 else 0.5
        batt_frac = (batt_soc / batt_kwh) if batt_kwh > 0 else 0.5

        err_w = 0.0
        if batt_kwh > 0:
            err_w += (batt_soc - 0.5 * batt_kwh) * 3000.0
        if cap_kwh > 0:
            err_w += (cap_soc - 0.5 * cap_kwh) * 3000.0
        des_rec = _clamp(err_w, -4.0e5, 4.0e5)
        dr = _clamp(des_rec - self.rec, -5.0e4 * dt, 5.0e4 * dt)
        self.rec += dr

        desired_grid = self.target - self.rec
        S = fac - desired_grid
        burner_max = max(0.0, gpu_max - gpu)
        burner = 0.0
        cap = 0.0
        batt = 0.0

        cap_dis_f = _clamp((cap_frac - 0.04) / 0.30, 0.0, 1.0)
        cap_chg_f = _clamp((0.96 - cap_frac) / 0.30, 0.0, 1.0)
        batt_dis_f = _clamp((batt_frac - 0.04) / 0.30, 0.0, 1.0)
        batt_chg_f = _clamp((0.96 - batt_frac) / 0.30, 0.0, 1.0)

        if S >= 0.0:
            a_b = 1.0 - math.exp(-dt / 2.0)
            self.b_lp += (S - self.b_lp) * a_b
            batt = _clamp(self.b_lp, 0.0, batt_max * batt_dis_f)
            cap = S - batt
            if cap > cap_max * cap_dis_f:
                cap = cap_max * cap_dis_f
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
            charge_batt = min(neg, batt_max * batt_chg_f)
            rem = neg - charge_batt
            charge_cap = min(rem, cap_max * cap_chg_f)
            rem -= charge_cap
            burner = rem
            if burner > burner_max:
                extra = burner - burner_max
                burner = burner_max
                add_c = min(extra, cap_max - charge_cap)
                charge_cap += add_c
                extra -= add_c
                add_b = min(extra, batt_max - charge_batt)
                charge_batt += add_b
            cap = -charge_cap
            batt = -charge_batt

        burner = _clamp(burner, 0.0, burner_max)
        cap = _clamp(cap, -cap_max, cap_max)
        batt = _clamp(batt, -batt_max, batt_max)
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
