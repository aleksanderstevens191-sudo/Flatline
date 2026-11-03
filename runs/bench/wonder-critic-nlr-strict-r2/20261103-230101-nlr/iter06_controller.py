import math

DESIGN = {"battery_kwh": 1200.0, "battery_kw": 3000.0, "cap_kwh": 50.0, "cap_kw": 9000.0}

PRED = {
    "job_start": 12.36e6,
    "pause_end": 12.36e6,
    "job_end": 3.598e6,
    "pause_start": 4.367e6,
}

class Controller:
    def __init__(self):
        self.init = False
        self.G = 0.0
        self.ma_n = 536
        self.ma_buf = []
        self.ma_idx = 0
        self.ma_sum = 0.0
        self.f1 = 0.0; self.f2 = 0.0
        self.batt_lp = 0.0
        self.known_future = set()
        self.plan = None

    def _clamp(self, x, lo, hi):
        return lo if x < lo else (hi if x > hi else x)

    def step(self, obs):
        F = float(obs["facility_w"]); gpu = float(obs["gpu_w"])
        gpu_max = float(obs["gpu_max_w"]); nameplate = float(obs["nameplate_w"])
        t = float(obs["t"]); dt = float(obs.get("dt") or 0.02)
        if dt <= 0 or dt > 0.1: dt = 0.02
        design = obs.get("design") or DESIGN
        b_kwh = float(design.get("battery_kwh", 0.0)); b_kw = float(design.get("battery_kw", 0.0))*1000.0
        c_kwh = float(design.get("cap_kwh", 0.0)); c_kw = float(design.get("cap_kw", 0.0))*1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5*c_kwh))

        events = obs.get("events") or []
        cur_keys = set(); next_ev = None
        for e in events:
            try: k = (e.get("kind"), float(e.get("t", 0.0)))
            except Exception: continue
            cur_keys.add(k)
            if k[0] in PRED and k[1] > t:
                if next_ev is None or k[1] < next_ev[1]: next_ev = (k[0], k[1])

        if not self.init:
            self.init = True; self.G = F
            self.ma_n = max(10, int(round(10.73/dt)))
            self.ma_buf = [F]*self.ma_n; self.ma_idx = 0; self.ma_sum = F*self.ma_n
            self.f1 = F; self.f2 = F; self.batt_lp = 0.0
            self.known_future = set([k for k in cur_keys if k[1] > t])
            return {"burner_w": 0.0, "battery_w": 0.0, "cap_w": 0.0}

        just_happened = any(k[1] <= t for k in self.known_future)
        self.known_future = set([k for k in cur_keys if k[1] > t])
        if just_happened:
            self.f1 = F; self.f2 = F
            self.ma_buf = [F]*self.ma_n; self.ma_sum = F*self.ma_n; self.ma_idx = 0

        old = self.ma_buf[self.ma_idx]
        self.ma_buf[self.ma_idx] = F; self.ma_sum += F - old
        self.ma_idx += 1
        if self.ma_idx >= self.ma_n: self.ma_idx = 0
        ma = self.ma_sum / self.ma_n
        a = dt/(12.0+dt)
        self.f1 += a*(ma-self.f1); self.f2 += a*(self.f1-self.f2)
        G_des = self.f2
        if b_kwh > 1.0:
            b_err = self._clamp((b_soc-0.5*b_kwh)/(0.5*b_kwh), -1.0, 1.0)
            G_des -= b_err*300e3

        vpeak = 0.0070*nameplate

        # ---- plan creation for next announced event ----
        if next_ev is not None:
            kind, te = next_ev
            if self.plan is None or self.plan["te"] != te or self.plan["kind"] != kind:
                # do not preempt an active (already started) plan
                active = self.plan is not None and t >= self.plan["t_start"] and t <= self.plan["t_end"]
                if not active:
                    pred = PRED[kind]
                    dist = abs(pred - self.G)
                    T = 1.5*dist/max(vpeak, 1.0)
                    if T < 20.0: T = 20.0
                    self.plan = {"kind": kind, "te": te, "pred": pred,
                                 "t_start": te-0.5*T, "t_end": te+0.5*T, "T": T,
                                 "g_start": None}
        event_mode = False
        if self.plan is not None:
            p = self.plan
            if t >= p["t_start"] and t <= p["t_end"]:
                event_mode = True
                if p["g_start"] is None: p["g_start"] = self.G
                u = (t-p["t_start"])/p["T"]
                u = self._clamp(u, 0.0, 1.0)
                s = u*u*(3.0-2.0*u)
                self.G = p["g_start"] + (p["pred"]-p["g_start"])*s
            elif t > p["t_end"]:
                self.plan = None
        if not event_mode:
            rate = 0.0070*nameplate
            self.G += self._clamp(G_des-self.G, -rate*dt, rate*dt)

        G = self.G
        S = F - G

        def clamp_store(des, kw_w, soc, kwh):
            x = self._clamp(des, -kw_w, kw_w)
            if kwh <= 0: return 0.0
            if soc <= 0.003*kwh and x > 0: x = 0.0
            if soc >= 0.997*kwh and x < 0: x = 0.0
            return x

        if event_mode:
            ab = dt/(3.0+dt)
            self.batt_lp += ab*(S-self.batt_lp)
            batt_w = clamp_store(self.batt_lp, b_kw, b_soc, b_kwh)
            if abs(batt_w) < abs(self.batt_lp): self.batt_lp = batt_w
        else:
            ab = dt/(10.0+dt)
            self.batt_lp += ab*(S-self.batt_lp)
            batt_des = self.batt_lp
            if c_kwh > 1.0:
                batt_des -= self._clamp((c_soc-0.5*c_kwh)*120e3, -1200e3, 1200e3)
            batt_w = clamp_store(batt_des, b_kw, b_soc, b_kwh)
            if (self.batt_lp-batt_w)*self.batt_lp > 0 and abs(batt_w) < abs(self.batt_lp):
                self.batt_lp = batt_w

        cap_w = clamp_store(S - batt_w, c_kw, c_soc, c_kwh)

        burner = 0.0
        grid_wo = F - batt_w - cap_w
        if grid_wo < G - 1.0:
            burner = max(0.0, min(G-grid_wo, max(0.0, gpu_max-gpu)))
        return {"burner_w": float(burner), "battery_w": float(batt_w), "cap_w": float(cap_w)}
