import math

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 10.0, "cap_kw": 3000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.vel = 0.0
        self.slow = None
        self.prev_fac = None
        self.events = {}
        self.rec = 0.0  # recovery power W, + = discharge cap

    def step(self, obs):
        t = float(obs.get("t", 0.0))
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        fac = float(obs["facility_w"])
        gpu = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", gpu))
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        cap_kwh = float(obs.get("design", {}).get("cap_kwh", DESIGN["cap_kwh"]) or 0.0)
        cap_kw = float(obs.get("design", {}).get("cap_kw", DESIGN["cap_kw"]) or 0.0)
        cap_soc = float(obs.get("cap_soc_kwh", 0.5 * cap_kwh))

        # remember announced events
        for e in obs.get("events", []) or []:
            try:
                key = (e.get("kind"), float(e.get("t", 0.0)))
                self.events[key] = e
            except Exception:
                pass

        if self.target is None:
            self.target = fac
            self.slow = fac
            self.prev_fac = fac

        # slow level: low-pass of facility (tau 12 s -> strong attenuation at 0.117 Hz)
        # reset on a large observed jump so post-event target can ramp from old level
        if self.prev_fac is not None and abs(fac - self.prev_fac) > 8.0e5:
            self.slow = fac
        else:
            tau = 12.0
            a = 1.0 - math.exp(-dt / tau)
            self.slow += (fac - self.slow) * a

        TRAIN = 11.116e6
        IDLE = 4.285e6
        vmax = 0.0165 * nameplate  # W/s, below 0.02 limit

        D = self.slow
        # nearest future / recent event logic
        best_up = None
        best_down_recent = None
        for (kind, te), e in list(self.events.items()):
            if kind in ("job_start", "pause_end"):
                if 0.0 <= te - t < 95.0:
                    if best_up is None or te < best_up:
                        best_up = te
            if kind in ("job_end", "pause_start"):
                if 0.0 <= t - te < 90.0:
                    if best_down_recent is None or te > best_down_recent:
                        best_down_recent = te
        if best_up is not None:
            dist = TRAIN - self.target
            tte = best_up - t
            # start ramping only when needed (plus 3 s smoothing lead)
            if dist > 0.0 and tte <= dist / vmax + 3.0:
                D = TRAIN
            elif dist <= 0.0:
                D = TRAIN
        if best_down_recent is not None:
            D = IDLE if IDLE < self.slow + 2.0e5 else self.slow

        # smooth second-order tracker for target: velocity + accel limits
        amax = vmax / 1.5
        des_vel = (D - self.target) / 2.0
        if des_vel > vmax:
            des_vel = vmax
        elif des_vel < -vmax:
            des_vel = -vmax
        dv = des_vel - self.vel
        lim = amax * dt
        if dv > lim:
            dv = lim
        elif dv < -lim:
            dv = -lim
        self.vel += dv
        self.target += self.vel * dt

        # supercap SoC recentring: discharge/charge slowly when away from 50%
        if cap_kwh > 0.0:
            err_kwh = cap_soc - 0.5 * cap_kwh
            des_rec = err_kwh * 12000.0  # W: ~kWh*12 kW/kWh scaled to W (12 kW per kWh)
            # cap recovery power at 200 kW
            if des_rec > 2.0e5:
                des_rec = 2.0e5
            elif des_rec < -2.0e5:
                des_rec = -2.0e5
        else:
            des_rec = 0.0
        # ramp recovery at 50 kW/s to avoid steps
        dr = des_rec - self.rec
        rlim = 5.0e4 * dt
        if dr > rlim:
            dr = rlim
        elif dr < -rlim:
            dr = -rlim
        self.rec += dr

        # desired grid is target minus recovery discharge
        desired_grid = self.target - self.rec
        C = fac - desired_grid  # storage discharge - burner needed = C

        burner_max = gpu_max - gpu
        if burner_max < 0.0:
            burner_max = 0.0
        cap_max_w = cap_kw * 1000.0 if cap_kw < 1.0e5 else cap_kw
        # DESIGN cap_kw is in kW per spec (battery_kw etc); plant expects W commands.
        # obs design echoes DESIGN values; spec says cap_kw <= 1800*cap_kwh with kW units.
        # So conversion above: cap_kw value is kW -> *1000.
        burner = 0.0
        cap = 0.0

        if cap_kwh <= 0.0:
            cap_max_w = 0.0

        if C >= 0.0:
            cap = C if C < cap_max_w else cap_max_w
            # if SoC nearly empty, plant clips; nothing else can reduce grid
        else:
            neg = -C
            if neg <= 0.75 * cap_max_w:
                cap = -neg
            else:
                # large sustained offset: supercap takes first slice, burner the rest
                if cap_soc > 0.92 * cap_kwh:
                    charge = 0.0
                else:
                    charge = neg if neg < cap_max_w else cap_max_w
                cap = -charge
                burner = neg - charge
                if burner > burner_max:
                    extra = burner - burner_max
                    burner = burner_max
                    cap -= extra  # charge more to compensate

        if burner < 0.0:
            burner = 0.0
        elif burner > burner_max:
            burner = burner_max
        if cap > cap_max_w:
            cap = cap_max_w
        elif cap < -cap_max_w:
            cap = -cap_max_w

        self.prev_fac = fac
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
