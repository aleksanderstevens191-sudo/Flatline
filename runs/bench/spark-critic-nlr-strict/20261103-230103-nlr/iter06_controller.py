import math
DESIGN = {"battery_kwh": 1200.0, "battery_kw": 2400.0, "cap_kwh": 25.0, "cap_kw": 9000.0}
class Controller:
    def __init__(self):
        self.ema = None
        self.tau = 90.0
        self.sb = 0.0
        self.tau_b = 20.0
        self.off = 0.0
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
        # slow recenter of battery SoC (very slow)
        if bkwh > 1e-9:
            tgt = 0.5 * bkwh
            des = (tgt - batt_soc) * 3600.0 / 800.0
            if des > 120000.0: des = 120000.0
            elif des < -120000.0: des = -120000.0
            dd = des - self.off
            mxo = 3000.0 * dt
            if dd > mxo: dd = mxo
            elif dd < -mxo: dd = -mxo
            self.off += dd
        G = self.ema + self.off
        S = facility - G
        # frequency split: battery = lowpass(S)
        ab = dt / self.tau_b
        if ab > 1.0: ab = 1.0
        self.sb += ab * (S - self.sb)
        bcmd = self.sb
        ccmd = S - self.sb
        # power clamps with overflow to the other store
        # battery clamp
        blim = bkw * 1000.0
        clim = ckw * 1000.0
        if bcmd > blim:
            over = bcmd - blim; bcmd = blim; ccmd += over
        elif bcmd < -blim:
            over = bcmd + blim; bcmd = -blim; ccmd += over
        if ccmd > clim:
            over = ccmd - clim; ccmd = clim; bcmd += over
        elif ccmd < -clim:
            over = ccmd + clim; ccmd = -clim; bcmd += over
        # final clamp (if both saturated, grid deviates)
        if bcmd > blim: bcmd = blim
        elif bcmd < -blim: bcmd = -blim
        if ccmd > clim: ccmd = clim
        elif ccmd < -clim: ccmd = -clim
        # SoC guard: avoid deep empty/full by shifting load
        # battery empty and need discharge -> shift to cap
        if bkwh > 1e-9:
            if batt_soc < 0.03*bkwh and bcmd > 0:
                sh = bcmd
                bcmd = 0.0
                ccmd += sh
                if ccmd > clim: ccmd = clim
            elif batt_soc > 0.97*bkwh and bcmd < 0:
                sh = bcmd
                bcmd = 0.0
                ccmd += sh
                if ccmd < -clim: ccmd = -clim
        if ckwh > 1e-9:
            if cap_soc < 0.02*ckwh and ccmd > 0:
                sh = ccmd
                ccmd = 0.0
                bcmd += sh
                if bcmd > blim: bcmd = blim
            elif cap_soc > 0.98*ckwh and ccmd < 0:
                sh = ccmd
                ccmd = 0.0
                bcmd += sh
                if bcmd < -blim: bcmd = -blim
        return {"burner_w": 0.0, "battery_w": float(bcmd), "cap_w": float(ccmd)}
