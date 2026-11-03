# Grid interconnection memo — Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

Run `20261103-230107-nlr` (live run, 20261103-230107). Overall verdict for the selected design: **PASS** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 11.806 MW (range 3.526–13.617 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 1.45% | 1.38x | PASS |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 0.28% | 1.76x | PASS |
| Peak-to-trough swing | no limit stated | 14.47% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 1.45% | 6.91x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> The facility's net demand at the point of interconnection shall not change by more than "2 percent of nameplate per second", measured as the change between any two instants one second apart. Power fluctuations inside the "0.1 Hz to 20 Hz" band are of particular concern. The root-mean-square value of the facility's demand, after removing content outside this band, shall not exceed "0.5 percent of nameplate" when evaluated over any "60-second" window. The facility owner will not accept a mitigation that increases total energy drawn from the grid by more than "10 percent" compared with operating without mitigation, after accounting for any energy left in on-site storage.

Ambiguities and how they were resolved: No swing (peak-to-trough) limit is stated in the text; set swing_max_frac to null per instructions not to invent limits. Facility name/identifier is not stated; using descriptive title from document header. No separate convention for missing values is stated in the text.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 900.0 kWh at 1800 kW. Supercapacitor bank: 40.0 kWh at 5000 kW.
- Power floor use: the burner supplies 1.03% of site energy (mean 0.122 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.322–0.509 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.081–0.762, pinned 0.0 of the time. Worst ramp at within 20 s of job_start (t=89.2); worst band window at within 20 s of job_end (t=1856.2).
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
- Designer's own account of this iteration (their words, not independently verified): Single-variable trim from the verified pass: battery 1000kWh/2MW to 900kWh/1.8MW (its SoC only used 0.34-0.51 and the supercap/burner residual solver has headroom for the 0.2MW power reduction). Controller and supercap unchanged. Saves $60k capex, about $6k/yr.
- Vision critic's reading of the simulated plots: Passes all limits. Binding is ramp: 1.45%/s at t=75s vs 2% limit (margin 1.38x) during initial 4→12 MW job_start ramp. Band RMS 0.28% vs 0.50% limit at t=1811s window where uncontrolled swings 10.5↔13.5 MW; controller holds grid to 12.2-12.4 MW. No overhead issue: +1.4% vs 10% allowed.

Cost reduction: capex $830k ($83k/yr) dominates $172k/yr total. Cut storage/burner size to use full band (to 0.5%) and overhead (to ~8%) margins; the flat 12.4 MW grid in zoom shows over-filtering.

## 4. Cost

- Wasted energy: 1.45% of site energy ($89,756/yr at the assumed energy price).
- Storage capex annualised: $83,000/yr.
- **Total: $172,756/yr.**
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

DESIGN = {"battery_kwh": 900.0, "battery_kw": 1800.0, "cap_kwh": 40.0, "cap_kw": 5000.0}

class Controller:
    def __init__(self):
        self.t_prev = None
        self.lp_w = None
        self.target_w = None
        self.slow_comp_w = 0.0
        self.initialized = False

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        facility = float(obs["facility_w"])
        gpu_w = float(obs["gpu_w"])
        gpu_max = float(obs["gpu_max_w"])
        base = float(obs["base_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        bat_soc = float(obs.get("battery_soc_kwh", 0.0))
        cap_soc = float(obs.get("cap_soc_kwh", 0.0))
        design = obs.get("design") or DESIGN
        bat_kwh = float(design.get("battery_kwh", DESIGN["battery_kwh"]))
        cap_kwh = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
        bat_kw = float(design.get("battery_kw", DESIGN["battery_kw"])) * 1000.0
        cap_kw = float(design.get("cap_kw", DESIGN["cap_kw"])) * 1000.0

        if not self.initialized:
            self.lp_w = facility
            self.target_w = facility
            self.slow_comp_w = 0.0
            self.initialized = True

        tau_lp = 28.0
        a_lp = dt / (tau_lp + dt)
        self.lp_w += a_lp * (facility - self.lp_w)

        desired = self.lp_w
        est_high = base + 0.88 * gpu_max
        est_low = base + 0.18 * gpu_max

        ramp_target = 0.0145 * nameplate
        next_start_dt = None
        next_end_dt = None
        evs = obs.get("events") or []
        for e in evs:
            try:
                te = float(e.get("t", 0.0))
                kind = e.get("kind", "")
            except Exception:
                continue
            dte = te - t
            if dte < -1.0:
                continue
            if kind in ("job_start", "pause_end"):
                if next_start_dt is None or dte < next_start_dt:
                    next_start_dt = dte
            elif kind in ("job_end", "pause_start"):
                if next_end_dt is None or dte < next_end_dt:
                    next_end_dt = dte

        if next_start_dt is not None and next_start_dt >= -0.1:
            dist = est_high - self.target_w
            if dist > 0.0 and next_start_dt <= dist / ramp_target + 3.0:
                desired = est_high
        if next_end_dt is not None and next_end_dt >= -0.1:
            if next_end_dt <= 22.0 and self.target_w > est_low:
                desired = est_low

        delta = desired - self.target_w
        step_w = delta * (dt / (1.0 + dt))
        max_step = ramp_target * dt
        if step_w > max_step:
            step_w = max_step
        elif step_w < -max_step:
            step_w = -max_step
        self.target_w += step_w

        target = self.target_w
        comp = target - facility

        a_s = dt / (6.0 + dt)
        self.slow_comp_w += a_s * (comp - self.slow_comp_w)
        slow = self.slow_comp_w
        fast = comp - slow

        bat_frac = (bat_soc / bat_kwh) if bat_kwh > 1e-9 else 0.5
        cap_frac = (cap_soc / cap_kwh) if cap_kwh > 1e-9 else 0.5

        cap_cmd = -fast + (cap_frac - 0.5) * 900000.0
        bat_cmd = -slow + (bat_frac - 0.5) * 250000.0

        if slow > 400000.0 and bat_cmd < -400000.0:
            bat_cmd = -400000.0

        def clamp_store(cmd, kw, frac):
            if cmd > kw:
                cmd = kw
            elif cmd < -kw:
                cmd = -kw
            if cmd > 0.0 and frac < 0.06:
                cmd *= max(0.0, frac / 0.06)
            if cmd < 0.0 and frac > 0.94:
                cmd *= max(0.0, (1.0 - frac) / 0.06)
            return cmd

        cap_cmd = clamp_store(cap_cmd, cap_kw, cap_frac)
        bat_cmd = clamp_store(bat_cmd, bat_kw, bat_frac)

        burner = 0.0
        achieved = -bat_cmd - cap_cmd
        resid = comp - achieved
        if resid > 0.0:
            headroom = gpu_max - gpu_w
            if headroom < 0.0:
                headroom = 0.0
            burner = resid if resid < headroom else headroom
            resid2 = comp - (burner - bat_cmd - cap_cmd)
            if resid2 > 0.0:
                add = clamp_store(bat_cmd - resid2, bat_kw, bat_frac) - bat_cmd
                bat_cmd += add
                resid2 = comp - (burner - bat_cmd - cap_cmd)
            if resid2 > 0.0:
                add = clamp_store(cap_cmd - resid2, cap_kw, cap_frac) - cap_cmd
                cap_cmd += add
        elif resid < 0.0:
            add = clamp_store(bat_cmd - resid, bat_kw, bat_frac) - bat_cmd
            bat_cmd += add
            resid2 = comp - (-bat_cmd - cap_cmd)
            if resid2 < 0.0:
                add = clamp_store(cap_cmd - resid2, cap_kw, cap_frac) - cap_cmd
                cap_cmd += add

        if burner < 0.0:
            burner = 0.0
        headroom = gpu_max - gpu_w
        if burner > headroom:
            burner = headroom if headroom > 0.0 else 0.0

        return {"burner_w": float(burner), "battery_w": float(bat_cmd), "cap_w": float(cap_cmd)}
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
