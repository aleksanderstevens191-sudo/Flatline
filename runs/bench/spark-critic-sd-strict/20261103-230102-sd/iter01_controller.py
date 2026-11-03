import math
DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 40.0, "cap_kw": 6000.0}
class Controller:
    def __init__(self):
        self.ema = None
        self.grid_tgt = None
        self.high_est = 11.116e6
        self.low_est = 4.272e6
        self.active_t = None
        self.active_ant = None
        self.active_start = None
        self.Tpre = 40.0
        self.Tpost = 40.0
        self.tau = 40.0
        self.slew_max = 90000.0
    def step(self, obs):
        t = obs["t"]; dt = obs["dt"] if obs["dt"]>0 else 0.02
        fac = obs["facility_w"]
        cap_soc = obs["cap_soc_kwh"]
        cap_kwh = obs["design"]["cap_kwh"] if obs["design"]["cap_kwh"]>0 else 40.0
        cap_kw = obs["design"]["cap_kw"] if obs["design"]["cap_kw"]>0 else 6000.0
        if self.ema is None:
            self.ema = fac
            self.grid_tgt = fac
        # adapt level estimates slowly
        if fac > 9.0e6:
            self.high_est += (fac - self.high_est) * (dt/30.0)
        elif fac < 6.0e6:
            self.low_est += (fac - self.low_est) * (dt/30.0)
        # clamp estimates to sane range
        if self.high_est < 10.0e6: self.high_est = 10.0e6
        if self.high_est > 12.5e6: self.high_est = 12.5e6
        if self.low_est < 3.0e6: self.low_est = 3.0e6
        if self.low_est > 6.0e6: self.low_est = 6.0e6
        # slow EMA of facility
        alpha = dt / self.tau
        if alpha > 1.0: alpha = 1.0
        self.ema += (fac - self.ema) * alpha
        # find next future event
        evs = obs.get("events", [])
        nxt_t = None; nxt_kind = None
        for e in evs:
            et = e.get("t", None)
            if et is None: continue
            if et > t:
                if nxt_t is None or et < nxt_t:
                    nxt_t = et; nxt_kind = e.get("kind","")
        # clear active if past post window
        if self.active_t is not None:
            if t > self.active_t + self.Tpost + 1e-9:
                self.active_t = None; self.active_ant = None; self.active_start = None
        # start active if approaching event
        if self.active_t is None and nxt_t is not None:
            tto = nxt_t - t
            if 0 <= tto <= self.Tpre:
                k = nxt_kind or ""
                if k in ("job_start","pause_end"):
                    ant = self.high_est
                elif k in ("job_end","pause_start"):
                    ant = self.low_est
                else:
                    # unknown: guess by current level
                    ant = self.low_est if fac > 7.5e6 else self.high_est
                self.active_t = nxt_t
                self.active_ant = ant
                self.active_start = self.grid_tgt
        if self.active_t is not None:
            frac = (self.Tpre - (self.active_t - t)) / (self.Tpre + self.Tpost)
            if frac < 0.0: frac = 0.0
            if frac > 1.0: frac = 1.0
            desired = self.active_start + (self.active_ant - self.active_start) * frac
        else:
            # hold EMA plus slow SoC centering (very slow, low freq only)
            soc_target = 0.5 * cap_kwh
            err = (cap_soc - soc_target) / cap_kwh  # -0.5..0.5
            # gentle pull: 400 kW per unit => max ~200kW offset
            desired = self.ema - err * 400000.0
        # slew limit toward desired
        delta = desired - self.grid_tgt
        md = self.slew_max * dt
        if delta > md: delta = md
        elif delta < -md: delta = -md
        self.grid_tgt += delta
        # storage to achieve grid_tgt
        imbalance = fac - self.grid_tgt  # >0 need discharge
        burner = 0.0
        cap_w = 0.0
        if imbalance >= 0:
            # discharge, limited by power and soc
            # keep small reserve
            avail_e = max(0.0, cap_soc * 3600.0 / max(dt,1e-6) * 0.9)
            lim = cap_kw
            # if soc very low, taper
            if cap_soc < 1.0:
                lim = cap_kw * max(0.0, cap_soc / 1.0)
            cap_w = imbalance
            if cap_w > lim: cap_w = lim
            # if cap cannot meet, grid will rise above target (unavoidable, burner can't help)
            # leave burner 0
        else:
            need = -imbalance
            # max charge power, taper if nearly full
            lim = cap_kw
            headroom = cap_kwh - cap_soc
            if headroom < 1.0 and headroom > 0:
                lim = cap_kw * max(0.0, headroom / 1.0)
            elif headroom <= 0:
                lim = 0.0
            ch = need
            if ch > lim: ch = lim
            cap_w = -ch
            rem = need - ch
            if rem > 0:
                burner = rem  # burn what cap can't absorb
                # burner limited by gpu headroom; plant will clip, adjust cap? keep as is
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_w)}
