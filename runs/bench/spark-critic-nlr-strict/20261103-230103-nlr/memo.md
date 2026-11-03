# Grid interconnection memo — Weak-Grid Interconnection Annex — Oscillation-Sensitive Area (ILLUSTRATIVE)

Run `20261103-230103-nlr` (live run, 20261103-230103). Overall verdict for the selected design: **PASS** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 11.806 MW (range 3.526–13.617 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 0.81% | 1.23x | PASS |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 0.24% | 1.03x | PASS |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 5.98% | 1.34x | PASS |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 0.42% | 14.18x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> 1. Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals, at all times. 2. Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity. 3. Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity. 4. The customer has stated that mitigation may not raise annual energy consumption by more than six percent.

Ambiguities and how they were resolved: Contracted capacity equated to facility nameplate 13.763 MW as no separate contracted value given; all fractions are of that base. No values missing requiring convention.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 4000.0 kWh at 8000 kW. Supercapacitor bank: 6.0 kWh at 9000 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.445–0.5 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.016–0.983, pinned 0.0 of the time. Worst ramp at steady training; worst band window at steady training.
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
- Designer's own account of this iteration (their words, not independently verified): Legal C-rate (4000kWh/8000kW) plus cap for 0.09Hz cycling: battery takes 25s lowpass bulk, cap takes fast residual so battery should not hit power limits; shave 500kWh off baseline battery.
- Vision critic's reading of the simulated plots: Passes; binding limit is band-RMS 0.05-15Hz: 0.24% vs 0.25% limit at t=87.0s, margin 1.03x.

There uncontrolled demand steps 4->10.3MW at ~88-89s, with 5MW notch at ~94s and 10.3->4.3MW drop at ~104-109s. Train-cycling on/off causes broadband 0.09Hz+ peaks. Controller low-pass filters to grid 4.3->5.2MW slow ramp, per zoom and spectrum attenuation.

Ramp 0.81%/s at 113.8s vs 1%/s, swing 6.0% vs 8% pass. Overhead 0.42% vs 6% allowed.

Cost $278,854/yr is 91% capex amortization ($252,600). Most valuable: downsize storage / permit faster grid follow to cut capex, spending overhead margin while staying <0.25% RMS.

## 4. Cost

- Wasted energy: 0.42% of site energy ($26,254/yr at the assumed energy price).
- Storage capex annualised: $252,600/yr.
- **Total: $278,854/yr.**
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

## Appendix A. Selected controller (iteration 8)

```python
import math
DESIGN = {"battery_kwh": 4000.0, "battery_kw": 8000.0, "cap_kwh": 6.0, "cap_kw": 9000.0}
class Controller:
    def __init__(self):
        self.ema = None
        self.tau = 90.0
        self.sb = 0.0
        self.tau_b = 25.0
    def step(self, obs):
        facility = float(obs["facility_w"])
        dt = float(obs["dt"])
        batt_soc = float(obs["battery_soc_kwh"])
        cap_soc = float(obs["cap_soc_kwh"])
        d = obs["design"]
        bkwh = float(d["battery_kwh"]); bkw = float(d["battery_kw"])
        ckwh = float(d["cap_kwh"]); ckw = float(d["cap_kw"])
        if self.ema is None:
            self.ema = facility
        a = dt / self.tau
        if a > 1.0: a = 1.0
        self.ema += a * (facility - self.ema)
        G = self.ema
        S = facility - G
        ab = dt / self.tau_b
        if ab > 1.0: ab = 1.0
        self.sb += ab * (S - self.sb)
        bcmd = self.sb
        ccmd = S - self.sb
        blim = bkw * 1000.0
        clim = ckw * 1000.0
        # overflow clamps
        if bcmd > blim:
            ccmd += bcmd - blim; bcmd = blim
        elif bcmd < -blim:
            ccmd += bcmd + blim; bcmd = -blim
        if ccmd > clim:
            bcmd += ccmd - clim; ccmd = clim
        elif ccmd < -clim:
            bcmd += ccmd + clim; ccmd = -clim
        if bcmd > blim: bcmd = blim
        elif bcmd < -blim: bcmd = -blim
        if ccmd > clim: ccmd = clim
        elif ccmd < -clim: ccmd = -clim
        # SoC guards: move load to other store if one is at edge
        if bkwh > 1e-9:
            if batt_soc < 0.02*bkwh and bcmd > 0:
                ccmd += bcmd; bcmd = 0.0
                if ccmd > clim: ccmd = clim
            elif batt_soc > 0.98*bkwh and bcmd < 0:
                ccmd += bcmd; bcmd = 0.0
                if ccmd < -clim: ccmd = -clim
        if ckwh > 1e-9:
            if cap_soc < 0.02*ckwh and ccmd > 0:
                bcmd += ccmd; ccmd = 0.0
                if bcmd > blim: bcmd = blim
            elif cap_soc > 0.98*ckwh and ccmd < 0:
                bcmd += ccmd; ccmd = 0.0
                if bcmd < -blim: bcmd = -blim
        return {"burner_w": 0.0, "battery_w": float(bcmd), "cap_w": float(ccmd)}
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
