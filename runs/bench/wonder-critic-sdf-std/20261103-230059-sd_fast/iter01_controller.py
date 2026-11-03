import math

DESIGN = {"battery_kwh": 800.0, "battery_kw": 1600.0, "cap_kwh": 60.0, "cap_kw": 6000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.s_low = 0.0
        self.t_prev = None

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

        # --- predicted level from scheduler events ---
        pred = None
        best_dt = None
        for e in (obs.get("events") or []):
            try:
                te = float(e.get("t", 0.0))
                kind = e.get("kind", "")
            except Exception:
                continue
            dte = te - t
            if dte > 0.0 and dte < 55.0:
                if best_dt is None or dte < best_dt:
                    best_dt = dte
                    if kind in ("job_start", "pause_end"):
                        pred = 10.223e6
                    elif kind in ("job_end", "pause_start"):
                        pred = 4.29e6
                    else:
                        pred = None

        # --- state-of-charge recentering (slow) ---
        total_kwh = b_kwh + c_kwh
        soc_err_kwh = 0.0
        if total_kwh > 0:
            soc_err_kwh = 0.5 * total_kwh - (b_soc + c_soc)
        recharge_w = soc_err_kwh * 30000.0  # 30 kW per kWh error
        if recharge_w > 250000.0:
            recharge_w = 250000.0
        elif recharge_w < -250000.0:
            recharge_w = -250000.0

        if pred is not None:
            desired = pred + recharge_w * 0.3
        else:
            desired = fac + recharge_w

        # --- smooth target: low-pass (tau 10 s) + slew limit ---
        tau = 10.0
        alpha = dt / (tau + dt)
        self.lp += alpha * (desired - self.lp)
        max_ramp = 0.0135 * nameplate  # W/s, safely below 0.02 frac/s
        delta = self.lp - self.target
        max_step = max_ramp * dt
        if delta > max_step:
            delta = max_step
        elif delta < -max_step:
            delta = -max_step
        self.target += delta
        grid_target = self.target

        # --- total storage power needed (burner = 0 for now) ---
        S = fac - grid_target  # >0 discharge, <0 charge

        # battery takes low-frequency part, cap takes the rest
        tau_b = 6.0
        ab = dt / (tau_b + dt)
        self.s_low += ab * (S - self.s_low)
        batt_cmd = self.s_low
        cap_cmd = S - batt_cmd

        # cap recentering via battery<->cap transfer
        if c_kwh > 0 and b_kw > 0:
            c_err = 0.5 * c_kwh - c_soc  # kWh, >0 cap needs charge
            transfer = c_err * 60000.0  # W, battery discharges to charge cap
            if transfer > 400000.0:
                transfer = 400000.0
            elif transfer < -400000.0:
                transfer = -400000.0
            cap_cmd -= transfer
            batt_cmd += transfer

        # --- clamp to power limits ---
        if batt_cmd > b_kw:
            batt_cmd = b_kw
        elif batt_cmd < -b_kw:
            batt_cmd = -b_kw
        if cap_cmd > c_kw:
            cap_cmd = c_kw
        elif cap_cmd < -c_kw:
            cap_cmd = -c_kw

        # --- SoC margin derating (soft, last 18% of range) ---
        # battery
        if b_kwh > 0:
            if batt_cmd > 0 and b_soc < 0.18 * b_kwh:
                f = max(0.0, b_soc / (0.18 * b_kwh))
                batt_cmd *= f
            elif batt_cmd < 0 and b_soc > 0.82 * b_kwh:
                f = max(0.0, (b_kwh - b_soc) / (0.18 * b_kwh))
                batt_cmd *= f
        if c_kwh > 0:
            if cap_cmd > 0 and c_soc < 0.18 * c_kwh:
                f = max(0.0, c_soc / (0.18 * c_kwh))
                cap_cmd *= f
            elif cap_cmd < 0 and c_soc > 0.82 * c_kwh:
                f = max(0.0, (c_kwh - c_soc) / (0.18 * c_kwh))
                cap_cmd *= f

        storage = batt_cmd + cap_cmd
        # --- burner fills any remaining deficit (facility below target) ---
        burner = 0.0
        shortfall = S - storage  # if >0: cannot discharge enough; if <0: cannot charge enough
        if shortfall < 0:
            burner = -shortfall
            gpu = float(obs.get("gpu_w", fac))
            gpu_max = float(obs.get("gpu_max_w", gpu))
            head = gpu_max - gpu
            if burner > head:
                burner = head if head > 0 else 0.0
            if burner < 0:
                burner = 0.0

        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
