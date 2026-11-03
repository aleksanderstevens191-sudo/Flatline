import math
DESIGN = {"battery_kwh": 4500.0, "battery_kw": 9000.0, "cap_kwh": 0.0, "cap_kw": 0.0}
class Controller:
    def __init__(self):
        self.G = None
        self.ema = None
        self.tau = 90.0
        self.Rlim = 100000.0
    def step(self, obs):
        t = obs["t"]; dt = obs["dt"]
        facility = obs["facility_w"]
        if self.G is None:
            self.G = float(facility)
            self.ema = float(facility)
        a = dt / self.tau
        if a > 1.0: a = 1.0
        self.ema = self.ema + a * (facility - self.ema)
        Gd = self.ema
        dg = Gd - self.G
        mx = self.Rlim * dt
        if dg > mx: dg = mx
        elif dg < -mx: dg = -mx
        self.G += dg
        S = facility - self.G
        bw = S
        if bw > 9000.0: bw = 9000.0
        elif bw < -9000.0: bw = -9000.0
        return {"burner_w": 0.0, "battery_w": float(bw), "cap_w": 0.0}
