import math
DESIGN = {"battery_kwh": 1500.0, "battery_kw": 3000.0, "cap_kwh": 30.0, "cap_kw": 8000.0}
class Controller:
    def __init__(self):
        self.tgt = None
        self.prev_fac = None
        self.last_cross_t = -1e9
        self.high_est = 11.116e6
        self.low_est = 4.28e6
        self.SLEW = 60000.0
        self.DRIFT = 30000.0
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
            bkwh = float(d.get("battery_kwh", 1500.0)); bkw = float(d.get("battery_kw", 3000.0))
            ckwh = float(d.get("cap_kwh", 30.0)); ckw = float(d.get("cap_kw", 8000.0))
        except Exception:
            bkwh, bkw, ckwh, ckw = 1500.0, 3000.0, 30.0, 8000.0
        if bkwh <= 0: bkwh = 1500.0
        if ckwh <= 0: ckwh = 30.0
        bW = bkw * 1000.0; cW = ckw * 1000.0
        if self.tgt is None:
            self.tgt = fac
            self.prev_fac = fac
        mid = 7.5e6
        # crossing detect
        if (self.prev_fac > mid) != (fac > mid):
            self.last_cross_t = t
        self.prev_fac = fac
        choppy = (t - self.last_cross_t) < 60.0
        # adapt level estimates when calm
        if not choppy:
            if fac > 9.0e6:
                a = dt / 120.0
                if a > 1: a = 1
                self.high_est += (fac - self.high_est) * a
            elif fac < 6.0e6:
                a = dt / 120.0
                if a > 1: a = 1
                self.low_est += (fac - self.low_est) * a
        # next event
        nxt_t = None; nxt_kind = None
        try:
            evs = obs.get("events", [])
        except Exception:
            evs = []
        for e in evs:
            try:
                et = e.get("t", None)
            except Exception:
                continue
            if et is None: continue
            et = float(et)
            if et > t:
                if nxt_t is None or et < nxt_t:
                    nxt_t = et; nxt_kind = e.get("kind", "")
        vel = 0.0
        if not choppy and nxt_t is not None and (nxt_t - t) <= 90.0:
            k = nxt_kind or ""
            if k in ("job_start", "pause_end"):
                ant = self.high_est
            elif k in ("job_end", "pause_start"):
                ant = self.low_est
            else:
                ant = self.low_est if fac > mid else self.high_est
            tto = nxt_t - t
            if tto < 1.0: tto = 1.0
            need = (ant - self.tgt) / tto
            if need > self.SLEW: need = self.SLEW
            elif need < -self.SLEW: need = -self.SLEW
            vel = need
        else:
            # SoC balancing drift only
            tot = bkwh + ckwh
            stored = bsoc + csoc
            err = (stored - 0.5 * tot) / tot if tot > 0 else 0.0
            v = -err * 60000.0
            if v > self.DRIFT: v = self.DRIFT
            elif v < -self.DRIFT: v = -self.DRIFT
            if abs(err) < 0.01:
                v = 0.0
            vel = v
        self.tgt += vel * dt
        if self.tgt < 3.0e6: self.tgt = 3.0e6
        elif self.tgt > 13.0e6: self.tgt = 13.0e6
        S = fac - self.tgt
        # power limits w/ taper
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
            # discharge cap first (keep cap empty), then battery
            c = S if S < cdis else cdis
            cap = c
            r = S - c
            b = r if r < bdis else bdis
            batt = b
        else:
            need = -S
            # charge battery first, cap takes overflow
            b = need if need < bchg else bchg
            batt = -b
            need -= b
            c = need if need < cchg else cchg
            cap = -c
            need -= c
            if need > 0.0:
                burner = need
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
