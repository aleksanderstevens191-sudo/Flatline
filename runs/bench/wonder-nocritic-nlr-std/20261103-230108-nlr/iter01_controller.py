import math

DESIGN = {"battery_kwh": 200.0, "battery_kw": 400.0, "cap_kwh": 10.0, "cap_kw": 2500.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp1 = None
        self.lp2 = None
        self.batt_lp = 0.0
        self.events = {}

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        gpu = float(obs["gpu_w"])
        gpu_max = float(obs["gpu_max_w"])
        nameplate = float(obs["nameplate_w"])

        # remember announced events
        evs = obs.get("events") or []
        for e in evs:
            try:
                self.events[(e.get("kind"), float(e.get("t", 0.0)))] = e
            except Exception:
                pass

        if self.target is None:
            self.target = fac
            self.lp1 = fac
            self.lp2 = fac
            self.batt_lp = 0.0

        # anticipated pre-ramp for upward steps
        rate_event = 0.016 * nameplate   # 220 kW/s < 275 kW/s limit
        rate_norm = 0.013 * nameplate
        anticipated = 0.898 * nameplate  # ~12.36 MW steady training facility
        pre = False
        for (kind, te), e in list(self.events.items()):
            if kind in ("job_start", "pause_end") and te >= t - 1.0:
                dt_ev = te - t
                if dt_ev >= 0.0 and self.target < anticipated - 5000.0:
                    need = (anticipated - self.target) / rate_event
                    if dt_ev <= need + 2.0:
                        pre = True
                # keep only near future events manageable
            if te < t - 300.0:
                del self.events[(kind, te)]

        if pre:
            # move target up at event rate, keep lowpass states on target
            step = anticipated - self.target
            mx = rate_event * dt
            if step > mx:
                step = mx
            elif step < -mx:
                step = -mx
            self.target += step
            self.lp1 = self.target
            self.lp2 = self.target
        else:
            # cascaded first-order lowpasses, tau=7s each: strong >0.1Hz attenuation
            a = dt / (7.0 + dt)
            self.lp1 += (fac - self.lp1) * a
            self.lp2 += (self.lp1 - self.lp2) * a
            step = self.lp2 - self.target
            mx = rate_norm * dt
            if step > mx:
                step = mx
            elif step < -mx:
                step = -mx
            self.target += step

        # total correction needed: grid = fac + burner - batt - cap = target
        C = fac - self.target  # >0 discharge stores, <0 charge stores / burner

        # battery follows slow component of C
        ab = dt / (8.0 + dt)
        self.batt_lp += (C - self.batt_lp) * ab

        d = obs.get("design") or DESIGN
        b_kwh = float(d.get("battery_kwh", DESIGN["battery_kwh"]) or 0.0)
        b_kw = float(d.get("battery_kw", DESIGN["battery_kw"]) or 0.0) * 1000.0
        c_kwh = float(d.get("cap_kwh", DESIGN["cap_kwh"]) or 0.0)
        c_kw = float(d.get("cap_kw", DESIGN["cap_kw"]) or 0.0) * 1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        # SoC recentering corrections (transfer between cap and battery keeps sum)
        # cap correction: discharge cap more if it is above mid
        corr_c = 0.0
        if c_kwh > 0:
            corr_c = (c_soc - 0.5 * c_kwh) * 30000.0  # W, per kWh error
            if corr_c > 300000.0:
                corr_c = 300000.0
            elif corr_c < -300000.0:
                corr_c = -300000.0
        # battery recentering is done by shifting battery power, offset on cap
        corr_b = 0.0
        if b_kwh > 0:
            corr_b = (b_soc - 0.5 * b_kwh) * 1500.0
            if corr_b > 120000.0:
                corr_b = 120000.0
            elif corr_b < -120000.0:
                corr_b = -120000.0

        batt_d = self.batt_lp + corr_b - corr_c
        cap_d = C - batt_d + corr_c - 0.0  # nominal; will clamp below
        # Recompute cleanly: desired sum batt+cap = C
        cap_d = C - batt_d

        # soft SoC limits
        def clamp_store(p, kw, soc, kwh):
            if kw <= 0 or kwh <= 0:
                return 0.0
            if p > kw:
                p = kw
            elif p < -kw:
                p = -kw
            # discharge allowance fades near empty, charge near full
            if p > 0 and soc <= 0.02 * kwh:
                p = 0.0
            elif p < 0 and soc >= 0.98 * kwh:
                p = 0.0
            return p

        batt = clamp_store(batt_d, b_kw, b_soc, b_kwh)
        cap = clamp_store(cap_d, c_kw, c_soc, c_kwh)
        rem = C - batt - cap  # >0 need more discharge, <0 need more charge/burner

        burner = 0.0
        if rem > 0:
            # use remaining battery headroom first, then cap headroom
            add = min(rem, b_kw - batt) if b_kw > batt else 0.0
            if add > 0 and not (b_soc <= 0.02 * b_kwh):
                batt += add; rem -= add
            add = min(rem, c_kw - cap) if c_kw > cap else 0.0
            if add > 0 and not (c_soc <= 0.02 * c_kwh):
                cap += add; rem -= add
            # if still rem>0 grid will sit above target (rare); no burner help
        elif rem < 0:
            need = -rem
            # charge stores harder before burning
            add = min(need, batt + b_kw)  # batt can go down to -b_kw
            if batt - add < -b_kw:
                add = batt + b_kw
            if add > 0 and not (b_soc >= 0.98 * b_kwh):
                batt -= add; need -= add
            add2 = min(need, cap + c_kw)
            if cap - add2 < -c_kw:
                add2 = cap + c_kw
            if add2 > 0 and not (c_soc >= 0.98 * c_kwh):
                cap -= add2; need -= add2
            if need > 0:
                head = gpu_max - gpu
                if head < 0:
                    head = 0.0
                burner = need if need < head else head

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
