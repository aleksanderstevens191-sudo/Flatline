import math

DESIGN = {"battery_kwh": 600.0, "battery_kw": 1200.0, "cap_kwh": 25.0, "cap_kw": 7000.0}

class Controller:
    def __init__(self):
        self.lp_w = None
        self.target_w = None
        self.slow_comp_w = 0.0
        self.initialized = False

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        facility = float(obs["facility_w"])
        gpu_w = float(obs["gpu_w"])
        gpu_max = float(obs["gpu_max_w"])
        base = float(obs["base_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        bat_soc = float(obs.get("battery_soc_kwh", 0.0))
        cap_soc = float(obs.get("cap_soc_kwh", 0.0))
        design = obs.get("design") or DESIGN
        bat_kwh = float(design.get("battery_kwh", DESIGN["battery_kwh"]))
        cap_kwh = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
        bat_kw = float(design.get("battery_kw", DESIGN["battery_kw"])) * 1000.0
        cap_kw = float(design.get("cap_kw", DESIGN["cap_kw"])) * 1000.0

        if not self.initialized:
            self.lp_w = facility
            self.target_w = facility
            self.slow_comp_w = 0.0
            self.initialized = True

        tau_lp = 28.0
        a_lp = dt / (tau_lp + dt)
        self.lp_w += a_lp * (facility - self.lp_w)
        desired = self.lp_w

        est_high = base + 0.88 * gpu_max
        est_low = base + 0.18 * gpu_max

        next_start_dt = None
        next_end_dt = None
        evs = obs.get("events") or []
        for e in evs:
            try:
                te = float(e.get("t", 0.0)); kind = e.get("kind", "")
            except Exception:
                continue
            dte = te - t
            if dte < -1.0:
                continue
            if kind in ("job_start", "pause_end"):
                if next_start_dt is None or dte < next_start_dt:
                    next_start_dt = dte
            elif kind in ("job_end", "pause_start"):
                if next_end_dt is None or dte < next_end_dt:
                    next_end_dt = dte

        # Centre the (slope-limited) grid ramp on the event: storage charges while
        # the target rises ahead of an up-step, then discharges by the same amount
        # after it; mirror image for down-steps. Burner is only a residual.
        if next_start_dt is not None and -0.1 <= next_start_dt <= 26.0:
            if est_high > desired:
                desired = est_high
        if next_end_dt is not None and -0.1 <= next_end_dt <= 26.0:
            if est_low < desired:
                # nearer event wins
                if next_start_dt is None or next_end_dt <= next_start_dt:
                    desired = est_low

        ramp_target = 0.0155 * nameplate
        delta = desired - self.target_w
        step_w = delta * (dt / (1.0 + dt))
        max_step = ramp_target * dt
        if step_w > max_step:
            step_w = max_step
        elif step_w < -max_step:
            step_w = -max_step
        self.target_w += step_w

        target = self.target_w
        comp = target - facility

        a_s = dt / (6.0 + dt)
        self.slow_comp_w += a_s * (comp - self.slow_comp_w)
        slow = self.slow_comp_w
        fast = comp - slow

        bat_frac = (bat_soc / bat_kwh) if bat_kwh > 1e-9 else 0.5
        cap_frac = (cap_soc / cap_kwh) if cap_kwh > 1e-9 else 0.5

        cap_cmd = -fast
        bat_cmd = -slow

        def clamp_store(cmd, kw, frac):
            if cmd > kw:
                cmd = kw
            elif cmd < -kw:
                cmd = -kw
            if cmd > 0.0 and frac < 0.06:
                cmd *= max(0.0, frac / 0.06)
            if cmd < 0.0 and frac > 0.94:
                cmd *= max(0.0, (1.0 - frac) / 0.06)
            return cmd

        cap_cmd = clamp_store(cap_cmd, cap_kw, cap_frac)
        bat_cmd = clamp_store(bat_cmd, bat_kw, bat_frac)

        burner = 0.0
        achieved = -bat_cmd - cap_cmd
        resid = comp - achieved
        if resid > 0.0:
            headroom = gpu_max - gpu_w
            if headroom < 0.0:
                headroom = 0.0
            burner = resid if resid < headroom else headroom
            resid2 = comp - (burner - bat_cmd - cap_cmd)
            if resid2 > 0.0:
                bat_cmd = clamp_store(bat_cmd - resid2, bat_kw, bat_frac)
                resid2 = comp - (burner - bat_cmd - cap_cmd)
            if resid2 > 0.0:
                cap_cmd = clamp_store(cap_cmd - resid2, cap_kw, cap_frac)
        elif resid < 0.0:
            bat_cmd = clamp_store(bat_cmd - resid, bat_kw, bat_frac)
            resid2 = comp - (-bat_cmd - cap_cmd)
            if resid2 < 0.0:
                cap_cmd = clamp_store(cap_cmd - resid2, cap_kw, cap_frac)

        # Gentle SoC re-centring, applied through storage only (grid absorbs it
        # as a slow, sub-band deviation) -- never through the burner.
        bat_cmd = clamp_store(bat_cmd + (bat_frac - 0.5) * 150000.0, bat_kw, bat_frac)
        cap_cmd = clamp_store(cap_cmd + (cap_frac - 0.5) * 300000.0, cap_kw, cap_frac)

        if burner < 0.0:
            burner = 0.0
        headroom = gpu_max - gpu_w
        if burner > headroom:
            burner = headroom if headroom > 0.0 else 0.0

        return {"burner_w": float(burner), "battery_w": float(bat_cmd), "cap_w": float(cap_cmd)}
