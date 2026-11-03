# Grid interconnection memo — Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

Run `20261103-230147-nlr` (live run, 20261103-230147). Overall verdict for the selected design: **PASS** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 11.806 MW (range 3.526–13.617 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 1.82% | 1.10x | PASS |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 0.25% | 1.99x | PASS |
| Peak-to-trough swing | no limit stated | 16.45% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 0.46% | 21.76x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> The facility's net demand at the point of interconnection shall not change by more than 2 percent of nameplate per second, measured as the change between any two instants one second apart. Power fluctuations inside the 0.1 Hz to 20 Hz band are of particular concern because they can excite electromechanical modes on the system. The root-mean-square value of the facility's demand, after removing content outside this band, shall not exceed 0.5 percent of nameplate when evaluated over any 60-second window. The facility owner will not accept a mitigation that increases total energy drawn from the grid by more than 10 percent compared with operating without mitigation, after accounting for any energy left in on-site storage.

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text; swing_max_frac set to null and no swing window inferred. All other values are stated explicitly.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 200.0 kWh at 400 kW. Supercapacitor bank: 20.0 kWh at 7000 kW.
- Power floor use: the burner supplies 0.14% of site energy (mean 0.016 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.454–0.521 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.138–1.0, pinned 0.0043 of the time. Worst ramp at steady training; worst band window at steady training.
- Scheduler events in this run (all published to the controller in advance):
- job_start at t=89.2 s (announced 0.0 s)
- pause_start at t=941.6 s (announced 851.6 s)
- pause_end at t=954.6 s (announced 864.6 s)
- pause_start at t=1166.8 s (announced 1076.8 s)
- pause_end at t=1177.4 s (announced 1087.4 s)
- pause_start at t=1390.0 s (announced 1300.0 s)
- pause_end at t=1400.6 s (announced 1310.6 s)
- pause_start at t=1613.0 s (announced 1523.0 s)
- pause_end at t=1623.6 s (announced 1533.6 s)
- job_end at t=1856.2 s (announced 1766.2 s)
- Designer's own account of this iteration (their words, not independently verified): Restore passing iter-6 control (tau=7s, cap 20kWh, recenter 0.5, slew 250k). Fix C-rate: battery 200kWh/400kW (exactly 2C, was invalid 500kW). Cap power 8->7MW. Capex $350k->$310k vs iter 6.
- Vision critic's reading of the simulated plots: Passes all. Closest is 1-s ramp 0.0182 vs 0.02 limit at t=116.66s (margin 1.1x); band RMS 0.25% vs 0.50% at worst 60-s window t=111s (margin 2.0x).

Mechanism: uncontrolled training demand steps 4.3→10-13.5 MW in ~1-2s (e.g., 89s,109s,131s). Controller low-passes to ~12.3 MW grid draw, ramping ~6.5→12 MW from 80-115s to stay inside slew limit, as spectrum shows 0.1-20 Hz suppression.

Cost $59.5k/yr = $31k/yr capex ($310k) + $28.5k/yr energy; overhead only 0.46% vs 10%. Most valuable: downsize storage power/energy and allow band RMS nearer limit, ramp remains binding.

## 4. Cost

- Wasted energy: 0.46% of site energy ($28,521/yr at the assumed energy price).
- Storage capex annualised: $31,000/yr.
- **Total: $59,521/yr.**
- Fixed GPU power floor baseline (floor 0.97 of TDP): FAIL at $869,389/yr.
- Tuned classical baseline (500 designs tried): best passes at $291,364/yr.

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

## Appendix A. Selected controller (iteration 8)

```python
import math

DESIGN = {"battery_kwh": 200.0, "battery_kw": 400.0, "cap_kwh": 20.0, "cap_kw": 7000.0}

class Controller:
    def __init__(self):
        self.f1 = None
        self.f2 = None
        self.target = None
        self.sb = 0.0
        self.ev_active = False
        self.ev_start = 0.0
        self.ev_dur = 1.0
        self.ev_from = 0.0
        self.ev_to = 0.0

    def step(self, obs):
        t = float(obs.get("t", 0.0))
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        fac = float(obs["facility_w"])
        gpu_max = float(obs.get("gpu_max_w", 11469000.0))
        base = float(obs.get("base_w", 2294000.0))
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        design = obs.get("design") or DESIGN
        b_kwh = float(design.get("battery_kwh", DESIGN["battery_kwh"]))
        c_kwh = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
        b_kw = float(design.get("battery_kw", DESIGN["battery_kw"])) * 1000.0
        c_kw = float(design.get("cap_kw", DESIGN["cap_kw"])) * 1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        if self.f1 is None:
            self.f1 = fac; self.f2 = fac; self.target = fac; self.sb = 0.0

        a = dt / (7.0 + dt)
        self.f1 += a * (fac - self.f1)
        self.f2 += a * (self.f1 - self.f2)

        if not self.ev_active:
            try:
                for e in (obs.get("events") or []):
                    kind = str(e.get("kind", ""))
                    if kind not in ("job_start", "job_end"):
                        continue
                    te = float(e.get("t", 0.0))
                    d = te - t
                    if d <= 0.0:
                        continue
                    if kind == "job_start":
                        post = base + 0.88 * gpu_max
                    else:
                        post = base + 0.11 * gpu_max
                    delta = abs(post - self.target)
                    if delta < 200000.0:
                        continue
                    vmax = 230000.0
                    dur = delta * math.pi / (2.0 * vmax)
                    if dur < 25.0: dur = 25.0
                    if dur > 85.0: dur = 85.0
                    if d <= 0.5 * dur + 2.0:
                        self.ev_active = True
                        self.ev_dur = dur
                        self.ev_start = te - 0.5 * dur
                        self.ev_from = self.target
                        self.ev_to = post
                    break
            except Exception:
                pass

        tot_kwh = b_kwh + c_kwh
        soc_frac = (b_soc + c_soc) / tot_kwh if tot_kwh > 1e-9 else 0.5

        if self.ev_active:
            u = (t - self.ev_start) / self.ev_dur
            if u >= 1.0:
                self.ev_active = False
                desired = self.f2
            else:
                if u < 0.0: u = 0.0
                s = 0.5 - 0.5 * math.cos(math.pi * u)
                desired = self.ev_from + (self.ev_to - self.ev_from) * s
        else:
            desired = self.f2

        desired -= (soc_frac - 0.5) * 800000.0
        if desired < 0.0: desired = 0.0
        if desired > nameplate: desired = nameplate

        max_d = 250000.0 * dt
        d = desired - self.target
        if d > max_d: d = max_d
        elif d < -max_d: d = -max_d
        self.target += d

        S = fac - self.target

        ab = dt / (0.7 + dt)
        self.sb += ab * (S - self.sb)

        b_frac = b_soc / b_kwh if b_kwh > 1e-9 else 0.5
        c_frac = c_soc / c_kwh if c_kwh > 1e-9 else 0.5
        b_dis = b_kw * min(1.0, max(0.0, b_frac / 0.10))
        b_chg = b_kw * min(1.0, max(0.0, (1.0 - b_frac) / 0.10))
        c_dis = c_kw * min(1.0, max(0.0, c_frac / 0.08))
        c_chg = c_kw * min(1.0, max(0.0, (1.0 - c_frac) / 0.08))

        batt = self.sb
        if batt > b_dis: batt = b_dis
        elif batt < -b_chg: batt = -b_chg
        cap = S - batt
        if cap > c_dis: cap = c_dis
        elif cap < -c_chg: cap = -c_chg
        rem = S - batt - cap
        if rem != 0.0:
            b2 = batt + rem
            if b2 > b_dis: b2 = b_dis
            elif b2 < -b_chg: b2 = -b_chg
            batt = b2
            rem = S - batt - cap
            if rem != 0.0:
                c2 = cap + rem
                if c2 > c_dis: c2 = c_dis
                elif c2 < -c_chg: c2 = -c_chg
                cap = c2

        shift = (c_frac - 0.5) * 2500000.0
        if shift > 1500000.0: shift = 1500000.0
        elif shift < -1500000.0: shift = -1500000.0
        if shift != 0.0:
            nb = batt - shift
            nc = cap + shift
            if -b_chg <= nb <= b_dis and -c_chg <= nc <= c_dis:
                batt = nb; cap = nc

        burner = 0.0
        short = S - batt - cap
        if short < 0.0:
            burner += -short
        gpu_w = float(obs.get("gpu_w", fac - base))
        head = gpu_max - gpu_w
        if head < 0.0: head = 0.0
        if burner > head: burner = head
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
