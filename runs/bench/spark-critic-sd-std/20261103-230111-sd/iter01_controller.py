import math
DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 180.0, "cap_kw": 7500.0}
class Controller:
    def __init__(self):
        self.tau = 32.0
        self.slow = None
        self.cap_kwh = 180.0
        self.soc_target = 0.9 * 180.0
        self.gain = 6.0
        self.p_off_lim_pos = 350.0e3
        self.p_off_lim_neg = -200.0e3
        self.burner_thresh = 500.0e3
    def step(self, obs):
        fac = obs["facility_w"]
        dt = obs["dt"]
        if self.slow is None:
            self.slow = fac
        # lowpass mean
        alpha = dt / (self.tau + dt)
        self.slow += (fac - self.slow) * alpha
        soc = obs["cap_soc_kwh"]
        # recharge offset (W): positive raises grid target to charge cap
        err = self.soc_target - soc  # kWh
        p_off = err * self.gain * 1000.0  # kW->W? gain kW/kWh *1000
        # gain is W per kWh: 6kW/kWh = 6000 W/kWh
        if p_off > self.p_off_lim_pos:
            p_off = self.p_off_lim_pos
        elif p_off < self.p_off_lim_neg:
            p_off = self.p_off_lim_neg
        target = self.slow + p_off
        net = fac - target  # >0 need discharge
        gpu_w = obs["gpu_w"]
        gpu_max = obs["gpu_max_w"]
        max_burn = gpu_max - gpu_w
        if max_burn < 0:
            max_burn = 0.0
        burner = 0.0
        cap = 0.0
        if net >= 0:
            # discharge cap
            cap = net
            # limit by power rating (plant clips too)
            if cap > 7500.0e3:
                cap = 7500.0e3
            # avoid deep empty: if soc very low, let grid rise (reduce discharge)
            # keep simple: if soc < 1 kWh, don't discharge
            if soc < 1.0:
                cap = 0.0
            burner = 0.0
        else:
            deficit = -net
            # decide burner vs charging
            # charge if deficit small or soc needs charge and deficit moderate
            # use burner for large deficits to preserve cap energy
            if deficit > self.burner_thresh or soc > self.cap_kwh - 1.0:
                # use burner, but if max_burn insufficient, remainder goes to cap charging
                if deficit <= max_burn:
                    burner = deficit
                    cap = 0.0
                else:
                    burner = max_burn if max_burn > 0 else 0.0
                    cap = net + burner  # negative remainder (charge)
            else:
                burner = 0.0
                cap = net
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
