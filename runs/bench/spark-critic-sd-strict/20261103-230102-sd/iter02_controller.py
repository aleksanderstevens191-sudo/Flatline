import math
DESIGN = {"battery_kwh": 800.0, "battery_kw": 1600.0, "cap_kwh": 40.0, "cap_kw": 7000.0}
class Controller:
    def __init__(self):
        self.grid_tgt = None
        self.high_est = 11.116e6
        self.low_est = 4.28e6
        self.active_t = None
        self.active_ant = None
        self.active_start = None
        self.Tpre = 70.0
        self.Tpost = 70.0
        self.slew = 80000.0
    def step(self, obs):
        t = obs["t"]
        dt = obs["dt"] if obs["dt"] and obs["dt"]>0 else 0.02
        fac = obs["facility_w"]
        b_soc = obs["battery_soc_kwh"]
        c_soc = obs["cap_soc_kwh"]
        des = obs["design"]
        b_kwh = des.get("battery_kwh", 800.0) or 800.0
        b_kw = des.get("battery_kw", 1600.0) or 1600.0
        c_kwh = des.get("cap_kwh", 40.0) or 40.0
        c_kw = des.get("cap_kw", 7000.0) or 7000.0
        if self.grid_tgt is None:
            self.grid_tgt = fac
        # update level estimates only when settled (not in active window)
        in_active = self.active_t is not None
        if not in_active:
            if fac > 9.0e6:
                a = dt/60.0
                if a>1: a=1
                self.high_est += (fac - self.high_est)*a
            elif fac < 6.0e6:
                a = dt/60.0
                if a>1: a=1
                self.low_est += (fac - self.low_est)*a
        # clamp estimates
        if self.high_est < 10.0e6: self.high_est = 10.0e6
        if self.high_est > 12.5e6: self.high_est = 12.5e6
        if self.low_est < 3.0e6: self.low_est = 3.0e6
        if self.low_est > 6.0e6: self.low_est = 6.0e6
        # expire active
        if self.active_t is not None and t > self.active_t + self.Tpost + 1e-9:
            self.active_t = None
            self.active_ant = None
            self.active_start = None
        # find nearest future event
        nxt_t = None; nxt_kind = None
        for e in obs.get("events", []):
            try:
                et = e.get("t", None)
            except Exception:
                continue
            if et is None: continue
            if et > t:
                if nxt_t is None or et < nxt_t:
                    nxt_t = et; nxt_kind = e.get("kind","")
        # start active if within Tpre
        if self.active_t is None and nxt_t is not None:
            if 0 <= (nxt_t - t) <= self.Tpre:
                k = nxt_kind or ""
                if k in ("job_start","pause_end"):
                    ant = self.high_est
                elif k in ("job_end","pause_start"):
                    ant = self.low_est
                else:
                    ant = self.low_est if fac > 7.5e6 else self.high_est
                self.active_t = nxt_t
                self.active_ant = float(ant)
                self.active_start = float(self.grid_tgt)
        # compute desired grid target
        if self.active_t is not None:
            t0 = self.active_t - self.Tpre
            t1 = self.active_t + self.Tpost
            frac = (t - t0) / (t1 - t0) if t1>t0 else 1.0
            if frac < 0: frac = 0
            if frac > 1: frac = 1
            desired = self.active_start + (self.active_ant - self.active_start)*frac
            delta = desired - self.grid_tgt
            md = self.slew*dt
            if delta > md: delta = md
            elif delta < -md: delta = -md
            self.grid_tgt += delta
        else:
            # hold with SoC-driven slow drift (also catches unannounced steps)
            tot = b_kwh + c_kwh
            stored = b_soc + c_soc
            dev = (stored - 0.5*tot)/tot if tot>0 else 0.0  # -0.5..0.5
            # velocity proportional to dev, max = slew
            vel = -dev*2.0*self.slew  # dev=0.5 -> -slew
            # deadband tiny to keep perfectly flat when balanced
            if abs(dev) < 0.005:
                vel = 0.0
            stepv = vel*dt
            md = self.slew*dt
            if stepv > md: stepv = md
            elif stepv < -md: stepv = -md
            self.grid_tgt += stepv
        S = fac - self.grid_tgt  # >0 need discharge
        # power limits with SoC taper reserve
        # dischargeable power approx from soc
        # leave small reserve to avoid hard empty
        b_dis_lim = b_kw
        b_chg_lim = b_kw
        c_dis_lim = c_kw
        c_chg_lim = c_kw
        # taper near empty/full (within 5% of capacity scale to power)
        # battery: taper over 20 kWh band
        b_frac = b_soc/b_kwh if b_kwh>0 else 0.5
        c_frac = c_soc/c_kwh if c_kwh>0 else 0.5
        if b_frac < 0.05:
            f = b_frac/0.05 if b_frac>0 else 0.0
            b_dis_lim = b_kw*f
        if b_frac > 0.95:
            f = (1.0-b_frac)/0.05 if b_frac<1 else 0.0
            b_chg_lim = b_kw*f
        if c_frac < 0.10:
            f = c_frac/0.10 if c_frac>0 else 0.0
            c_dis_lim = c_kw*f
        if c_frac > 0.90:
            f = (1.0-c_frac)/0.10 if c_frac<1 else 0.0
            c_chg_lim = c_kw*f
        batt_w = 0.0
        cap_w = 0.0
        rem = S
        # balanced allocation: prefer higher-soc store for discharge, lower for charge
        if rem >= 0:
            # discharge
            # order
            if b_frac + 0.03 < c_frac:
                first = "cap"
            else:
                first = "bat"
            if first == "bat":
                batt_w = rem if rem < b_dis_lim else b_dis_lim
                rem -= batt_w
                cap_w = rem if rem < c_dis_lim else c_dis_lim
                rem -= cap_w
            else:
                cap_w = rem if rem < c_dis_lim else c_dis_lim
                rem -= cap_w
                batt_w = rem if rem < b_dis_lim else b_dis_lim
                rem -= batt_w
        else:
            need = -rem
            if b_frac > c_frac + 0.03:
                first = "cap"  # battery fuller, charge cap first
            else:
                first = "bat"
            if first == "bat":
                ch = need if need < b_chg_lim else b_chg_lim
                batt_w = -ch
                need -= ch
                ch2 = need if need < c_chg_lim else c_chg_lim
                cap_w = -ch2
                need -= ch2
                rem = -need  # negative leftover magnitude
            else:
                ch = need if need < c_chg_lim else c_chg_lim
                cap_w = -ch
                need -= ch
                ch2 = need if need < b_chg_lim else b_chg_lim
                batt_w = -ch2
                need -= ch2
                rem = -need
        burner = 0.0
        if rem < 0:
            # still need to absorb -rem: burn it
            burner = -rem
            rem = 0.0
        # if rem>0: cannot meet discharge, grid will rise; burner stays 0
        return {"burner_w": float(burner), "battery_w": float(batt_w), "cap_w": float(cap_w)}
