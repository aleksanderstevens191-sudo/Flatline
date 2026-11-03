import math
DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 60.0, "cap_kw": 8000.0}
class Controller:
    def __init__(self):
        self.G = None
        self.high = 12.36e6
        self.low = 4.367e6
        self.phase_high = False
        self.plan = None
        self.off = 0.0
        self.Rlim = 100000.0
        self.C = 60.0
    def step(self, obs):
        t = obs["t"]; dt = obs["dt"]
        facility = float(obs["facility_w"])
        gpu_w = float(obs["gpu_w"]); gpu_max_w = float(obs["gpu_max_w"])
        cap_soc = float(obs["cap_soc_kwh"])
        evts = obs["events"]
        C = self.C
        if self.G is None:
            self.G = facility
            self.phase_high = (facility > 8.0e6)
        # next future event
        nxt = None; nxt_t = None
        for e in evts:
            et = float(e["t"])
            if et > t + 1e-9:
                if nxt_t is None or et < nxt_t:
                    nxt_t = et; nxt = e
        tte = (nxt_t - t) if nxt_t is not None else 1e9
        # adapt levels when steady & far from events
        if tte > 100.0:
            if facility > 9.0e6:
                self.high += 0.0002 * (facility - self.high)
                self.phase_high = True
            elif facility < 7.0e6:
                self.low += 0.0002 * (facility - self.low)
                self.phase_high = False
        # update phase from passed events (events with t <= t are still in list? they are published; keep simple: if plan finished, set phase)
        # create plan on new earliest event
        if nxt is not None:
            key = (str(nxt.get("kind")), float(nxt["t"]))
            if self.plan is None or self.plan.get("key") != key:
                kind = str(nxt.get("kind"))
                up = (kind == "job_start" or kind == "pause_end")
                lf = self.low if up else self.high
                lt = self.high if up else self.low
                te = float(nxt["t"])
                tl = te - t
                if tl >= 90.0:
                    pre = 45.0; post = 45.0
                elif tl > 10.0:
                    # symmetric short ramp to keep net zero
                    pre = tl * 0.5; post = tl * 0.5
                    # enforce ramp limit: need pre+post >= D/Rlim
                    D = abs(lt - lf)
                    need = D / self.Rlim
                    if pre + post < need:
                        # extend post (accept asymmetry)
                        post = need - pre
                else:
                    pre = max(0.0, tl * 0.5)
                    D = abs(lt - lf)
                    need = D / self.Rlim
                    post = max(45.0, need - pre)
                self.plan = {"key": key, "up": up, "lf": float(lf), "lt": float(lt),
                             "t_start": float(te - pre), "t_end": float(te + post), "te": float(te)}
        else:
            if self.plan is not None and t > self.plan["t_end"]:
                # latch phase
                self.phase_high = bool(self.plan["up"])
                self.plan = None
        # check plan finished
        if self.plan is not None and t > self.plan["t_end"]:
            self.phase_high = bool(self.plan["up"])
            self.plan = None
        # base grid target
        if self.plan is not None:
            p = self.plan
            if t < p["t_start"]:
                G0 = p["lf"]
            elif t <= p["t_end"]:
                dur = p["t_end"] - p["t_start"]
                if dur < 1e-6:
                    G0 = p["lt"]
                else:
                    f = (t - p["t_start"]) / dur
                    if f < 0.0: f = 0.0
                    elif f > 1.0: f = 1.0
                    G0 = p["lf"] + f * (p["lt"] - p["lf"])
            else:
                G0 = p["lt"]
        else:
            G0 = self.high if self.phase_high else self.low
        # slow recenter for cap SoC (very slow, low freq)
        target = 0.5 * C
        des = (target - cap_soc) * 3600.0 / 400.0
        if des > 120000.0: des = 120000.0
        elif des < -120000.0: des = -120000.0
        d = des - self.off
        mxo = 4000.0 * dt
        if d > mxo: d = mxo
        elif d < -mxo: d = -mxo
        self.off += d
        Gd = G0 + self.off
        dg = Gd - self.G
        mx = self.Rlim * dt
        if dg > mx: dg = mx
        elif dg < -mx: dg = -mx
        self.G += dg
        S = facility - self.G
        # cap command
        cp = 8000.0e3
        cmd = S
        if cmd > cp: cmd = cp
        elif cmd < -cp: cmd = -cp
        burner = 0.0
        # emergency burner if cap full and need charge
        if S < 0.0 and cap_soc > 0.97 * C:
            need = -S
            # use burner instead
            cmd = 0.0
            burner = need
            head = gpu_max_w - gpu_w
            if head < 0.0: head = 0.0
            if burner > head:
                burner = head
                # remainder must go to cap (will clip, unavoidable)
                cmd = S + burner  # S negative, burner positive => less negative
        if S > 0.0 and cap_soc < 0.01 * C:
            cmd = 0.0
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cmd)}
