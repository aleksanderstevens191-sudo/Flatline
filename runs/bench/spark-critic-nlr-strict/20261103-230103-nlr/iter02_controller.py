import math
DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 80.0, "cap_kw": 9000.0}
class Controller:
    def __init__(self):
        self.G = None
        self.high = 12.36e6
        self.low = 4.30e6
        self.plan = None
        self.off = 0.0
        self.Rlim = 85000.0
        self.PRE = 45.0
        self.POST = 45.0
    def step(self, obs):
        t = obs["t"]; dt = obs["dt"]
        facility = obs["facility_w"]
        gpu_w = obs["gpu_w"]; gpu_max_w = obs["gpu_max_w"]
        cap_soc = obs["cap_soc_kwh"]
        evts = obs["events"]
        C = 80.0
        if self.G is None:
            self.G = float(facility)
        # next future event
        nxt = None; nxt_t = None
        for e in evts:
            et = e["t"]
            if et > t + 1e-9:
                if nxt_t is None or et < nxt_t:
                    nxt_t = et; nxt = e
        tte = (nxt_t - t) if nxt_t is not None else 1e9
        # adapt levels only when far from events (steady)
        if tte > 100.0:
            if facility > 9.0e6:
                a = 0.0002
                self.high = (1-a)*self.high + a*facility
            elif facility < 7.0e6:
                a = 0.0002
                self.low = (1-a)*self.low + a*facility
        # (re)create plan on new earliest event
        if nxt is not None:
            key = (nxt["kind"], nxt["t"])
            if self.plan is None or self.plan.get("key") != key:
                kind = nxt["kind"]
                up = (kind == "job_start" or kind == "pause_end")
                lf = self.low if up else self.high
                lt = self.high if up else self.low
                t_event = float(nxt["t"])
                time_left = t_event - t
                if time_left >= 45.0:
                    pre = 45.0; post = 45.0
                else:
                    # symmetric shrink to keep net-zero
                    tl = time_left if time_left > 4.0 else 4.0
                    pre = tl*0.5; post = tl*0.5
                    # if extremely late, keep post longer? use tl/2
                    if time_left < 0:
                        pre = 0.0; post = 45.0
                t_start = t_event - pre
                t_end = t_event + post
                self.plan = {"key": key, "up": up, "lf": float(lf), "lt": float(lt),
                             "t_start": float(t_start), "t_end": float(t_end), "t_event": float(t_event)}
        else:
            if self.plan is not None and t > self.plan["t_end"]:
                self.plan = None
        # desired smooth grid (without recenter)
        if self.plan is not None:
            p = self.plan
            if t < p["t_start"]:
                Gd0 = p["lf"]
            elif t <= p["t_end"]:
                dur = p["t_end"] - p["t_start"]
                if dur < 1e-6:
                    Gd0 = p["lt"]
                else:
                    f = (t - p["t_start"])/dur
                    if f < 0: f = 0.0
                    elif f > 1: f = 1.0
                    Gd0 = p["lf"] + f*(p["lt"]-p["lf"])
            else:
                Gd0 = p["lt"]
                self.plan = None
        else:
            if facility > 9.0e6:
                Gd0 = self.high
            elif facility < 7.0e6:
                Gd0 = self.low
            else:
                Gd0 = self.G
        # slow SoC recenter: desired offset, heavily limited + slew-limited
        target = 0.5*C
        # gain: correct 1 kWh in ~600 s => ~6 W per Wh => 6000 W per kWh
        des_off = (target - cap_soc)*3600.0/600.0
        if des_off > 150000.0: des_off = 150000.0
        elif des_off < -150000.0: des_off = -150000.0
        # slew-limit off toward des_off (5 kW/s)
        d = des_off - self.off
        mxo = 5000.0*dt
        if d > mxo: d = mxo
        elif d < -mxo: d = -mxo
        self.off += d
        Gd = Gd0 + self.off
        # slew-limit G toward Gd (grid target)
        dg = Gd - self.G
        mx = self.Rlim*dt
        if dg > mx: dg = mx
        elif dg < -mx: dg = -mx
        self.G += dg
        S_total = facility - self.G
        cap_cmd = S_total
        cp = 9000.0
        if cap_cmd > cp: cap_cmd = cp
        elif cap_cmd < -cp: cap_cmd = -cp
        burner = 0.0
        # emergency burner only if cap nearly full and we need to absorb (charge)
        if S_total < 0.0 and cap_soc > 0.97*C:
            # cap full: burn instead of charging
            need = -S_total
            # cap takes 0, burner takes need
            cap_cmd = 0.0
            burner = need
            head = gpu_max_w - gpu_w
            if head < 0: head = 0.0
            if burner > head:
                # shift excess back to cap (will clip, unavoidable)
                extra = burner - head
                burner = head
                cap_cmd = -extra
                if cap_cmd < -cp: cap_cmd = -cp
        # if cap nearly empty and need discharge, let grid sag (no burner can fix)
        if S_total > 0.0 and cap_soc < 0.02*C:
            cap_cmd = 0.0
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_cmd)}
