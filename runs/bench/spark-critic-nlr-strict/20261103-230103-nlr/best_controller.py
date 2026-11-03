import math
DESIGN = {"battery_kwh": 4000.0, "battery_kw": 8000.0, "cap_kwh": 6.0, "cap_kw": 9000.0}
class Controller:
    def __init__(self):
        self.ema = None
        self.tau = 90.0
        self.sb = 0.0
        self.tau_b = 25.0
    def step(self, obs):
        facility = float(obs["facility_w"])
        dt = float(obs["dt"])
        batt_soc = float(obs["battery_soc_kwh"])
        cap_soc = float(obs["cap_soc_kwh"])
        d = obs["design"]
        bkwh = float(d["battery_kwh"]); bkw = float(d["battery_kw"])
        ckwh = float(d["cap_kwh"]); ckw = float(d["cap_kw"])
        if self.ema is None:
            self.ema = facility
        a = dt / self.tau
        if a > 1.0: a = 1.0
        self.ema += a * (facility - self.ema)
        G = self.ema
        S = facility - G
        ab = dt / self.tau_b
        if ab > 1.0: ab = 1.0
        self.sb += ab * (S - self.sb)
        bcmd = self.sb
        ccmd = S - self.sb
        blim = bkw * 1000.0
        clim = ckw * 1000.0
        # overflow clamps
        if bcmd > blim:
            ccmd += bcmd - blim; bcmd = blim
        elif bcmd < -blim:
            ccmd += bcmd + blim; bcmd = -blim
        if ccmd > clim:
            bcmd += ccmd - clim; ccmd = clim
        elif ccmd < -clim:
            bcmd += ccmd + clim; ccmd = -clim
        if bcmd > blim: bcmd = blim
        elif bcmd < -blim: bcmd = -blim
        if ccmd > clim: ccmd = clim
        elif ccmd < -clim: ccmd = -clim
        # SoC guards: move load to other store if one is at edge
        if bkwh > 1e-9:
            if batt_soc < 0.02*bkwh and bcmd > 0:
                ccmd += bcmd; bcmd = 0.0
                if ccmd > clim: ccmd = clim
            elif batt_soc > 0.98*bkwh and bcmd < 0:
                ccmd += bcmd; bcmd = 0.0
                if ccmd < -clim: ccmd = -clim
        if ckwh > 1e-9:
            if cap_soc < 0.02*ckwh and ccmd > 0:
                bcmd += ccmd; ccmd = 0.0
                if bcmd > blim: bcmd = blim
            elif cap_soc > 0.98*ckwh and ccmd < 0:
                bcmd += ccmd; ccmd = 0.0
                if bcmd < -blim: bcmd = -blim
        return {"burner_w": 0.0, "battery_w": float(bcmd), "cap_w": float(ccmd)}
