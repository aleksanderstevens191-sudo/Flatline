# Grid interconnection memo — Oscillation-Sensitive Area ILLUSTRATIVE - 13.763 MW

Run `20261103-230102-sd` (live run, 20261103-230102). Overall verdict for the selected design: **PASS** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 9.645 MW (range 3.497–13.501 MW).
- Simulated 1626.6 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 0.06% | 15.79x | PASS |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 0.00% | 65.88x | PASS |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 0.62% | 12.99x | PASS |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 1.08% | 5.55x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> 1. Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals, at all times. 2. Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity. 3. Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity. 4. The customer has stated that mitigation may not raise annual energy consumption by more than six percent.

Ambiguities and how they were resolved: Contracted capacity assumed equal to facility nameplate 13.763 MW for normalization. All limits explicitly stated; no convention for missing values needed.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 3500.0 kWh at 7000 kW. Supercapacitor bank: 30.0 kWh at 12000 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.462–0.588 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.5–0.518, pinned 0.0 of the time. Worst ramp at steady training; worst band window at within 20 s of pause_end (t=1254.2).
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
- Designer's own account of this iteration (their words, not independently verified): Near-pass was 0.03% over on overhead from 2MW burner overflow (5MW battery < 7MW pause excess, cap filled). Raise battery to 7MW (3.5MWh to keep 2x ratio) to absorb full excess with zero burner; keep proven flat 11MW SoC-drift target that passed ramp/swing/band with 10x margin.
- Vision critic's reading of the simulated plots: Passes all limits with large margin.

Worst 60-s band-RMS at t=1237s is 0.0038% vs 0.25% limit - 66x margin; ramp 0.063%/s vs 1%/s at 1625.6s; 10-s swing 0.62% vs 8%; overhead 1.08% vs 6%.

Mechanism: controller fully filters ~4 to ~11 MW ~20-s on/off cycling - see 1215, 1232, 1252s zoom - to flat ~11 MW grid draw, with >3-decade suppression in 0.05-15 Hz spectrum.

Cost $294.8k/yr is capex-dominated: $240k/yr for $2.4M capex vs $54.8k energy.

Most valuable change: downsize power/energy rating until band-RMS margin ~2-3x, accepting higher overhead toward 6% for large capex cut.

## 4. Cost

- Wasted energy: 1.08% of site energy ($54,820/yr at the assumed energy price).
- Storage capex annualised: $240,000/yr.
- **Total: $294,820/yr.**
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

## Appendix A. Selected controller (iteration 8)

```python
import math
DESIGN = {"battery_kwh": 3500.0, "battery_kw": 7000.0, "cap_kwh": 30.0, "cap_kw": 12000.0}
class Controller:
    def __init__(self):
        self.tgt = 11.0e6
    def step(self, obs):
        t = float(obs["t"])
        dt = obs["dt"]
        if dt is None or dt <= 0:
            dt = 0.02
        else:
            dt = float(dt)
        fac = float(obs["facility_w"])
        bsoc = float(obs["battery_soc_kwh"])
        csoc = float(obs["cap_soc_kwh"])
        d = obs["design"]
        try:
            bkwh = float(d.get("battery_kwh", 3500.0)); bkw = float(d.get("battery_kw", 7000.0))
            ckwh = float(d.get("cap_kwh", 30.0)); ckw = float(d.get("cap_kw", 12000.0))
        except Exception:
            bkwh, bkw, ckwh, ckw = 3500.0, 7000.0, 30.0, 12000.0
        if bkwh <= 0: bkwh = 3500.0
        if ckwh <= 0: ckwh = 30.0
        bW = bkw * 1000.0; cW = ckw * 1000.0
        tot = bkwh + ckwh
        stored = bsoc + csoc
        err = (stored - 0.5 * tot) / tot if tot > 0 else 0.0
        vel = -err * 100000.0
        if vel > 50000.0: vel = 50000.0
        elif vel < -50000.0: vel = -50000.0
        if abs(err) < 0.01:
            vel = 0.0
        self.tgt += vel * dt
        if self.tgt < 3.0e6: self.tgt = 3.0e6
        elif self.tgt > 13.0e6: self.tgt = 13.0e6
        S = fac - self.tgt
        if bsoc <= 0.0: bdis = 0.0
        elif bsoc < 5.0: bdis = bW * (bsoc / 5.0)
        else: bdis = bW
        bh = bkwh - bsoc
        if bh <= 0.0: bchg = 0.0
        elif bh < 5.0: bchg = bW * (bh / 5.0)
        else: bchg = bW
        if csoc <= 0.0: cdis = 0.0
        elif csoc < 1.0: cdis = cW * (csoc / 1.0)
        else: cdis = cW
        chh = ckwh - csoc
        if chh <= 0.0: cchg = 0.0
        elif chh < 1.0: cchg = cW * (chh / 1.0)
        else: cchg = cW
        batt = 0.0; cap = 0.0; burner = 0.0
        if S >= 0.0:
            b = S if S < bdis else bdis
            batt = b
            r = S - b
            c = r if r < cdis else cdis
            cap = c
        else:
            need = -S
            b = need if need < bchg else bchg
            batt = -b
            need -= b
            c = need if need < cchg else cchg
            cap = -c
            need -= c
            if need > 0.0:
                burner = need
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
