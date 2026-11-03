import math

DESIGN = {"battery_kwh": 700.0, "battery_kw": 1400.0, "cap_kwh": 30.0, "cap_kw": 6000.0}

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

        ramp_target = 0.0145 * nameplate
        if next_start_dt is not None and next_start_dt >= -0.1:
            dist = est_high - self.target_w
            if dist > 0.0 and next_start_dt <= dist / ramp_target + 3.0:
                desired = est_high
        if next_end_dt is not None and next_end_dt >= -0.1:
            if next_end_dt <= 22.0 and self.target_w > est_low:
                desired = est_low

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

        # Strong SoC centring INSIDE the allocation, before the residual
        # solver, so other actuators keep the grid on target while the
        # stores are steered back to mid-SoC (round-trip losses otherwise
        # drain the supercap to empty over ~1700 s of cycling).
        cap_cmd = -fast + (cap_frac - 0.5) * 1200000.0
        bat_cmd = -slow + (bat_frac - 0.5) * 250000.0
        if slow > 400000.0 and bat_cmd < -400000.0:
            bat_cmd = -400000.0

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

        if burner < 0.0:
            burner = 0.0
        headroom = gpu_max - gpu_w
        if burner > headroom:
            burner = headroom if headroom > 0.0 else 0.0

        return {"burner_w": float(burner), "battery_w": float(bat_cmd), "cap_w": float(cap_cmd)}
