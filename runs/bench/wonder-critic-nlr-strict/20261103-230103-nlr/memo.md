# Grid interconnection memo — Weak-Grid Interconnection Annex — Oscillation-Sensitive Area

Run `20261103-230103-nlr` (live run, 20261103-230103). Overall verdict for the selected design: **PASS** (iteration 7, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 11.806 MW (range 3.526–13.617 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 0.64% | 1.56x | PASS |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 0.24% | 1.03x | PASS |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 5.98% | 1.34x | PASS |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 0.50% | 12.03x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> 1. Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals, at all times. 2. Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity. 3. Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity. 4. The customer has stated that mitigation may not raise annual energy consumption by more than six percent.

Ambiguities and how they were resolved: No ambiguities - all limits explicitly stated. No conventions needed.

## 3. Selected mitigation (iteration 7, in plain English)

- Facility battery: 4500.0 kWh at 9000 kW. Supercapacitor bank: 0.0 kWh at 0 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.449–0.5 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC —–—, pinned — of the time. Worst ramp at steady training; worst band window at steady training.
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
- Designer's own account of this iteration (their words, not independently verified): Secure a pass first using the verified baseline structure: pure 90 s low-pass grid reference with a 4500 kWh/9000 kW battery absorbing the full difference, burner only as charging-side safety. No event timeline to corrupt the reference.
- Vision critic's reading of the simulated plots: Passes, band-RMS binds.

Worst 60-s window t=87.0s: uncontrolled demand steps ~4.3 MW to ~10.3 MW at ~88s, notches and repeats ~94-109s to 13.5 MW. Step energy falls at ~0.09 Hz inside regulated 0.05-15 Hz band. Controller holds grid draw to slow ramp ~4.3 to ~5.2 MW, leaving band-RMS 0.24% vs 0.25% limit - margin 1.03x. Ramp 0.64%/s at 114.7s, swing 6.0% comfortable. Overhead 0.5% vs 6% limit.

Cost $301k/yr is ~90% capex $2.7M, only $31k energy. Most valuable: shrink battery power/energy and allow ramp nearer 1%/s limit - preserves scarce band margin while cutting capex.

## 4. Cost

- Wasted energy: 0.50% of site energy ($30,939/yr at the assumed energy price).
- Storage capex annualised: $270,000/yr.
- **Total: $300,939/yr.**
- Fixed GPU power floor baseline (floor 0.98 of TDP): FAIL at $908,157/yr.
- Tuned classical baseline (500 designs tried): best passes at $300,988/yr.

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

DESIGN = {"battery_kwh": 4500, "battery_kw": 9000, "cap_kwh": 0, "cap_kw": 0}

class Controller:
    def __init__(self):
        self.g = None

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"])
        dgn = obs["design"]
        bat_kwh = float(dgn["battery_kwh"]); bat_soc = float(obs["battery_soc_kwh"]); bat_kw = float(dgn["battery_kw"])

        if self.g is None:
            self.g = fac
        # 90 s first-order low-pass grid reference (known-passing baseline structure)
        self.g += (fac - self.g) * (1.0 - math.exp(-dt / 90.0))
        if self.g < 0.0: self.g = 0.0

        need = fac - self.g  # >0 discharge battery, <0 charge battery
        pbat = bat_kw * 1000.0
        bat_w = need
        if bat_w > pbat: bat_w = pbat
        if bat_w < -pbat: bat_w = -pbat
        if bat_kwh > 0:
            if bat_w > 0:
                mx = (bat_soc - 2.0) * 3600000.0 / dt
                if mx < 0.0: mx = 0.0
                if bat_w > mx: bat_w = mx
            elif bat_w < 0:
                mx = (bat_kwh - bat_soc - 2.0) * 3600000.0 / dt
                if mx < 0.0: mx = 0.0
                if bat_w < -mx: bat_w = -mx
        # Burner covers any charging-side residue (grid would otherwise fall too fast);
        # it can always do so when g <= nameplate because headroom = nameplate - fac.
        burner = 0.0
        resid = need - bat_w
        if resid < 0.0:
            max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
            if max_burn < 0.0: max_burn = 0.0
            b = -resid
            burner = b if b < max_burn else max_burn
        return {"burner_w": float(burner), "battery_w": float(bat_w), "cap_w": 0.0}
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
