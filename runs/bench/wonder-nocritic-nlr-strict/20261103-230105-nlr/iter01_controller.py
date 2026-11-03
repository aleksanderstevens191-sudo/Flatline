import math

DESIGN = {"battery_kwh": 800, "battery_kw": 1600, "cap_kwh": 8, "cap_kw": 4000}

class Controller:
    def __init__(self):
        self.init = False
        self.g = 0.0
        self.f_lp = 0.0
        self.b_f = 0.0
        self.train_est = None
        self.low_est = None
        self.active = None  # dict kind, start, end, g0, g1
        self.seen_active_start = None

    def step(self, obs):
        t = float(obs.get("t", 0.0)); dt = float(obs.get("dt", 0.02))
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"]); gpu = float(obs["gpu_w"])
        gpu_max = float(obs["gpu_max_w"]); nameplate = float(obs.get("nameplate_w", 13.763e6))
        b_soc = float(obs.get("battery_soc_kwh", 0.0)); c_soc = float(obs.get("cap_soc_kwh", 0.0))
        b_kwh = float(DESIGN["battery_kwh"]); c_kwh = float(DESIGN["cap_kwh"])
        b_kw = float(DESIGN["battery_kw"])*1000.0; c_kw = float(DESIGN["cap_kw"])*1000.0

        if not self.init:
            self.init = True
            self.g = fac; self.f_lp = fac; self.b_f = 0.0
            self.low_est = fac
            if fac > 9.0e6: self.train_est = fac

        # learned levels
        if fac > 9.0e6:
            self.train_est = fac if self.train_est is None else (0.999*self.train_est + 0.001*fac)
        elif fac < 5.5e6:
            self.low_est = fac if self.low_est is None else (0.999*self.low_est + 0.001*fac)

        # slow facility estimate, tau=90 s
        a_lp = dt/(90.0+dt)
        self.f_lp += (fac - self.f_lp)*a_lp

        # ---- event-aware target ----
        events = obs.get("events") or []
        # start a transition if within window of an event
        if self.active is None:
            for ev in events:
                try:
                    te = float(ev.get("t", 1e18)); kind = ev.get("kind","")
                except Exception:
                    continue
                start = te - 90.0; end = te + 90.0
                if start <= t < end:
                    if kind in ("job_start","pause_end"):
                        g1 = self.train_est if self.train_est else 0.898*nameplate
                    elif kind in ("job_end","pause_start"):
                        g1 = self.low_est if self.low_est else 0.30*nameplate
                    else:
                        g1 = self.f_lp
                    self.active = {"kind":kind, "start":start, "end":end, "g0":self.g, "g1":float(g1)}
                    break
        if self.active is not None:
            ac = self.active
            if t >= ac["end"]:
                self.active = None
                # fall through to lowpass target
                soc_corr = (b_soc - 0.5*b_kwh)*4000.0
                if soc_corr > 800e3: soc_corr = 800e3
                if soc_corr < -800e3: soc_corr = -800e3
                g_des = self.f_lp - soc_corr
                # move g smoothly toward g_des (first-order, tau 20 in this mode gives continuity)
                self.g += (g_des - self.g)*(dt/(20.0+dt))
            else:
                p = (t - ac["start"])/(ac["end"]-ac["start"])
                if p < 0: p = 0.0
                if p > 1: p = 1.0
                s = 0.5 - 0.5*math.cos(math.pi*p)  # raised cosine
                self.g = ac["g0"] + (ac["g1"]-ac["g0"])*s
        else:
            soc_corr = (b_soc - 0.5*b_kwh)*4000.0
            if soc_corr > 800e3: soc_corr = 800e3
            if soc_corr < -800e3: soc_corr = -800e3
            g_des = self.f_lp - soc_corr
            self.g += (g_des - self.g)*(dt/(20.0+dt))

        # ---- actuator allocation ----
        C = fac - self.g  # needed battery+cap-burner
        # battery takes low-passed part (tau 6 s)
        self.b_f += (C - self.b_f)*(dt/(6.0+dt))
        # supercap SOC recentering via battery (offset by cap, net unchanged)
        c_re = (c_soc - 0.5*c_kwh)*150000.0
        if c_re > 600e3: c_re = 600e3
        if c_re < -600e3: c_re = -600e3
        b_cmd = self.b_f + c_re
        # battery limits / SOC guard
        if b_cmd > b_kw: b_cmd = b_kw
        if b_cmd < -b_kw: b_cmd = -b_kw
        if b_soc <= 0.01*b_kwh and b_cmd > 0: b_cmd = 0.0
        if b_soc >= 0.99*b_kwh and b_cmd < 0: b_cmd = 0.0

        cap_cmd = C - b_cmd
        if cap_cmd > c_kw: cap_cmd = c_kw
        if cap_cmd < -c_kw: cap_cmd = -c_kw
        if c_soc <= 0.01*c_kwh and cap_cmd > 0: cap_cmd = 0.0
        if c_soc >= 0.99*c_kwh and cap_cmd < 0: cap_cmd = 0.0

        resid = C - b_cmd - cap_cmd  # <0: need absorption -> burner
        burner = 0.0
        if resid < 0:
            burner = -resid
            bmax = gpu_max - gpu
            if bmax < 0: bmax = 0.0
            if burner > bmax: burner = bmax
        return {"burner_w": float(burner), "battery_w": float(b_cmd), "cap_w": float(cap_cmd)}
