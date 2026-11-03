# Grid interconnection memo — Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

Run `20261103-230106-sd` (live run, 20261103-230106). Overall verdict for the selected design: **PASS** (iteration 4, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 9.645 MW (range 3.497–13.501 MW).
- Simulated 1626.6 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 1.35% | 1.48x | PASS |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 0.21% | 2.41x | PASS |
| Peak-to-trough swing | no limit stated | 12.49% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 0.56% | 18.02x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> The facility's net demand at the point of interconnection shall not change by more than **2 percent of nameplate per second**, measured as the change between any two instants one second apart. Power fluctuations inside the **0.1 Hz to 20 Hz** band are of particular concern because they can excite electromechanical modes on the system. The root-mean-square value of the facility's demand, after removing content outside this band, shall not exceed **0.5 percent of nameplate** when evaluated over any **60-second** window. the facility owner will not accept a mitigation that increases total energy drawn from the grid by more than **10 percent** compared with operating without mitigation

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text; swing_max_frac set to null per instruction not to invent limits. All other values are explicitly stated.

## 3. Selected mitigation (iteration 4, in plain English)

- Facility battery: 2400.0 kWh at 4800 kW. Supercapacitor bank: 55.0 kWh at 9000 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.386–0.502 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.292–0.546, pinned 0.0 of the time. Worst ramp at steady training; worst band window at within 20 s of job_end (t=1460.2).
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
- Designer's own account of this iteration (their words, not independently verified): Legal battery sizing (4800kW = 2C of 2400kWh) so no C-rate clipping; battery now has enough power to carry most of a 6.85MW transition, cap (55kWh/9MW) carries step transients and the 0.117Hz oscillation via a 4s battery low-pass split, plus battery-to-cap SoC transfer to re-centre the cap without disturbing the grid.
- Vision critic's reading of the simulated plots: Passes all limits.

Closest is 1-s ramp: 0.0135 frac/s at ~647s vs 0.02 limit, 1.48x margin. Band RMS 0.21% vs 0.50% at worst 60-s window t=1450s, 2.41x margin.

Mechanism: 1420-1465s repeated pause on/off steps demand 13.5 <-> 4.4 MW in 1-2s, e.g. drops at ~1428, 1443, 1460s. Controller low-pass filters to ~8-9 MW slowly falling grid draw, killing 0.1-20 Hz content - see spectrum drop.

Overhead only 0.55% vs 10% allowed.

Cost $214k/yr is $186k/yr capex on $1.86M vs $28k/yr energy. Most valuable: downsize storage power/energy to ride closer to limits.

## 4. Cost

- Wasted energy: 0.56% of site energy ($28,134/yr at the assumed energy price).
- Storage capex annualised: $186,000/yr.
- **Total: $214,134/yr.**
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

## Appendix A. Selected controller (iteration 4)

```python
import math

DESIGN = {"battery_kwh": 2400, "battery_kw": 4800, "cap_kwh": 55, "cap_kw": 9000}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.base = None
        self.seen = set()
        self.trans = []
        self.batt_lp = 0.0
        self.cap_kwh = 55.0
        self.batt_kwh = 2400.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0:
            dt = 0.02
        t = float(obs["t"])
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        cap_kw_w = 9000000.0
        batt_kw_w = 4800000.0

        if self.target is None:
            self.target = fac
            self.lp = fac
            self.base = fac

        tau_lp = 15.0
        a = dt / (tau_lp + dt)
        self.lp += a * (fac - self.lp)

        for e in obs.get("events", []) or []:
            try:
                kind = e["kind"]; te = float(e["t"])
            except Exception:
                continue
            key = (kind, te)
            if key in self.seen:
                continue
            self.seen.add(key)
            if kind in ("job_start", "pause_end"):
                delta = 6.85e6
            elif kind in ("job_end", "pause_start"):
                delta = -6.85e6
            else:
                continue
            self.trans.append([te, delta])
        self.trans.sort(key=lambda d: d[0])

        D = 60.0
        half = 0.5 * D
        while self.trans and t >= self.trans[0][0] + half:
            self.base += self.trans[0][1]
            self.trans.pop(0)

        frozen = bool(self.trans) and (t >= self.trans[0][0] - half)
        if not frozen:
            self.base = self.lp
            plan = self.lp
        else:
            plan = self.base
            for te, delta in self.trans:
                s = (t - (te - half)) / D
                if s <= 0.0:
                    continue
                elif s >= 1.0:
                    plan += delta
                else:
                    plan += delta * s * s * (3.0 - 2.0 * s)
            lo = float(obs.get("base_w", 2.294e6)) * 0.85
            hi = nameplate * 0.93
            if plan < lo:
                plan = lo
            elif plan > hi:
                plan = hi

        cap_soc = float(obs.get("cap_soc_kwh", 0.5 * self.cap_kwh))
        batt_soc = float(obs.get("battery_soc_kwh", 0.5 * self.batt_kwh))
        # Grid-target shift to keep stores away from rails (slow, gentle).
        adj = -8000.0 * (cap_soc - 0.5 * self.cap_kwh) - 200.0 * (batt_soc - 0.5 * self.batt_kwh)
        if adj > 500000.0:
            adj = 500000.0
        elif adj < -500000.0:
            adj = -500000.0
        plan += adj

        slew = 0.0135 * nameplate
        max_step = slew * dt
        diff = plan - self.target
        if diff > max_step:
            diff = max_step
        elif diff < -max_step:
            diff = -max_step
        self.target += diff

        need = fac - self.target  # discharge(+) - charge(-) required

        # Battery takes slow component (tau 4 s): transitions yes, 0.117 Hz mostly no.
        ab = dt / (4.0 + dt)
        self.batt_lp += ab * (need - self.batt_lp)
        batt = self.batt_lp
        if batt > batt_kw_w:
            batt = batt_kw_w
        elif batt < -batt_kw_w:
            batt = -batt_kw_w

        # Transfer between stores to re-centre the cap without touching the grid:
        # cap below target -> battery discharges more, cap charges (cap cmd down).
        transfer = (0.5 * self.cap_kwh - cap_soc) * 30000.0
        if transfer > 800000.0:
            transfer = 800000.0
        elif transfer < -800000.0:
            transfer = -800000.0
        batt += transfer
        if batt > batt_kw_w:
            batt = batt_kw_w
        elif batt < -batt_kw_w:
            batt = -batt_kw_w

        cap = need - batt
        burner = 0.0

        # If cap command exceeds its power, push the excess onto the battery.
        if cap > cap_kw_w:
            excess = cap - cap_kw_w
            room = batt_kw_w - batt
            if room > 0.0:
                add = excess if excess < room else room
                batt += add
                cap -= add
        elif cap < -cap_kw_w:
            excess = -cap - cap_kw_w
            room = batt + batt_kw_w
            if room > 0.0:
                sub = excess if excess < room else room
                batt -= sub
                cap += sub

        # Cap near empty/full: shift its share to the battery.
        if cap > 0.0 and cap_soc < 0.03 * self.cap_kwh:
            room = batt_kw_w - batt
            if room > 0.0:
                add = cap if cap < room else room
                batt += add
                cap -= add
        elif cap < 0.0 and cap_soc > 0.97 * self.cap_kwh:
            room = batt + batt_kw_w
            if room > 0.0:
                sub = -cap if -cap < room else room
                batt -= sub
                cap += sub
            if cap < 0.0:
                # Both stores effectively full on the charge side: burn surplus.
                gpu = float(obs.get("gpu_w", 0.0))
                gpu_max = float(obs.get("gpu_max_w", gpu))
                head = gpu_max - gpu
                if head > 0.0:
                    burner = -cap if -cap < head else head
                    cap += burner

        # Battery rail guards (last resort; plant would clip otherwise).
        if batt > 0.0 and batt_soc < 0.02 * self.batt_kwh:
            cap += batt  # may exceed cap kw; clipped below as final safety
            batt = 0.0
        elif batt < 0.0 and batt_soc > 0.98 * self.batt_kwh:
            cap += batt
            batt = 0.0

        if batt > batt_kw_w: batt = batt_kw_w
        elif batt < -batt_kw_w: batt = -batt_kw_w
        if cap > cap_kw_w: cap = cap_kw_w
        elif cap < -cap_kw_w: cap = -cap_kw_w
        if burner < 0.0: burner = 0.0
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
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
