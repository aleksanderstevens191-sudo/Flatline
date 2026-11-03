# Grid interconnection memo — Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

Run `20261103-194306-nlr` (live run, 20261103-194306). Overall verdict for the selected design: **PASS** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 11.806 MW (range 3.526–13.617 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 1.60% | 1.25x | PASS |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 0.32% | 1.58x | PASS |
| Peak-to-trough swing | no limit stated | 15.97% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 0.60% | 16.78x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> The facility's net demand at the point of interconnection shall not change by more than "2 percent of nameplate per second", measured as "the change between any two instants one second apart." Power fluctuations inside the "0.1 Hz to 20 Hz" band are of particular concern... "shall not exceed 0.5 percent of nameplate when evaluated over any 60-second window." "increases total energy drawn from the grid by more than 10 percent compared with operating without mitigation, after accounting for any energy left in on-site storage."

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text; swing_max_frac set to null per schema convention and no swing limit invented. Ramp window interpreted as 1 s from 'between any two instants one second apart'.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 300.0 kWh at 600 kW. Supercapacitor bank: 40.0 kWh at 7000 kW.
- Power floor use: the burner supplies 0.23% of site energy (mean 0.028 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.436–0.519 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.331–0.927, pinned 0.0 of the time. Worst ramp at within 20 s of job_start (t=89.2); worst band window at within 20 s of job_start (t=89.2).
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
- Designer's own account of this iteration (their words, not independently verified): Iter7 failed because 400kW battery could not recenter/support the cap after job-start. Intermediate size 300kWh/600kW + 40kWh/7MW, faster target rate (1.6%/s, reducing step-triangle energy), tau_f=9s, faster battery split (1.5s) and cap recentering (20/8s).
- Vision critic's reading of the simulated plots: Passes all limits. Closest to bind is 1-s ramp: 1.6%/s at t=86.2s vs 2% limit (margin 1.25x); band RMS 0.32% at t=53s vs 0.50% (margin 1.58x); overhead 0.6% vs 10%.

Top: uncontrolled training chops 8-13.5 MW; controller holds grid ~12.3 MW.

Zoom shows mechanism: demand stays ~4.3 MW 20-83s, while grid pre-ramps 4.3 to 9.8 MW 58-83s into job-start at ~85s, creating the worst ramp.

Cut cost ($86k/yr; $49k capex + $37k energy) by slowing/shrinking that pre-charge and downsizing storage/filter — ample band and overhead margin allow it.

## 4. Cost

- Wasted energy: 0.60% of site energy ($36,969/yr at the assumed energy price).
- Storage capex annualised: $49,000/yr.
- **Total: $85,969/yr.**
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

DESIGN = {"battery_kwh": 300.0, "battery_kw": 600.0, "cap_kwh": 40.0, "cap_kw": 7000.0}

def _soft(power, soc_frac):
    if power > 0.0:
        f = (soc_frac - 0.02) / 0.15
    elif power < 0.0:
        f = (0.98 - soc_frac) / 0.15
    else:
        return 0.0
    if f > 1.0: f = 1.0
    elif f < 0.0: f = 0.0
    f = f * f * (3.0 - 2.0 * f)
    return power * f

def _clamp(x, lo, hi):
    return lo if x < lo else (hi if x > hi else x)

class Controller:
    def __init__(self):
        self.target = None
        self.f1 = None
        self.f2 = None
        self.batt_f = 0.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1: dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        gpu_w = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        headroom = gpu_max - gpu_w
        if headroom < 0.0: headroom = 0.0
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        design = obs.get("design") or DESIGN
        bkwh = float(design.get("battery_kwh", DESIGN["battery_kwh"]))
        bkw = float(design.get("battery_kw", DESIGN["battery_kw"])) * 1000.0
        ckwh = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
        ckw = float(design.get("cap_kw", DESIGN["cap_kw"])) * 1000.0
        bsoc = float(obs.get("battery_soc_kwh", 0.5 * bkwh))
        csoc = float(obs.get("cap_soc_kwh", 0.5 * ckwh))
        bfrac = bsoc / bkwh if bkwh > 0 else 0.5
        cfrac = csoc / ckwh if ckwh > 0 else 0.5

        if self.target is None:
            self.target = fac; self.f1 = fac; self.f2 = fac; self.batt_f = 0.0

        tau_f = 9.0
        a_f = dt / (tau_f + dt)
        self.f1 += a_f * (fac - self.f1)
        self.f2 += a_f * (self.f1 - self.f2)
        desired = self.f2

        next_kind = None; next_t = None
        for e in (obs.get("events") or []):
            try: te = float(e.get("t", 1e18))
            except Exception: continue
            if te > t and (next_t is None or te < next_t):
                next_t = te; next_kind = e.get("kind", "")

        rate = 0.016 * nameplate
        if next_kind in ("job_start", "pause_end") and next_t is not None:
            anticip = 11.0e6
            if anticip > self.target and (next_t - t) <= (anticip - self.target) / rate + 1.0:
                desired = anticip

        err_wh = (0.5 * bkwh - bsoc) * 1000.0 + (0.5 * ckwh - csoc) * 1000.0
        desired += _clamp(err_wh / 300.0, -200e3, 200e3)

        self.target += _clamp(desired - self.target, -rate * dt, rate * dt)
        need = fac - self.target

        # Faster battery split (tau 1.5s) so the battery carries more of
        # the 0.1Hz component and recentres the cap sooner
        a_b = dt / (1.5 + dt)
        self.batt_f += a_b * (need - self.batt_f)
        self.batt_f = _clamp(self.batt_f, -bkw, bkw)
        batt = self.batt_f
        cap = need - batt

        if ckwh > 0:
            dev = cfrac - 0.5
            tau_c = 8.0 if (dev > 0.3 or dev < -0.3) else 20.0
            corr = _clamp(dev * ckwh * 1000.0 / tau_c, -600e3, 600e3)
            cap += corr; batt -= corr

        if batt > bkw: cap += batt - bkw; batt = bkw
        elif batt < -bkw: cap += batt + bkw; batt = -bkw
        if cap > ckw: batt = _clamp(batt + (cap - ckw), -bkw, bkw); cap = ckw
        elif cap < -ckw: batt = _clamp(batt + (cap + ckw), -bkw, bkw); cap = -ckw

        cap2 = _soft(cap, cfrac)
        batt = _clamp(batt + (cap - cap2), -bkw, bkw); cap = cap2
        batt2 = _soft(batt, bfrac)
        cap = _clamp(cap + (batt - batt2), -ckw, ckw); batt = batt2
        cap = _soft(cap, cfrac)

        self.batt_f = batt

        burner = 0.0
        residual = need - batt - cap
        if residual < 0.0:
            burner = -residual
            if burner > headroom: burner = headroom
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
