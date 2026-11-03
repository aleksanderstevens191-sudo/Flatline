import math
DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 60.0, "cap_kw": 8000.0}
class Controller:
    def __init__(self):
        self.G = None
        self.high = 12.36e6
        self.low = 4.20e6
        self.seen_keys = set()
        self.plan = None  # dict t_event,kind,level_from,level_to,t_start,t_end
        self.next_evt = None
        self.Rlim = 90000.0
        self.a_up = 60.0
        self.b_up = 30.0
        self.a_dn = 30.0
        self.b_dn = 60.0
        self.cap_kwh = DESIGN["cap_kwh"]
        self.cap_kw = DESIGN["cap_kw"]
        self.first = True
    def step(self, obs):
        t = obs["t"]
        dt = obs["dt"]
        facility = obs["facility_w"]
        gpu_w = obs["gpu_w"]
        gpu_max_w = obs["gpu_max_w"]
        cap_soc = obs["cap_soc_kwh"]
        evts = obs["events"]
        if self.G is None:
            self.G = float(facility)
        # adapt level estimates (slow EMA, 50Hz)
        if facility > 8.0e6:
            # training
            a = 0.0005
            self.high = (1-a)*self.high + a*facility
        elif facility < 7.0e6:
            a = 0.0005
            self.low = (1-a)*self.low + a*facility
        # find next future event
        nxt = None
        nxt_t = None
        for e in evts:
            et = e["t"]
            if et > t + 1e-9:
                if (nxt_t is None) or (et < nxt_t):
                    nxt_t = et
                    nxt = e
        self.next_evt = nxt
        # (re)create plan when a new future event appears or plan missing
        if nxt is not None:
            key = (nxt["kind"], nxt["t"])
            # if plan for same event exists keep it, else create
            if (self.plan is None) or (self.plan.get("key") != key):
                kind = nxt["kind"]
                up = (kind == "job_start" or kind == "pause_end")
                level_to = self.high if up else self.low
                # level_from: current G snapped to opposite level estimate
                level_from = float(self.G)
                # clamp level_from to reasonable: use current G
                t_event = float(nxt["t"])
                if up:
                    a_dur = self.a_up
                    b_dur = self.b_up
                else:
                    a_dur = self.a_dn
                    b_dur = self.b_dn
                # if little time left, shrink a (start now)
                time_left = t_event - t
                total = a_dur + b_dur
                if time_left < total:
                    # keep b, shrink a to fit (start now)
                    a_dur = max(0.0, time_left - b_dur)
                    # if still doesn't fit (very late), shrink b too
                    if a_dur + b_dur > time_left:
                        b_dur = max(5.0, time_left - a_dur)
                t_start = t_event - a_dur
                t_end = t_event + b_dur
                self.plan = {"key": key, "kind": kind, "up": up,
                             "level_from": level_from, "level_to": float(level_to),
                             "t_start": float(t_start), "t_end": float(t_end),
                             "t_event": float(t_event)}
            else:
                # refresh level_to with latest estimate if far from event? keep stable to avoid jitter:
                # update level_to slowly toward estimate
                kind = self.plan["kind"]
                up = self.plan["up"]
                est = self.high if up else self.low
                # blend only before start
                if t < self.plan["t_start"]:
                    lf = self.plan["level_to"]
                    self.plan["level_to"] = lf*0.999 + est*0.001
        else:
            # no future event: clear plan if past end
            if self.plan is not None:
                # keep plan briefly after end to settle? clear if t beyond end
                if t > self.plan["t_end"]:
                    self.plan = None
        # desired grid from plan or phase level
        if self.plan is not None:
            p = self.plan
            # update level_to a bit if event far? already done
            if t < p["t_start"]:
                Gd_plan = p["level_from"]
                # slow drift of level_from toward phase? keep
            elif t <= p["t_end"]:
                dur = p["t_end"] - p["t_start"]
                if dur < 1e-6:
                    Gd_plan = p["level_to"]
                else:
                    f = (t - p["t_start"]) / dur
                    if f < 0: f = 0
                    if f > 1: f = 1
                    Gd_plan = p["level_from"] + f*(p["level_to"] - p["level_from"])
            else:
                Gd_plan = p["level_to"]
                # plan finished -> clear and hold
                self.plan = None
        else:
            # steady: hold at phase estimate
            if facility > 8.0e6:
                Gd_plan = self.high
            elif facility < 7.0e6:
                Gd_plan = self.low
            else:
                # in between (during transition without plan) hold G
                Gd_plan = self.G
        # rate limit G toward Gd_plan
        delta = Gd_plan - self.G
        mx = self.Rlim * dt
        if delta > mx:
            delta = mx
        elif delta < -mx:
            delta = -mx
        self.G = self.G + delta
        # SoC target: pre-charge high before next event
        C = self.cap_kwh
        if C > 1e-9:
            target_frac = 0.50
            if nxt is not None:
                tte = nxt_t - t
                if tte < 85.0:
                    target_frac = 0.85
            target_kwh = target_frac * C
            Trec = 120.0
            bias = (cap_soc - target_kwh) * 1000.0*3600.0 / Trec / 1000.0  # W = kWh*3600/T
            # bias = (soc-target)*3600/Trec
            bias = (cap_soc - target_kwh) * 3600.0 / Trec
            # limit bias to +-500kW to avoid ramp issues
            if bias > 500000.0: bias = 500000.0
            elif bias < -500000.0: bias = -500000.0
        else:
            bias = 0.0
            target_kwh = 0.0
        S_total = facility - self.G + bias
        # split charge/discharge
        cap_cmd = 0.0
        burner = 0.0
        if C > 1e-9:
            cp = self.cap_kw
            if S_total >= 0:
                # discharge
                cc = S_total
                if cc > cp: cc = cp
                # avoid deep empty: if soc very low, limit (leave 2% margin)
                # per-step energy limit approx
                # max discharge energy available ~ soc*3600*eta? ignore, just soft limit
                if cap_soc < 0.02*C and cc > 0:
                    cc = 0.0
                cap_cmd = cc
                burner = 0.0
            else:
                # need charge
                if cap_soc > 0.97*C:
                    # full: burn all
                    cap_cmd = 0.0
                    burner = -S_total
                else:
                    cc = S_total  # negative
                    if cc < -cp: cc = -cp
                    # if this charge would overfill soon, limit? allow, plant clips
                    cap_cmd = cc
                    burner = cap_cmd - S_total  # >=0
                    if burner < 0: burner = 0.0
            # burner headroom
            head = gpu_max_w - gpu_w
            if head < 0: head = 0.0
            if burner > head:
                # try to shift to cap if head insufficient
                extra = burner - head
                # cap can take extra charge (more negative)
                # cap_cmd currently >= -cp; try to lower
                new_cap = cap_cmd - extra
                if new_cap < -cp:
                    new_cap = -cp
                cap_cmd = new_cap
                burner = head
                # recompute: if still mismatch, grid will deviate (unavoidable)
        else:
            cap_cmd = 0.0
            burner = 0.0
            if S_total < 0:
                burner = -S_total
                head = gpu_max_w - gpu_w
                if head < 0: head = 0.0
                if burner > head: burner = head
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_cmd)}
