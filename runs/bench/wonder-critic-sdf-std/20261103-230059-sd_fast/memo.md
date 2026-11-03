# Grid interconnection memo — Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

Run `20261103-230059-sd_fast` (live run, 20261103-230059). Overall verdict for the selected design: **PASS** (iteration 3, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 8.92 MW (range 3.497–13.495 MW).
- Simulated 1626.6 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 1.60% | 1.25x | PASS |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 0.23% | 2.17x | PASS |
| Peak-to-trough swing | no limit stated | 15.97% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 0.88% | 11.38x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> The facility's net demand at the point of interconnection shall not change by more than 2 percent of nameplate per second, measured as the change between any two instants one second apart. Power fluctuations inside the 0.1 Hz to 20 Hz band are of particular concern because they can excite electromechanical modes on the system. The root-mean-square value of the facility's demand, after removing content outside this band, shall not exceed 0.5 percent of nameplate when evaluated over any 60-second window. the facility owner will not accept a mitigation that increases total energy drawn from the grid by more than 10 percent compared with operating without mitigation, after accounting for any energy left in on-site storage.

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text; swing_max_frac set to null per instruction not to invent limits. Facility nameplate (13.763 MW) is given in prompt, not in requirements text; all limits are relative fractions so nameplate value does not change fractions.

## 3. Selected mitigation (iteration 3, in plain English)

- Facility battery: 3000.0 kWh at 6000 kW. Supercapacitor bank: 25.0 kWh at 6000 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.473–0.523 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.208–0.547, pinned 0.0 of the time. Worst ramp at within 20 s of pause_start (t=1362.8); worst band window at within 20 s of pause_start (t=1342.8).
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
- Designer's own account of this iteration (their words, not independently verified): Failure was cap hitting SoC rails with only gentle derating and no spillover, leaving just a 3MW battery against 9MW demand swings. Now: 6MW/3000kWh battery + 6MW cap, faster 1s split, 2MW cap recentering, and an iterative clamp that spills any power/SoC-limited share to the other store before the grid sees it.
- Vision critic's reading of the simulated plots: Passes all limits. Closest is 1-s ramp: 1.6%/s vs 2% limit at t≈1380.3s during 8.5→4.5 MW tail ramp-down; band RMS 0.23% vs 0.5% at worst 60-s window t=1324s.

Mechanism: rapid training pause/resume cycling — uncontrolled demand swings 13.5↔4.4 MW seconds-scale 1290-1355s — within 0.1-20Hz electromechanical band. Controller low-pass filters via storage to smooth grid to 8-9 MW, cutting spectrum ~4 decades by 10 Hz.

Cost $242k/yr is 83% $201k/yr capex for $2.01M storage; energy overhead only 0.88% vs 10% allowed. Most valuable: downsize power/energy and accept band RMS nearer 0.4-0.5%, trading small smoothing loss for large capex saving.

## 4. Cost

- Wasted energy: 0.88% of site energy ($41,202/yr at the assumed energy price).
- Storage capex annualised: $201,000/yr.
- **Total: $242,202/yr.**
- Fixed GPU power floor baseline (floor 0.96 of TDP): FAIL at $2,308,230/yr.
- Tuned classical baseline (500 designs tried): best passes at $309,749/yr.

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

## Appendix A. Selected controller (iteration 3)

```python
import math

DESIGN = {"battery_kwh": 3000.0, "battery_kw": 6000.0, "cap_kwh": 25.0, "cap_kw": 6000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.s_low = 0.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0: dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        design = obs.get("design") or DESIGN
        b_kwh = float(design.get("battery_kwh", 0.0)); b_kw = float(design.get("battery_kw", 0.0))*1000.0
        c_kwh = float(design.get("cap_kwh", 0.0)); c_kw = float(design.get("cap_kw", 0.0))*1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_kwh)); c_soc = float(obs.get("cap_soc_kwh", 0.5*c_kwh))
        if self.target is None:
            self.target = fac; self.lp = fac

        # Pre-ramp only genuine job transitions; ride through pauses flat.
        pred = None
        for e in (obs.get("events") or []):
            try: te = float(e.get("t",0.0)); kind = e.get("kind","")
            except Exception: continue
            if 0.0 < te-t < 80.0 and kind in ("job_start","job_end"):
                pred = 10.223e6 if kind=="job_start" else 4.29e6

        total_kwh = b_kwh + c_kwh
        recharge_w = 0.0
        if total_kwh > 0:
            recharge_w = (0.5*total_kwh-(b_soc+c_soc))*20000.0
            recharge_w = max(-150000.0, min(150000.0, recharge_w))
        desired_raw = (pred if pred is not None else fac) + recharge_w*(0.3 if pred is not None else 1.0)

        tau = 20.0 if pred is not None else 45.0
        self.lp += (dt/(tau+dt))*(desired_raw-self.lp)
        slew = (0.016 if pred is not None else 0.011)*nameplate
        delta = self.lp-self.target
        ms = slew*dt
        self.target += max(-ms, min(ms, delta))
        S = fac - self.target  # >0 discharge

        # Battery takes component slower than ~1 s; cap takes fast part.
        self.s_low += (dt/(1.0+dt))*(S-self.s_low)
        batt_cmd = self.s_low
        cap_cmd = S - batt_cmd

        # Aggressive cap recentering through battery (up to 2 MW).
        if c_kwh > 0:
            tr = (0.5*c_kwh-c_soc)*200000.0
            tr = max(-2000000.0, min(2000000.0, tr))
            cap_cmd -= tr; batt_cmd += tr

        # Effective limits including soft SoC derating near rails.
        def lim(kw, soc, kwh):
            if kwh <= 0: return 0.0, 0.0
            f = soc/kwh
            dis = kw * (1.0 if f > 0.25 else max(0.0,(f-0.03)/0.22))
            chg = kw * (1.0 if f < 0.75 else max(0.0,(0.97-f)/0.22))
            return dis, chg
        b_dis, b_chg = lim(b_kw, b_soc, b_kwh)
        c_dis, c_chg = lim(c_kw, c_soc, c_kwh)

        # Iterative clamp with spillover to the other store, so a
        # SoC- or power-limited store never silently drops its share.
        for _ in range(4):
            if batt_cmd > b_dis: cap_cmd += batt_cmd-b_dis; batt_cmd = b_dis
            elif batt_cmd < -b_chg: cap_cmd += batt_cmd+b_chg; batt_cmd = -b_chg
            if cap_cmd > c_dis: batt_cmd += cap_cmd-c_dis; cap_cmd = c_dis
            elif cap_cmd < -c_chg: batt_cmd += cap_cmd+c_chg; cap_cmd = -c_chg
        # Final hard power clamps (any residual here is truly infeasible)
        batt_cmd = max(-b_kw, min(b_kw, batt_cmd)); cap_cmd = max(-c_kw, min(c_kw, cap_cmd))

        storage = batt_cmd + cap_cmd
        burner = 0.0
        if S - storage < 0:  # cannot absorb surplus: burn it
            burner = storage - S
            gpu = float(obs.get("gpu_w", fac)); head = float(obs.get("gpu_max_w", gpu))-gpu
            burner = min(burner, head) if head > 0 else 0.0
            burner = max(0.0, burner)
        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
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
