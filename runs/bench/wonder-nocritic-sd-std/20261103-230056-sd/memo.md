# Grid interconnection memo — Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

Run `20261103-230056-sd` (live run, 20261103-230056). Overall verdict for the selected design: **PASS** (iteration 7, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 9.645 MW (range 3.497–13.501 MW).
- Simulated 1626.6 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 1.18% | 1.69x | PASS |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 0.05% | 9.39x | PASS |
| Peak-to-trough swing | no limit stated | 11.25% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 0.57% | 17.66x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> The facility's net demand at the point of interconnection shall not change by more than '2 percent of nameplate per second', measured as the change between any two instants one second apart. Power fluctuations inside the '0.1 Hz to 20 Hz' band are of particular concern... The root-mean-square value of the facility's demand, after removing content outside this band, shall not exceed '0.5 percent of nameplate' when evaluated over any '60-second' window. the facility owner will not accept a mitigation that increases total energy drawn from the grid by more than '10 percent' compared with operating without mitigation, after accounting for any energy left in on-site storage. All limits are expressed relative to the facility's 'contracted nameplate demand'.

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text; swing_max_frac set to null and swing_window_s omitted per do-not-invent rule. Ramp window interpreted as 1 s from 'between any two instants one second apart'. All limits are relative to contracted nameplate demand (13.763 MW) as stated in Scope.

## 3. Selected mitigation (iteration 7, in plain English)

- Facility battery: 800.0 kWh at 1600 kW. Supercapacitor bank: 65.0 kWh at 8500 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.281–0.5 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.113–0.543, pinned 0.0 of the time. Worst ramp at within 20 s of job_start (t=66.0); worst band window at within 20 s of pause_start (t=1203.0).
- Scheduler events in this run (all published to the controller in advance):
- job_start at t=66.0 s (announced 0.0 s)
- pause_start at t=149.4 s (announced 59.4 s)
- pause_end at t=159.0 s (announced 69.0 s)
- pause_start at t=221.2 s (announced 131.2 s)
- pause_end at t=230.8 s (announced 140.8 s)
- pause_start at t=424.0 s (announced 334.0 s)
- pause_end at t=433.4 s (announced 343.4 s)
- pause_start at t=585.4 s (announced 495.4 s)
- pause_end at t=616.2 s (announced 526.2 s)
- pause_start at t=1126.2 s (announced 1036.2 s)
- pause_end at t=1155.4 s (announced 1065.4 s)
- pause_start at t=1164.2 s (announced 1074.2 s)
- pause_end at t=1194.2 s (announced 1104.2 s)
- pause_start at t=1203.0 s (announced 1113.0 s)
- pause_end at t=1214.2 s (announced 1124.2 s)
- pause_start at t=1223.0 s (announced 1133.0 s)
- pause_end at t=1234.2 s (announced 1144.2 s)
- pause_start at t=1243.0 s (announced 1153.0 s)
- pause_end at t=1254.2 s (announced 1164.2 s)
- pause_start at t=1263.0 s (announced 1173.0 s)
- pause_end at t=1274.2 s (announced 1184.2 s)
- pause_start at t=1283.0 s (announced 1193.0 s)
- pause_end at t=1294.2 s (announced 1204.2 s)
- pause_start at t=1303.0 s (announced 1213.0 s)
- pause_end at t=1314.0 s (announced 1224.0 s)
- pause_start at t=1322.8 s (announced 1232.8 s)
- pause_end at t=1334.0 s (announced 1244.0 s)
- pause_start at t=1342.8 s (announced 1252.8 s)
- pause_end at t=1354.0 s (announced 1264.0 s)
- pause_start at t=1362.8 s (announced 1272.8 s)
- pause_end at t=1373.8 s (announced 1283.8 s)
- pause_start at t=1382.8 s (announced 1292.8 s)
- pause_end at t=1393.8 s (announced 1303.8 s)
- pause_start at t=1402.6 s (announced 1312.6 s)
- pause_end at t=1413.8 s (announced 1323.8 s)
- pause_start at t=1422.6 s (announced 1332.6 s)
- pause_end at t=1433.8 s (announced 1343.8 s)
- job_end at t=1460.2 s (announced 1370.2 s)
- Designer's own account of this iteration (their words, not independently verified): Keep exact passing dynamics (wn=0.06, 15s split) but shrink battery 900->800kWh/1600kW and cap 75->65kWh/8.5MW, both still above observed absolute SoC excursions. Slightly stronger SoC bias (cap 9000, battery 400) for faster recentring between clustered events.
- Vision critic's reading of the simulated plots: —

## 4. Cost

- Wasted energy: 0.57% of site energy ($28,709/yr at the assumed energy price).
- Storage capex annualised: $95,500/yr.
- **Total: $124,209/yr.**
- Fixed GPU power floor baseline (floor 0.96 of TDP): FAIL at $1,930,692/yr.
- Tuned classical baseline (500 designs tried): best passes at $301,255/yr.

## 5. Method and limitations

- Measured: the power trace (NREL/NLR, CC BY 4.0, see data/README.md).
- Assumed: that the whole cluster swings in lockstep (the worst case, and
  what the 16 measured nodes do), a constant non-GPU load of 20% of GPU
  nameplate, storage costs and efficiencies.
- Limited: the measurement is 5 Hz, so it holds no real content above
  2.5 Hz. The nlr+fast scenario adds a labelled synthetic sub-second
  compute/communicate wave to exercise the rest of the band.
- Illustrative: both specs in specs/ were written for this project in the
  shape of a real utility requirement. They are not a real tariff.
- Sandbox: model code is AST-checked against an import allow-list and run
  in an isolated child process with CPU and memory limits. That is defence
  in depth for a research tool, not a security boundary.

All compliance numbers above come from the deterministic verifier, not from a model: only it can say pass. Dollar figures use the planning assumptions in `flatline/plant.py`.

## Appendix A. Selected controller (iteration 7)

```python
import math

DESIGN = {"battery_kwh": 800, "battery_kw": 1600, "cap_kwh": 65, "cap_kw": 8500}

class Controller:
    def __init__(self):
        self.G = None
        self.Gv = 0.0
        self.bat_lp = 0.0
        self.wn = 0.06
        self.lead = 18.0
        self.bat_kwh = 800.0
        self.bat_kw_w = 1600000.0
        self.cap_kwh = 65.0
        self.cap_kw_w = 8500000.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        if self.G is None:
            self.G = fac
            self.Gv = 0.0

        u = fac
        events = obs.get("events") or []
        best_dt = None
        best_kind = None
        for ev in events:
            try:
                te = float(ev.get("t", 1e18)); kind = ev.get("kind", "")
            except Exception:
                continue
            dte = te - t
            if -2.0 <= dte <= self.lead and (best_dt is None or dte < best_dt):
                best_dt = dte; best_kind = kind
        if best_kind in ("job_start", "pause_end"):
            pred = 0.8076 * nameplate
            if pred > u: u = pred
        elif best_kind in ("job_end", "pause_start"):
            pred = 0.3115 * nameplate
            if pred < u: u = pred

        acc = self.wn*self.wn*(u - self.G) - 2.0*self.wn*self.Gv
        self.Gv += acc * dt
        vmax = 200000.0
        if self.Gv > vmax: self.Gv = vmax
        elif self.Gv < -vmax: self.Gv = -vmax
        self.G += self.Gv * dt
        if self.G < 0.0: self.G = 0.0
        elif self.G > nameplate: self.G = nameplate

        soc_c = float(obs.get("cap_soc_kwh", 0.5*self.cap_kwh))
        soc_b = float(obs.get("battery_soc_kwh", 0.5*self.bat_kwh))
        err_c = soc_c - 0.5*self.cap_kwh
        err_b = soc_b - 0.5*self.bat_kwh
        bias = -9000.0*err_c - 400.0*err_b
        if bias > 350000.0: bias = 350000.0
        elif bias < -350000.0: bias = -350000.0
        g_eff = self.G + bias

        D = fac - g_eff
        alpha = dt / (15.0 + dt)
        self.bat_lp += (D - self.bat_lp) * alpha
        bat = self.bat_lp
        if err_c < -0.25*self.cap_kwh and D > bat:
            bat = D if D < self.bat_kw_w else self.bat_kw_w
        if bat > self.bat_kw_w: bat = self.bat_kw_w
        elif bat < -self.bat_kw_w: bat = -self.bat_kw_w
        if soc_b < 0.05*self.bat_kwh and bat > 0.0: bat = 0.0
        if soc_b > 0.95*self.bat_kwh and bat < 0.0: bat = 0.0

        cap = D - bat
        if cap > self.cap_kw_w: cap = self.cap_kw_w
        elif cap < -self.cap_kw_w: cap = -self.cap_kw_w
        if soc_c < 0.03*self.cap_kwh and cap > 0.0: cap = 0.0
        if soc_c > 0.97*self.cap_kwh and cap < 0.0: cap = 0.0

        rem = D - bat - cap
        burner = -rem if rem < 0.0 else 0.0
        return {"burner_w": float(burner), "battery_w": float(bat), "cap_w": float(cap)}
```

## Appendix B. Full utility text, as given to the spec reader

```
# Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

> Illustrative requirements written for this project. They follow the structure of the
> example utility specification discussed in *Power Stabilization for AI Training
> Datacenters* (arXiv:2508.14318) and the large-load concerns raised by NERC in 2025–2026.
> They are **not** a real utility's tariff. Swap in a real document and the agent re-reads it.

## 1. Scope
These requirements apply to any facility whose load is dominated by synchronized
computation (for example, AI model training) and that is connected at transmission level.
All limits are expressed relative to the facility's **contracted nameplate demand**.

## 2. Ramp rate
The facility's net demand at the point of interconnection shall not change by more than
**2 percent of nameplate per second**, measured as the change between any two instants
one second apart. This applies at all times, including job start-up and shutdown.

## 3. Oscillation
Power fluctuations inside the **0.1 Hz to 20 Hz** band are of particular concern because
they can excite electromechanical modes on the system. The root-mean-square value of the
facility's demand, after removing content outside this band, shall not exceed
**0.5 percent of nameplate** when evaluated over any **60-second** window.

## 4. Owner's efficiency constraint
In addition, the facility owner will not accept a mitigation that increases total energy
drawn from the grid by more than **10 percent** compared with operating without
mitigation, after accounting for any energy left in on-site storage.

## 5. Means of compliance
Any combination of on-site energy storage, workload power management, and controls may
be used, provided training throughput is not reduced.
```
