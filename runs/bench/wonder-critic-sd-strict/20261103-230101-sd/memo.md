# Grid interconnection memo — Weak-Grid Interconnection Annex — Oscillation-Sensitive Area (ILLUSTRATIVE)

Run `20261103-230101-sd` (live run, 20261103-230101). Overall verdict for the selected design: **PASS** (iteration 7, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 9.645 MW (range 3.497–13.501 MW).
- Simulated 1626.6 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 0.53% | 1.88x | PASS |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 0.04% | 6.78x | PASS |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 5.27% | 1.52x | PASS |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 1.39% | 4.32x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> 1. Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals, at all times. 2. Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity. 3. Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity. 4. The customer has stated that mitigation may not raise annual energy consumption by more than six percent.

Ambiguities and how they were resolved: No ambiguities; all limits explicitly stated. Contracted capacity taken as facility nameplate 13.763 MW per user instruction.

## 3. Selected mitigation (iteration 7, in plain English)

- Facility battery: 500.0 kWh at 1000 kW. Supercapacitor bank: 25.0 kWh at 9000 kW.
- Power floor use: the burner supplies 1.01% of site energy (mean 0.097 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.431–0.529 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.055–0.986, pinned 0.0 of the time. Worst ramp at within 20 s of job_end (t=1460.2); worst band window at within 20 s of pause_start (t=1223.0).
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
- Designer's own account of this iteration (their words, not independently verified): Same control; downsize to battery 500kWh/1000kW and cap 25kWh/9000kW since observed SOC swings used only ~57kWh battery and ~27kWh cap. Capex 780k->540k.
- Vision critic's reading of the simulated plots: Passes all four.

Tightest is 10-s swing 5.27% vs 8% limit at 1460.4s, then ramp 0.53%/s vs 1%/s at 1461.28s. Band RMS 0.04% vs 0.25% - 6.8x margin. Overhead +1.39% vs 6%.

Mechanism: repeated ~9 MW compute on/off steps, 4.3 MW pause to ~13.5 MW, e.g. 1192s, 1204s, 1211-1223s in t=1212s zoom. Controller low-passes to slow grid ramp 7.7 to 10.6 MW over 60s, filling deficit with buffer/burner.

Cut cost: allow faster grid tracking within swing/ramp headroom. Overhead has 4.6% headroom, band 6.8x. Downsize $540k capex ($54k/yr) and $70,475/yr energy, total $124,475/yr.

## 4. Cost

- Wasted energy: 1.39% of site energy ($70,475/yr at the assumed energy price).
- Storage capex annualised: $54,000/yr.
- **Total: $124,475/yr.**
- Fixed GPU power floor baseline (floor 0.97 of TDP): FAIL at $1,985,366/yr.
- Tuned classical baseline (500 designs tried): no passing design.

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

DESIGN = {"battery_kwh": 500.0, "battery_kw": 1000.0, "cap_kwh": 25.0, "cap_kw": 9000.0}

class Controller:
    def __init__(self):
        self.grid_ref = None

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        gpu = float(obs.get("gpu_w", fac))
        gpu_max = float(obs.get("gpu_max_w", gpu))
        idle = 4.272e6
        train = 11.116e6
        delta_level = train - idle

        evs = []
        for ev in obs.get("events", []):
            try:
                evs.append((float(ev["t"]), ev["kind"]))
            except Exception:
                pass
        evs.sort()
        skip = [False] * len(evs)
        for i in range(len(evs)):
            if evs[i][1] == "pause_start":
                for j in range(i + 1, len(evs)):
                    if evs[j][1] == "pause_end":
                        if evs[j][0] - evs[i][0] < 20.0:
                            skip[i] = True
                            skip[j] = True
                        break
                    if evs[j][1] == "pause_start":
                        break

        Tr = 150.0
        traj = idle
        for idx in range(len(evs)):
            if skip[idx]:
                continue
            et, kind = evs[idx]
            if kind == "job_start" or kind == "pause_end":
                d = delta_level
            elif kind == "job_end" or kind == "pause_start":
                d = -delta_level
            else:
                continue
            x = (t - (et - 0.5 * Tr)) / Tr
            if x <= 0.0:
                s = 0.0
            elif x >= 1.0:
                s = 1.0
            else:
                s = 0.5 - 0.5 * math.cos(math.pi * x)
            traj += d * s

        design = obs.get("design", DESIGN)
        bkwh = float(design.get("battery_kwh", 500.0))
        ckwh = float(design.get("cap_kwh", 25.0))
        bkw = float(design.get("battery_kw", 1000.0)) * 1000.0
        ckw = float(design.get("cap_kw", 9000.0)) * 1000.0
        bsoc = float(obs.get("battery_soc_kwh", 0.5 * bkwh))
        csoc = float(obs.get("cap_soc_kwh", 0.5 * ckwh))
        bfrac = bsoc / bkwh if bkwh > 0 else 0.5
        cfrac = csoc / ckwh if ckwh > 0 else 0.5

        excess_kwh = (bsoc - 0.5 * bkwh) + (csoc - 0.5 * ckwh)
        corr = -2000.0 * excess_kwh
        if corr > 250000.0: corr = 250000.0
        elif corr < -250000.0: corr = -250000.0
        desired = traj + corr

        if self.grid_ref is None:
            self.grid_ref = traj
        max_step = 85000.0 * dt
        diff = desired - self.grid_ref
        if diff > max_step:
            self.grid_ref += max_step
        elif diff < -max_step:
            self.grid_ref -= max_step
        else:
            self.grid_ref = desired
        target = self.grid_ref

        C = fac - target
        headroom = gpu_max - gpu
        if headroom < 0.0: headroom = 0.0

        burner = 0.0
        if C < 0.0:
            A = -C
            avail_b = bkw if bfrac < 0.985 else 0.0
            avail_c = ckw if cfrac < 0.985 else 0.0
            avail = avail_b + avail_c
            if A > avail:
                burner = A - avail
                if burner > headroom: burner = headroom
        S = C + burner

        batt = S
        if batt > bkw: batt = bkw
        elif batt < -bkw: batt = -bkw
        cap = S - batt
        if cap > ckw: cap = ckw
        elif cap < -ckw: cap = -ckw

        if cfrac > 0.55 and bfrac < 0.85:
            tr = (cfrac - 0.5) * ckwh * 3600000.0 / 30.0
            if tr > 700000.0: tr = 700000.0
            room_b = batt + bkw
            room_c = ckw - cap
            if room_b < tr: tr = room_b
            if room_c < tr: tr = room_c
            if tr > 0.0:
                cap += tr
                batt -= tr
        elif cfrac < 0.45 and bfrac > 0.15:
            tr = (0.5 - cfrac) * ckwh * 3600000.0 / 30.0
            if tr > 700000.0: tr = 700000.0
            room_b = bkw - batt
            room_c = cap + ckw
            if room_b < tr: tr = room_b
            if room_c < tr: tr = room_c
            if tr > 0.0:
                batt += tr
                cap -= tr

        if bsoc <= 0.003 * max(bkwh, 1.0) and batt > 0: batt = 0.0
        if bsoc >= 0.997 * max(bkwh, 1.0) and batt < 0: batt = 0.0
        if csoc <= 0.003 * max(ckwh, 1.0) and cap > 0: cap = 0.0
        if csoc >= 0.997 * max(ckwh, 1.0) and cap < 0: cap = 0.0

        resid = S - (batt + cap)
        if resid < 0.0:
            hr = headroom - burner
            if hr > 0.0:
                extra = -resid
                if extra > hr: extra = hr
                burner += extra
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
```

## Appendix B. Full utility text, as given to the spec reader

```
# Weak-Grid Interconnection Annex — Oscillation-Sensitive Area (ILLUSTRATIVE)

> Illustrative, not a real utility document. A tighter variant used to show the agent
> re-designing for a different requirement set.

This annex applies to large computational loads interconnecting in an area with known
low-frequency inter-area modes.

1. Net demand shall not change faster than **one percent of contracted capacity per
   second**, assessed over one-second intervals, at all times.
2. Over any sixty-second period, the RMS of demand fluctuations between **0.05 Hz and
   15 Hz** shall remain at or below **a quarter of one percent** of contracted capacity.
3. Within any **ten-second** interval, demand shall not swing peak-to-trough by more than
   **eight percent** of contracted capacity.
4. The customer has stated that mitigation may not raise annual energy consumption by
   more than **six percent**.
```
