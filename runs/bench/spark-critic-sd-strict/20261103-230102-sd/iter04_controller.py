import math
DESIGN = {"battery_kwh": 2000.0, "battery_kw": 4000.0, "cap_kwh": 30.0, "cap_kw": 8000.0}
class Controller:
    def __init__(self):
        self.tgt = None
    def step(self, obs):
        t = obs["t"]
        dt = obs["dt"]
        if dt is None or dt <= 0:
            dt = 0.02
        fac = float(obs["facility_w"])
        bsoc = float(obs["battery_soc_kwh"])
        csoc = float(obs["cap_soc_kwh"])
        d = obs["design"]
        try:
            bkwh = float(d.get("battery_kwh", 2000.0))
            bkw = float(d.get("battery_kw", 4000.0))
            ckwh = float(d.get("cap_kwh", 30.0))
            ckw = float(d.get("cap_kw", 8000.0))
        except Exception:
            bkwh, bkw, ckwh, ckw = 2000.0, 4000.0, 30.0, 8000.0
        if bkwh <= 0: bkwh = 2000.0
        if ckwh <= 0: ckwh = 30.0
        bW = bkw * 1000.0
        cW = ckw * 1000.0
        if self.tgt is None:
            self.tgt = fac
        tot = bkwh + ckwh
        stored = bsoc + csoc
        err = (stored - 0.5 * tot) / tot if tot > 0 else 0.0
        vel = -err * 100000.0
        if vel > 50000.0: vel = 50000.0
        elif vel < -50000.0: vel = -50000.0
        # deadband to stay flat when balanced (kills band RMS)
        if abs(err) < 0.01:
            vel = 0.0
        self.tgt += vel * dt
        if self.tgt < 3.0e6: self.tgt = 3.0e6
        elif self.tgt > 13.0e6: self.tgt = 13.0e6
        S = fac - self.tgt
        # limits in watts with taper near empty/full
        if bsoc <= 0.0: bdis = 0.0
        elif bsoc < 5.0: bdis = bW * (bsoc / 5.0)
        else: bdis = bW
        bh = bkwh - bsoc
        if bh <= 0.0: bchg = 0.0
        elif bh < 5.0: bchg = bW * (bh / 5.0)
        else: bchg = bW
        if csoc <= 0.0: cdis = 0.0
        elif csoc < 1.0: cdis = cW * (csoc / 1.0)
        else: cdis = cW
        ch = ckwh - csoc
        if ch <= 0.0: cchg = 0.0
        elif ch < 1.0: cchg = cW * (ch / 1.0)
        else: cchg = cW
        batt = 0.0; cap = 0.0; burner = 0.0
        if S >= 0.0:
            b = S if S < bdis else bdis
            batt = b
            r = S - b
            c = r if r < cdis else cdis
            cap = c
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
