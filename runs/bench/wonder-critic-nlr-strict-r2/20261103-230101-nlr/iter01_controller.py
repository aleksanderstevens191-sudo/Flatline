import math

DESIGN = {"battery_kwh": 600.0, "battery_kw": 1200.0, "cap_kwh": 30.0, "cap_kw": 7000.0}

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
        self.dt = 0.02
        self.ma_n = 536
        self.ma_buf = []
        self.ma_idx = 0
        self.ma_sum = 0.0
        self.f1 = 0.0
        self.f2 = 0.0
        self.batt_lp = 0.0
        self.prev_events = set()
        self.active_event_key = None

    def _clamp(self, x, lo, hi):
        return lo if x < lo else (hi if x > hi else x)

    def step(self, obs):
        F = float(obs["facility_w"])
        gpu = float(obs["gpu_w"])
        gpu_max = float(obs["gpu_max_w"])
        nameplate = float(obs["nameplate_w"])
        t = float(obs["t"])
        dt = float(obs["dt"]) if obs.get("dt") else 0.02
        if dt <= 0 or dt > 0.1:
            dt = 0.02
        self.dt = dt
        design = obs.get("design") or DESIGN
        b_kwh = float(design.get("battery_kwh", 0.0)); b_kw = float(design.get("battery_kw", 0.0))
        c_kwh = float(design.get("cap_kwh", 0.0)); c_kw = float(design.get("cap_kw", 0.0))
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5*c_kwh))

        events = obs.get("events") or []
        # detect events that have just occurred: were future last step, now past
        cur_keys = set()
        next_ev = None
        for e in events:
            try:
                k = (e.get("kind"), float(e.get("t", 0.0)))
            except Exception:
                continue
            cur_keys.add(k)
            if k[0] in PRED and k[1] > t:
                if next_ev is None or k[1] < next_ev[1]:
                    next_ev = (k[0], k[1])
        if not self.init:
            self.init = True
            self.G = F
            self.ma_n = max(10, int(round(10.73/dt)))
            self.ma_buf = [F]*self.ma_n
            self.ma_idx = 0
            self.ma_sum = F*self.ma_n
            self.f1 = F; self.f2 = F; self.batt_lp = 0.0
            self.prev_events = set(cur_keys)
            self.known_future = set([k for k in cur_keys if k[1] > t])
            return {"burner_w": 0.0, "battery_w": 0.0, "cap_w": 0.0}

        # event just happened if a previously-known future event time <= t
        just_happened = False
        for k in list(getattr(self, "known_future", set())):
            if k[1] <= t:
                just_happened = True
        self.known_future = set([k for k in cur_keys if k[1] > t])
        if just_happened:
            # re-centre filter on current grid target (continuity), it will
            # then track the new facility level over the filter time
            self.ma_buf = [self.G]*self.ma_n
            self.ma_sum = self.G*self.ma_n
            self.ma_idx = 0
            self.f1 = self.G; self.f2 = self.G
            self.batt_lp = F - self.G

        # --- facility smoothing: moving average (notch at 0.0932 Hz) + 2x exp ---
        old = self.ma_buf[self.ma_idx]
        self.ma_buf[self.ma_idx] = F
        self.ma_sum += F - old
        self.ma_idx += 1
        if self.ma_idx >= self.ma_n:
            self.ma_idx = 0
        ma = self.ma_sum / self.ma_n
        a = dt/(12.0+dt)
        self.f1 += a*(ma-self.f1)
        self.f2 += a*(self.f1-self.f2)
        G_des = self.f2

        # battery SoC bias: if full, lower grid target (discharge more);
        # if empty, raise it (charge more). Slow, bounded.
        if b_kwh > 1.0:
            b_err = (b_soc - 0.5*b_kwh)/(0.5*b_kwh)  # -1..1
            G_des -= self._clamp(b_err, -1.0, 1.0)*500e3
        if c_kwh > 1.0:
            # mild bias handled mainly by internal transfer below
            pass

        # --- event pre-ramp ---
        rate_pre = 0.0083*nameplate  # ~114 kW/s, under 0.01 limit
        rate_max = 0.0092*nameplate
        pre = False
        if next_ev is not None:
            kind, te = next_ev
            pred = PRED[kind]
            dist = abs(pred - self.G)
            t_start = te - dist/max(rate_pre, 1.0) - 1.0
            if t >= t_start and t < te:
                pre = True
                # move G directly at rate_pre below (override desired)
                step_move = rate_pre*dt
                if self.G < pred:
                    self.G = min(pred, self.G+step_move)
                else:
                    self.G = max(pred, self.G-step_move)
        if not pre:
            # move G toward G_des with rate limit
            move = self._clamp(G_des - self.G, -rate_max*dt, rate_max*dt)
            self.G += move

        G = self.G
        S = F - G  # total storage discharge needed

        # --- split: battery low-pass, cap the rest ---
        ab = dt/(15.0+dt)
        self.batt_lp += ab*(S - self.batt_lp)
        batt_des = self.batt_lp
        cap_des = S - batt_des

        # cap SoC centring via internal transfer cap<->battery (grid-neutral)
        cap_corr = 0.0
        if c_kwh > 1.0:
            c_err_kwh = c_soc - 0.5*c_kwh
            cap_corr = self._clamp(c_err_kwh*80e3, -1200e3, 1200e3)  # W per kWh err
            cap_des += cap_corr
            batt_des -= cap_corr

        # clamp to power and SoC edges
        def clamp_store(des, kw, soc, kwh):
            x = self._clamp(des, -kw, kw)
            if kwh <= 0:
                return 0.0
            if soc <= 0.002*kwh and x > 0:
                x = 0.0
            if soc >= 0.998*kwh and x < 0:
                x = 0.0
            return x
        batt_w = clamp_store(batt_des, b_kw, b_soc, b_kwh)
        cap_w = clamp_store(cap_des, c_kw, c_soc, c_kwh)

        # burner only to hold grid up when charging capacity is exhausted
        burner = 0.0
        grid_wo = F - batt_w - cap_w
        if grid_wo < G - 1.0:
            burner = min(G - grid_wo, max(0.0, gpu_max-gpu))
            burner = max(0.0, burner)

        return {"burner_w": float(burner), "battery_w": float(batt_w), "cap_w": float(cap_w)}
