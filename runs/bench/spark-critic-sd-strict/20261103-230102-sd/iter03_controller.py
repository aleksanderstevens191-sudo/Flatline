import math
DESIGN = {"battery_kwh": 2000.0, "battery_kw": 4000.0, "cap_kwh": 20.0, "cap_kw": 8000.0}
class Controller:
    def __init__(self):
        self.tgt = None
    def step(self, obs):
        t = obs["t"]
        dt = obs["dt"]
        if dt is None or dt <= 0:
            dt = 0.02
        fac = obs["facility_w"]
        bsoc = obs["battery_soc_kwh"]
        csoc = obs["cap_soc_kwh"]
        d = obs["design"]
        try:
            bkwh = float(d.get("battery_kwh", 2000.0))
            bkw = float(d.get("battery_kw", 4000.0))
            ckwh = float(d.get("cap_kwh", 20.0))
            ckw = float(d.get("cap_kw", 8000.0))
        except Exception:
            bkwh, bkw, ckwh, ckw = 2000.0, 4000.0, 20.0, 8000.0
        if bkwh <= 0: bkwh = 2000.0
        if ckwh <= 0: ckwh = 20.0
        if self.tgt is None:
            self.tgt = float(fac)
        # combined SoC error -> slow drift of grid target (energy neutral)
        tot = bkwh + ckwh
        stored = bsoc + csoc
        half = 0.5 * tot
        err = (stored - half) / tot  # -0.5..0.5
        # drift velocity: soc high -> lower target, soc low -> raise target
        # max ~50 kW/s (well under 137 kW/s ramp limit, below band)
        vel = -err * 100000.0
        if vel > 50000.0: vel = 50000.0
        if vel < -50000.0: vel = -50000.0
        self.tgt += vel * dt
        # keep in sane bounds
        if self.tgt < 3.0e6: self.tgt = 3.0e6
        if self.tgt > 13.0e6: self.tgt = 13.0e6
        S = float(fac) - self.tgt  # >0 need discharge
        # available powers with small taper near empty/full
        # battery
        if bsoc <= 0.0:
            bdis = 0.0
        elif bsoc < 2.0:
            bdis = bkw * (bsoc / 2.0)
        else:
            bdis = bkw
        bhead = bkwh - bsoc
        if bhead <= 0.0:
            bchg = 0.0
        elif bhead < 2.0:
            bchg = bkw * (bhead / 2.0)
        else:
            bchg = bkw
        # cap
        if csoc <= 0.0:
            cdis = 0.0
        elif csoc < 0.5:
            cdis = ckw * (csoc / 0.5)
        else:
            cdis = ckw
        chead = ckwh - csoc
        if chead <= 0.0:
            cchg = 0.0
        elif chead < 0.5:
            cchg = ckw * (chead / 0.5)
        else:
            cchg = ckw
        batt = 0.0
        cap = 0.0
        burner = 0.0
        if S >= 0.0:
            # discharge: battery first, cap covers peak
            b = S if S < bdis else bdis
            batt = b
            r = S - b
            c = r if r < cdis else cdis
            cap = c
            # leftover r-c -> grid rises (can't help with burner)
        else:
            need = -S
            b = need if need < bchg else bchg
            batt = -b
            need -= b
            c = need if need < cchg else cchg
            cap = -c
            need -= c
            if need > 0.0:
                burner = need
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
