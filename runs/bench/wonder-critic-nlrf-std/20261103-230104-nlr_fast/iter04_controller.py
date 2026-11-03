import math

DESIGN = {"battery_kwh": 1000.0, "battery_kw": 2000.0, "cap_kwh": 0.0, "cap_kw": 0.0}

class Controller:
    def __init__(self):
        pass

    def step(self, obs):
        return {"burner_w": 0.0, "battery_w": 100000.0, "cap_w": 0.0}
