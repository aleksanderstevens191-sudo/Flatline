import math
DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 50.0, "cap_kw": 8000.0}
class Controller:
    def __init__(self):
        self.slow = None
        self.gref = None
        self.tau = 60.0
        self.slew = 200000.0
        self.Tpre = 25.0
        self.Ks = 50000.0
        self.corr_max = 1000000.0
    def step(self, obs):
        t = obs["t"]
        dt = obs["dt"]
        if dt <= 0:
            dt = 0.02
        fac = obs["facility_w"]
        base = obs["base_w"]
        gmax = obs["gpu_max_w"]
        nameplate = obs["design"]["battery_kwh"] if False else 13763000.0
        # use actual nameplate from facts: 13.763 MW
        # obs has nameplate_w ?
        try:
            nameplate = obs["nameplate_w"]
        except Exception:
            pass
        cap_soc = obs["cap_soc_kwh"]
        cap_kwh = obs["design"]["cap_kwh"]
        cap_kw = obs["design"]["cap_kw"]
        if self.slow is None:
            self.slow = fac
            self.gref = fac
        # slow average
        a = dt / self.tau
        if a > 1.0:
            a = 1.0
        self.slow += (fac - self.slow) * a
        high_est = base + 0.88 * gmax
        low_est = base + 0.15 * gmax
        # find next future event
        best_dt = None
        best_kind = None
        evs = obs.get("events", [])
        for e in evs:
            try:
                te = e["t"]
            except Exception:
                continue
            d = te - t
            if d < -0.001:
                continue
            if best_dt is None or d < best_dt:
                best_dt = d
                try:
                    best_kind = e.get("kind", "")
                except Exception:
                    best_kind = ""
        if best_dt is not None and best_dt >= 0.0 and best_dt <= self.Tpre:
            if best_kind in ("job_start", "pause_end"):
                base_target = high_est
            elif best_kind in ("job_end", "pause_start"):
                base_target = low_est
            else:
                base_target = self.slow
        else:
            base_target = self.slow
        # SoC restoration
        soc_t = 0.5 * cap_kwh if cap_kwh > 0 else 0.0
        corr = (soc_t - cap_soc) * self.Ks
        if corr > self.corr_max:
            corr = self.corr_max
        elif corr < -self.corr_max:
            corr = -self.corr_max
        base_target += corr
        # rate limit gref toward base_target
        max_step = self.slew * dt
        dref = base_target - self.gref
        if dref > max_step:
            dref = max_step
        elif dref < -max_step:
            dref = -max_step
        self.gref += dref
        # clamp gref sane
        if self.gref < 0.0:
            self.gref = 0.0
        need = self.gref - fac
        burner = 0.0
        capw = 0.0
        if cap_kwh <= 0 or cap_kw <= 0:
            if need > 0:
                burner = need
            capw = 0.0
        else:
            if need >= 0.0:
                # prefer cap charge unless nearly full
                full_thr = 0.92 * cap_kwh
                if cap_soc < full_thr:
                    capw = -need
                    # clip power
                    if capw < -cap_kw:
                        # not enough charge power, remainder via burner
                        rem = -need + cap_kw  # need - cap_kw >0? need>cap_kw
                        # cap at max charge
                        capw = -float(cap_kw)
                        burner = rem
                    else:
                        burner = 0.0
                    # avoid overfill in one step (approx)
                    # max charge energy that fits:
                    room = cap_kwh - cap_soc
                    # allow small headroom; limit charge power so we don't exceed in one step
                    # room in kWh -> W limit = room*3600000/dt? kWh*3600/dt
                    if room < 0:
                        room = 0.0
                    maxchg = room * 3600.0 / dt  # W (positive number, charge magnitude)
                    # leave 2% margin: if need exceeds maxchg, spill to burner
                    if (-capw) > maxchg:
                        over = (-capw) - maxchg
                        capw = -maxchg
                        burner = over
                else:
                    # cap full, use burner
                    burner = need
                    capw = 0.0
            else:
                # need discharge
                burner = 0.0
                capw = -need
                if capw > cap_kw:
                    capw = float(cap_kw)
                # avoid empty in one step
                avail = cap_soc
                if avail < 0:
                    avail = 0.0
                maxdis = avail * 3600.0 / dt
                if capw > maxdis:
                    capw = maxdis
        # clip burner to physical max
        try:
            gpu_w = obs["gpu_w"]
            bmax = gmax - gpu_w
        except Exception:
            bmax = 1e9
        if burner < 0:
            burner = 0.0
        if burner > bmax:
            # spill remainder to cap charge if possible
            over = burner - bmax
            burner = float(bmax) if bmax > 0 else 0.0
            # try cap for remainder
            if cap_kwh > 0 and cap_kw > 0:
                # capw currently 0 in this branch (cap full case)
                # use cap for over
                extra = -over
                # clip
                if extra < -cap_kw:
                    extra = -float(cap_kw)
                capw = extra
            else:
                pass
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(capw)}
