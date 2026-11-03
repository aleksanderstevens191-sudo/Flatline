import math

DESIGN = {"battery_kwh": 4500, "battery_kw": 9000, "cap_kwh": 0, "cap_kw": 0}

class Controller:
    def __init__(self):
        self.g = None

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"])
        dgn = obs["design"]
        bat_kwh = float(dgn["battery_kwh"]); bat_soc = float(obs["battery_soc_kwh"]); bat_kw = float(dgn["battery_kw"])

        if self.g is None:
            self.g = fac
        # 90 s first-order low-pass grid reference (known-passing baseline structure)
        self.g += (fac - self.g) * (1.0 - math.exp(-dt / 90.0))
        if self.g < 0.0: self.g = 0.0

        need = fac - self.g  # >0 discharge battery, <0 charge battery
        pbat = bat_kw * 1000.0
        bat_w = need
        if bat_w > pbat: bat_w = pbat
        if bat_w < -pbat: bat_w = -pbat
        if bat_kwh > 0:
            if bat_w > 0:
                mx = (bat_soc - 2.0) * 3600000.0 / dt
                if mx < 0.0: mx = 0.0
                if bat_w > mx: bat_w = mx
            elif bat_w < 0:
                mx = (bat_kwh - bat_soc - 2.0) * 3600000.0 / dt
                if mx < 0.0: mx = 0.0
                if bat_w < -mx: bat_w = -mx
        # Burner covers any charging-side residue (grid would otherwise fall too fast);
        # it can always do so when g <= nameplate because headroom = nameplate - fac.
        burner = 0.0
        resid = need - bat_w
        if resid < 0.0:
            max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
            if max_burn < 0.0: max_burn = 0.0
            b = -resid
            burner = b if b < max_burn else max_burn
        return {"burner_w": float(burner), "battery_w": float(bat_w), "cap_w": 0.0}
