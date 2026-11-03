import math

DESIGN = {"battery_kwh": 400.0, "battery_kw": 800.0, "cap_kwh": 8.0, "cap_kw": 5000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.slow = 0.0
        self.batt_kwh = DESIGN["battery_kwh"]
        self.batt_kw = DESIGN["battery_kw"]
        self.cap_kwh = DESIGN["cap_kwh"]
        self.cap_kw = DESIGN["cap_kw"]

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        gpu = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * self.batt_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * self.cap_kwh))

        if self.target is None:
            self.target = fac
            self.slow = 0.0

        # --- nearest future announced event ---
        up = None
        tev = None
        try:
            for ev in obs.get("events", []) or []:
                et = float(ev.get("t", 1e18))
                if et > t - 0.5:
                    if tev is None or et < tev:
                        tev = et
                        up = ev.get("kind", "") in ("job_start", "pause_end")
        except Exception:
            tev = None
            up = None

        slew = 0.0145 * nameplate  # W/s, below 0.02 frac/s limit
        horizon = 50.0
        if tev is not None and up is not None and 0.0 <= (tev - t) < horizon:
            post = (0.81 if up else 0.30) * nameplate
            progress = 1.0 - (tev - t) / horizon
            desired = fac + (post - fac) * 0.55 * progress
            step = (desired - self.target) * (1.0 - math.exp(-dt / 3.0))
            mx = slew * dt
            if step > mx:
                step = mx
            elif step < -mx:
                step = -mx
            self.target += step
        else:
            # total-SoC restoration: charge (target>facility) if stores low
            e_mid = 0.5 * (self.batt_kwh + self.cap_kwh)
            e_act = b_soc + c_soc
            adj = (e_mid - e_act) * 6000.0  # W per kWh over ~600 s
            if adj > 250e3:
                adj = 250e3
            elif adj < -250e3:
                adj = -250e3
            desired = fac + adj
            step = (desired - self.target) * (1.0 - math.exp(-dt / 25.0))
            mx = slew * dt
            if step > mx:
                step = mx
            elif step < -mx:
                step = -mx
            self.target += step

        comp = fac - self.target  # need batt+cap-burner = comp

        # split: slow -> battery, fast -> cap
        self.slow += (comp - self.slow) * (1.0 - math.exp(-dt / 5.0))
        batt = self.slow
        cap = comp - self.slow

        # cap SoC centering, transferred to/from battery (grid-neutral)
        if self.cap_kwh > 0:
            tr = (c_soc - 0.5 * self.cap_kwh) * 120000.0  # correct over ~30 s
            if tr > 600e3:
                tr = 600e3
            elif tr < -600e3:
                tr = -600e3
            cap += tr
            batt -= tr

        # clamp helper with SoC headroom guards
        def clamp_store(cmd, kw, soc, kwh):
            if kw <= 0 or kwh <= 0:
                return 0.0
            if cmd > kw:
                cmd = kw
            elif cmd < -kw:
                cmd = -kw
            # avoid driving into empty/full within this step (plant clips anyway)
            if cmd > 0 and soc <= 0.002 * kwh:
                cmd = 0.0
            if cmd < 0 and soc >= 0.998 * kwh:
                cmd = 0.0
            return cmd

        cap = clamp_store(cap, self.cap_kw, c_soc, self.cap_kwh)
        batt = clamp_store(batt, self.batt_kw, b_soc, self.batt_kwh)

        resid = comp - (batt + cap)
        # residual: try extra discharge/charge from cap first (cheap power), then battery
        if resid != 0.0:
            add = clamp_store(cap + resid, self.cap_kw, c_soc, self.cap_kwh) - cap
            cap += add
            resid -= add
        if resid != 0.0:
            add = clamp_store(batt + resid, self.batt_kw, b_soc, self.batt_kwh) - batt
            batt += add
            resid -= add

        burner = 0.0
        if resid < 0.0:
            burner = -resid
            head = gpu_max - gpu
            if head < 0:
                head = 0.0
            if burner > head:
                burner = head
            resid += burner

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
