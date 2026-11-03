# Grid interconnection memo — Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

Run `20261103-230108-nlr` (live run, 20261103-230108). Overall verdict for the selected design: **PASS** (iteration 7, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 11.806 MW (range 3.526–13.617 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 1.60% | 1.25x | PASS |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 0.33% | 1.51x | PASS |
| Peak-to-trough swing | no limit stated | 15.97% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 1.34% | 7.48x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> The facility's net demand at the point of interconnection shall not change by more than "2 percent of nameplate per second", measured as the change between any two instants one second apart. "Power fluctuations inside the "0.1 Hz to 20 Hz" band are of particular concern..." "The root-mean-square value of the facility's demand, after removing content outside this band, shall not exceed "0.5 percent of nameplate" when evaluated over any "60-second" window." "the facility owner will not accept a mitigation that increases total energy drawn from the grid by more than "10 percent" compared with operating without mitigation"

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text; per instruction not to invent limits, swing_max_frac set to null and swing_window_s omitted. No facility proper name stated; name field uses document heading. All other values are explicitly stated, so no conventions needed.

## 3. Selected mitigation (iteration 7, in plain English)

- Facility battery: 0.0 kWh at 0 kW. Supercapacitor bank: 20.0 kWh at 9000 kW.
- Power floor use: the burner supplies 1.08% of site energy (mean 0.127 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC —–— of capacity, pinned empty or full — of the time; supercapacitor SoC 0.209–0.98, pinned 0.0 of the time. Worst ramp at within 20 s of job_start (t=89.2); worst band window at steady training.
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
- Designer's own account of this iteration (their words, not independently verified): Remove battery (ca. $300/kW effective vs $13/kW for cap). Cap-only 20kWh/9MW, proven 2x6s filter. Cap SoC recentred slowly via grid: extra cap discharge/charge offset (<=400kW, ~180s time constant), so no battery transfer losses/capex. Burner only after tapered cap charging saturates.
- Vision critic's reading of the simulated plots: —

## 4. Cost

- Wasted energy: 1.34% of site energy ($82,998/yr at the assumed energy price).
- Storage capex annualised: $21,000/yr.
- **Total: $103,998/yr.**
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

## Appendix A. Selected controller (iteration 7)

```python
import math

DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 20.0, "cap_kw": 9000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp1 = None
        self.lp2 = None
        self.events = {}

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0: dt = 0.02
        t = float(obs.get("t", 0.0))
        fac = float(obs["facility_w"])
        gpu = float(obs["gpu_w"])
        gpu_max = float(obs["gpu_max_w"])
        nameplate = float(obs["nameplate_w"])

        for e in (obs.get("events") or []):
            try: self.events[(e.get("kind"), float(e.get("t", 0.0)))] = e
            except Exception: pass

        if self.target is None:
            self.target = fac; self.lp1 = fac; self.lp2 = fac

        rate_event = 0.016 * nameplate
        rate_norm = 0.013 * nameplate
        anticipated = 0.898 * nameplate
        pre = False
        for key in list(self.events.keys()):
            kind, te = key
            if te < t - 300.0:
                del self.events[key]; continue
            if kind in ("job_start", "pause_end") and te >= t and self.target < anticipated - 5000.0:
                if (te - t) <= (anticipated - self.target) / rate_event + 2.0:
                    pre = True

        if pre:
            step = anticipated - self.target
            mx = rate_event * dt
            if step > mx: step = mx
            elif step < -mx: step = -mx
            self.target += step
            self.lp1 = self.target; self.lp2 = self.target
        else:
            a = dt / (6.0 + dt)
            self.lp1 += (fac - self.lp1) * a
            self.lp2 += (self.lp1 - self.lp2) * a
            step = self.lp2 - self.target
            mx = rate_norm * dt
            if step > mx: step = mx
            elif step < -mx: step = -mx
            self.target += step

        C = fac - self.target

        d = obs.get("design") or DESIGN
        c_kwh = float(d.get("cap_kwh", 0) or 0.0)
        c_kw = float(d.get("cap_kw", 0) or 0.0) * 1000.0
        c_soc = float(obs.get("cap_soc_kwh", 0.5 * c_kwh))

        # slow SoC recentering through the grid (sum not preserved intentionally)
        corr = 0.0
        if c_kwh > 0:
            corr = (c_soc - 0.45 * c_kwh) * 20000.0
            if corr > 400000.0: corr = 400000.0
            elif corr < -400000.0: corr = -400000.0
        D = C + corr  # desired cap discharge

        if c_kw <= 0 or c_kwh <= 0:
            cap = 0.0
        else:
            f = c_soc / c_kwh
            dmax = c_kw * min(1.0, max(0.0, (f - 0.02) / 0.18))
            cmax = c_kw * min(1.0, max(0.0, (0.98 - f) / 0.18))
            cap = D
            if cap > dmax: cap = dmax
            elif cap < -cmax: cap = -cmax

        rem = D - cap
        burner = 0.0
        if rem < 0:
            need = -rem
            head = gpu_max - gpu
            if head < 0: head = 0.0
            burner = need if need < head else head

        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap)}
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
