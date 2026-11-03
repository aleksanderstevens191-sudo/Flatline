import math
DESIGN = {"battery_kwh": 4500.0, "battery_kw": 9000.0, "cap_kwh": 0.0, "cap_kw": 0.0}
class Controller:
    def __init__(self):
        self.ema = None
        self.tau = 90.0
    def step(self, obs):
        facility = obs["facility_w"]
        dt = obs["dt"]
        if self.ema is None:
            self.ema = float(facility)
        a = dt / self.tau
        if a > 1.0:
            a = 1.0
        elif a < 0.0:
            a = 0.0
        self.ema += a * (float(facility) - self.ema)
        G = self.ema
        s = float(facility) - G
        if s > 9000.0e3:
            s = 9000.0e3
        elif s < -9000.0e3:
            s = -9000.0e3
        return {"burner_w": 0.0, "battery_w": float(s), "cap_w": 0.0}
