import math
DESIGN = {"battery_kwh": 1200.0, "battery_kw": 2400.0, "cap_kwh": 25.0, "cap_kw": 8000.0}
class Controller:
    def __init__(self):
        self.ema = None
        self.tgt = None
        self.TAU = 80.0
        self.SLEW = 60000.0
    def step(self, obs):
        t = float(obs["t"])
        dt = obs["dt"]
        if dt is None or dt <= 0:
            dt = 0.02
        else:
            dt = float(dt)
        fac = float(obs["facility_w"])
        bsoc = float(obs["battery_soc_kwh"])
        csoc = float(obs["cap_soc_kwh"])
        d = obs["design"]
        try:
            bkwh = float(d.get("battery_kwh", 1200.0)); bkw = float(d.get("battery_kw", 2400.0))
            ckwh = float(d.get("cap_kwh", 25.0)); ckw = float(d.get("cap_kw", 8000.0))
        except Exception:
            bkwh, bkw, ckwh, ckw = 1200.0, 2400.0, 25.0, 8000.0
        if bkwh <= 0: bkwh = 1200.0
        if ckwh <= 0: ckwh = 25.0
        bW = bkw * 1000.0; cW = ckw * 1000.0
        if self.ema is None:
            self.ema = fac
            self.tgt = fac
        # slow EMA of facility (mean tracker, filters 0.117Hz + chopping)
        a = dt / self.TAU
        if a > 1.0: a = 1.0
        self.ema += (fac - self.ema) * a
        # SoC correction: shift target to rebalance (slow)
        tot = bkwh + ckwh
        stored = bsoc + csoc
        err = (stored - 0.5 * tot) / tot if tot > 0 else 0.0  # + means too full
        # correction offset (W): full -> lower target by up to 1MW
        corr = -err * 2000000.0
        if corr > 1000000.0: corr = 1000000.0
        elif corr < -1000000.0: corr = -1000000.0
        # deadband to stay flat
        if abs(err) < 0.02:
            corr = 0.0
        desired = self.ema + corr
        if desired < 3.0e6: desired = 3.0e6
        elif desired > 13.0e6: desired = 13.0e6
        delta = desired - self.tgt
        md = self.SLEW * dt
        if delta > md: delta = md
        elif delta < -md: delta = -md
        self.tgt += delta
        S = fac - self.tgt
        # limits with taper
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
        chh = ckwh - csoc
        if chh <= 0.0: cchg = 0.0
        elif chh < 1.0: cchg = cW * (chh / 1.0)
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
