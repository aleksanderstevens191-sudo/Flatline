import math

DESIGN = {"battery_kwh": 1500.0, "battery_kw": 3000.0, "cap_kwh": 30.0, "cap_kw": 8000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.s_low = 0.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        design = obs.get("design") or DESIGN
        b_kwh = float(design.get("battery_kwh", 0.0))
        b_kw = float(design.get("battery_kw", 0.0)) * 1000.0
        c_kwh = float(design.get("cap_kwh", 0.0))
        c_kw = float(design.get("cap_kw", 0.0)) * 1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        if self.target is None:
            self.target = fac
            self.lp = fac

        # Only job-level transitions are pre-ramped. Pauses are ridden
        # through on storage (announced pause bursts cycle too fast to chase).
        pred = None
        for e in (obs.get("events") or []):
            try:
                te = float(e.get("t", 0.0)); kind = e.get("kind", "")
            except Exception:
                continue
            dte = te - t
            if 0.0 < dte < 80.0 and kind in ("job_start", "job_end"):
                pred = 10.223e6 if kind == "job_start" else 4.29e6

        # Slow SoC recentering of the combined store.
        total_kwh = b_kwh + c_kwh
        recharge_w = 0.0
        if total_kwh > 0:
            err = 0.5 * total_kwh - (b_soc + c_soc)
            recharge_w = err * 20000.0
            if recharge_w > 150000.0: recharge_w = 150000.0
            elif recharge_w < -150000.0: recharge_w = -150000.0

        desired_raw = (pred if pred is not None else fac) + recharge_w * (0.3 if pred is not None else 1.0)

        # Very slow low-pass of desired (tau 45 s: content stays <0.1 Hz),
        # then a hard slew limit well below the 2%/s ramp limit.
        tau = 20.0 if pred is not None else 45.0
        alpha = dt / (tau + dt)
        self.lp += alpha * (desired_raw - self.lp)
        slew = (0.016 if pred is not None else 0.011) * nameplate
        delta = self.lp - self.target
        max_step = slew * dt
        if delta > max_step: delta = max_step
        elif delta < -max_step: delta = -max_step
        self.target += delta
        grid_target = self.target

        # Total storage needed: >0 discharge, <0 charge.
        S = fac - grid_target

        # Frequency split, tau 1.5 s: battery low part, cap the rest.
        ab = dt / (1.5 + dt)
        self.s_low += ab * (S - self.s_low)
        batt_cmd = self.s_low
        cap_cmd = S - batt_cmd

        # Keep cap centred using battery<->cap transfer.
        if c_kwh > 0:
            transfer = (0.5 * c_kwh - c_soc) * 80000.0
            if transfer > 500000.0: transfer = 500000.0
            elif transfer < -500000.0: transfer = -500000.0
            cap_cmd -= transfer
            batt_cmd += transfer

        # Clamp with saturation spillover between the two stores.
        if cap_cmd > c_kw:
            batt_cmd += cap_cmd - c_kw; cap_cmd = c_kw
        elif cap_cmd < -c_kw:
            batt_cmd += cap_cmd + c_kw; cap_cmd = -c_kw
        if batt_cmd > b_kw:
            cap_cmd += batt_cmd - b_kw; batt_cmd = b_kw
        elif batt_cmd < -b_kw:
            cap_cmd += batt_cmd + b_kw; batt_cmd = -b_kw
        if cap_cmd > c_kw: cap_cmd = c_kw
        elif cap_cmd < -c_kw: cap_cmd = -c_kw

        # Gentle SoC guard only near the rails.
        if b_kwh > 0:
            if batt_cmd > 0 and b_soc < 0.08 * b_kwh:
                batt_cmd *= max(0.0, b_soc / (0.08 * b_kwh))
            elif batt_cmd < 0 and b_soc > 0.92 * b_kwh:
                batt_cmd *= max(0.0, (b_kwh - b_soc) / (0.08 * b_kwh))
        if c_kwh > 0:
            if cap_cmd > 0 and c_soc < 0.08 * c_kwh:
                cap_cmd *= max(0.0, c_soc / (0.08 * c_kwh))
            elif cap_cmd < 0 and c_soc > 0.92 * c_kwh:
                cap_cmd *= max(0.0, (c_kwh - c_soc) / (0.08 * c_kwh))

        storage = batt_cmd + cap_cmd
        burner = 0.0
        shortfall = S - storage
        if shortfall < 0:  # cannot absorb enough: burn the surplus as GPU filler
            burner = -shortfall
            gpu = float(obs.get("gpu_w", fac)); gpu_max = float(obs.get("gpu_max_w", gpu))
            head = gpu_max - gpu
            burner = min(burner, head) if head > 0 else 0.0
            if burner < 0: burner = 0.0

        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
