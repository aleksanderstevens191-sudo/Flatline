# Grid interconnection memo — Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

Run `20261103-230104-nlr_fast` (live run, 20261103-230104). Overall verdict for the selected design: **FAIL** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 10.693 MW (range 3.526–13.592 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 10.64% | 0.19x | FAIL |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 1.68% | 0.30x | FAIL |
| Peak-to-trough swing | no limit stated | 13.97% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 0.73% | 13.69x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> The facility's net demand at the point of interconnection shall not change by more than "2 percent of nameplate per second", measured as the change between any two instants "one second apart." Power fluctuations inside the "0.1 Hz to 20 Hz" band are of particular concern... "shall not exceed 0.5 percent of nameplate when evaluated over any 60-second window." "increases total energy drawn from the grid by more than 10 percent compared with operating without mitigation"

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text. Per instruction not to invent limits, swing_max_frac is set to null and swing_window_s omitted. All other limits are explicitly stated.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 3500.0 kWh at 7000 kW. Supercapacitor bank: 0.0 kWh at 0 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.453–0.512 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC —–—, pinned — of the time. Worst ramp at steady training; worst band window at steady training.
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
- Designer's own account of this iteration (their words, not independently verified): Remove supercap (its SoC saturation caused the residual steps); single larger battery 3500 kWh/7000 kW tracks full compensation. Slower 120 s low-pass target with 0.014 frac/s slew, upward-event pre-ramp (60 s, post 0.80 nameplate) to avoid discharge saturation at job starts, burner covers residual after downward steps (e.g. job end where charge power saturates), gentle SoC re-centering via target offset. All watts.
- Vision critic's reading of the simulated plots: Fails ramp and band RMS. Ramp 10.6%/s (limit 2%/s) at t=113.8s; band RMS 1.68% (limit 0.50%) worst at t=83s.

Zoom 88-143s: training demand jumps 4->10 MW at ~89s then pulses 4 <->13 MW, while grid draw falls 9->5 MW 90-110s then stair-steps 5-6.5 MW tracking pulses.

Mechanism: controller has no rate-limit and insufficient fast storage, so GPU second-scale cycling (~0.3-1 Hz peaks in spectrum) passes to POI, plus startup transient creates own down-ramp.

Most valuable: clamp grid setpoint to <2%/s and add/increase battery power/energy to buffer 5-MW swings.

## 4. Cost

- Wasted energy: 0.73% of site energy ($41,062/yr at the assumed energy price).
- Storage capex annualised: $210,000/yr.
- **Total: $251,062/yr.**
- Fixed GPU power floor baseline (floor 0.97 of TDP): FAIL at $1,444,466/yr.
- Tuned classical baseline (500 designs tried): best passes at $301,219/yr.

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

DESIGN = {"battery_kwh": 3500.0, "battery_kw": 7000.0, "cap_kwh": 0.0, "cap_kw": 0.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp = None
        self.batt_kwh = 3500.0
        self.batt_kw_w = 7000.0e3

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0:
            dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        gpu = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        b_soc = float(obs.get("battery_soc_kwh", 0.5 * self.batt_kwh))

        if self.target is None:
            self.target = fac
            self.lp = fac

        self.lp += (fac - self.lp) * (1.0 - math.exp(-dt / 120.0))

        tev = None
        up = True
        try:
            for ev in obs.get("events", []) or []:
                et = float(ev.get("t", 1e18))
                if et > t - 0.5 and (tev is None or et < tev):
                    tev = et
                    up = ev.get("kind", "") in ("job_start", "pause_end")
        except Exception:
            tev = None

        soc_frac = b_soc / self.batt_kwh if self.batt_kwh > 0 else 0.5
        adj = (0.5 - soc_frac) * 3.0e6
        if adj > 1.0e6:
            adj = 1.0e6
        elif adj < -1.0e6:
            adj = -1.0e6
        desired = self.lp + adj

        if tev is not None and up and 0.0 <= (tev - t) < 60.0:
            post = 0.80 * nameplate
            progress = 1.0 - (tev - t) / 60.0
            w = 0.75 * progress
            desired = desired * (1.0 - w) + post * w

        slew = 0.014 * nameplate
        d = desired - self.target
        mx = slew * dt
        if d > mx:
            d = mx
        elif d < -mx:
            d = -mx
        self.target += d

        comp = fac - self.target

        batt = comp
        if batt > self.batt_kw_w:
            batt = self.batt_kw_w
        elif batt < -self.batt_kw_w:
            batt = -self.batt_kw_w
        if batt > 0.0 and b_soc <= 0.001 * self.batt_kwh:
            batt = 0.0
        if batt < 0.0 and b_soc >= 0.999 * self.batt_kwh:
            batt = 0.0

        resid = comp - batt
        burner = 0.0
        if resid < 0.0:
            burner = -resid
            head = gpu_max - gpu
            if head < 0.0:
                head = 0.0
            if burner > head:
                burner = head

        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": 0.0}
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
