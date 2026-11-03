"""Hand-written feasibility check, used only by the test-suite.

It is never shown to the agent. Its job is to prove the default spec is achievable, so a
failing agent run means the agent failed rather than the spec being impossible.
"""

DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 8.0, "cap_kw": 8000.0}


class Controller:
    def __init__(self):
        self.R = None          # grid reference the site will draw
        self.level = None      # slow estimate of the training-time demand
        self.mode = "idle"

    def step(self, obs):
        dt, pn = obs["dt"], obs["nameplate_w"]
        fac, t = obs["facility_w"], obs["t"]
        rate = 0.012 * pn      # stay well inside a 2%/s ramp limit
        if self.R is None:
            self.R = fac
            self.level = fac
        ev = {e["kind"]: e["t"] for e in obs["events"]}
        busy_level = obs["gpu_max_w"] * 0.90 + obs["base_w"]
        # Desired reference.
        if "job_start" in ev and t < ev["job_start"]:
            lead = (busy_level - fac) / rate + 3.0
            want = busy_level if t >= ev["job_start"] - lead else fac
            self.mode = "prestart"
        elif "job_end" in ev and t >= ev["job_end"]:
            want = fac
            self.mode = "post"
        else:
            if self.mode == "prestart":
                self.level = busy_level
                self.t_train = t
            # hold the expected training level through the warm-up stutter
            if t - getattr(self, "t_train", -1e9) > 60.0:
                self.level += dt / 60.0 * (fac - self.level)
            want = self.level
            self.mode = "train"
        d = obs["design"]
        if d["cap_kwh"] > 0:   # keep the supercap near half charge
            want += 0.15 * pn * (0.5 - obs["cap_soc_kwh"] / d["cap_kwh"])
        step = rate * dt
        self.R += max(-step, min(step, want - self.R))
        resid = fac - self.R           # >0: site above reference -> discharge cap
        cap_lim = d["cap_kw"] * 1000.0
        cap = max(-cap_lim, min(cap_lim, resid))
        burner = max(0.0, -(resid - cap))  # whatever the cap could not absorb
        # If the cap is nearly full, burn instead of charging.
        if cap < 0 and obs["cap_soc_kwh"] > 0.95 * d["cap_kwh"]:
            burner += -cap
            cap = 0.0
        return {"burner_w": burner, "cap_w": cap}
