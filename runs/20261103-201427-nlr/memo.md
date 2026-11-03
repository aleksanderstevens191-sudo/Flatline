# Grid interconnection memo — Weak-Grid Interconnection Annex — Oscillation-Sensitive Area (ILLUSTRATIVE) — 13.763 MW

Run `20261103-201427-nlr` (live run, 20261103-201427). Overall verdict for the selected design: **PASS** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 11.806 MW (range 3.526–13.617 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 0.73% | 1.38x | PASS |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 0.17% | 1.45x | PASS |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 7.25% | 1.10x | PASS |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 1.10% | 5.47x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> "Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals" / "Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity." / "Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity." / "mitigation may not raise annual energy consumption by more than six percent."

Ambiguities and how they were resolved: No ambiguities; all limits explicitly stated. 'Contracted capacity' interpreted as facility nameplate (13.763 MW). 'Quarter of one percent' = 0.25% = 0.0025 fraction.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 700.0 kWh at 1400 kW. Supercapacitor bank: 100.0 kWh at 8000 kW.
- Power floor use: the burner supplies 0.68% of site energy (mean 0.08 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.5–0.611 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.485–1.0, pinned 0.0221 of the time. Worst ramp at within 20 s of job_start (t=89.2); worst band window at within 20 s of pause_start (t=1613.0).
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
- Designer's own account of this iteration (their words, not independently verified): Band was invariant to filter strength, so residual is setpoint droop tracking notches/events, not ripple. Freeze grid setpoint whenever storage demand exceeds 1.6MW (notches/steps), slew reduced to 30kW/s, 4x tau18 filter, larger buffer 700kWh/1.4MW battery + 100kWh/8MW cap, stronger cap centring and faster battery split (tau6) to ride transients with zero grid movement.
- Vision critic's reading of the simulated plots: Passes all. Tightest is 10-s swing 7.25% vs 8% limit (margin 1.10x) at t=64.8s during lab_start ramp; ramp 0.73%/s vs 1%/s at 73.2s, band-RMS 0.17% vs 0.25% at 1587s.

Mechanism: training pulsing 11.0→13.6 MW (~2.6 MW square waves, ~8-10s period, see 1560-1610s zoom) – controller holds grid ~12.3 MW flat, spectrum shows >10x attenuation in 0.05-15 Hz band.

Cost $178k/yr = $110k capex + $68k energy; overhead only 1.1% vs 6% allowed. Downsize storage/power headroom and lower 13.763 MW subscription toward ~12.5 MW.

## 4. Cost

- Wasted energy: 1.10% of site energy ($68,060/yr at the assumed energy price).
- Storage capex annualised: $110,000/yr.
- **Total: $178,060/yr.**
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

DESIGN = {"battery_kwh": 700.0, "battery_kw": 1400.0, "cap_kwh": 100.0, "cap_kw": 8000.0}

class Controller:
    def __init__(self):
        self.init = False
        self.f1 = 0.0; self.f2 = 0.0; self.f3 = 0.0; self.f4 = 0.0
        self.g = 0.0
        self.bf = 0.0

    def step(self, obs):
        dt = float(obs.get("dt", 0.02))
        if dt <= 0 or dt > 1.0: dt = 0.02
        t = float(obs.get("t", 0.0))
        f = float(obs.get("facility_w", 0.0))
        gpu_w = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        design = obs.get("design") or DESIGN
        b_kw = float(design.get("battery_kw", 1400.0))*1000.0
        c_kw = float(design.get("cap_kw", 8000.0))*1000.0
        b_kwh = float(design.get("battery_kwh", 700.0))
        c_kwh = float(design.get("cap_kwh", 100.0))
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5*c_kwh))
        if not self.init:
            self.f1=f; self.f2=f; self.f3=f; self.f4=f; self.g=f; self.bf=0.0; self.init=True

        tau = 18.0
        a = 1.0 - math.exp(-dt/tau)
        self.f1 += a*(f-self.f1)
        self.f2 += a*(self.f1-self.f2)
        self.f3 += a*(self.f2-self.f3)
        self.f4 += a*(self.f3-self.f4)
        desired = self.f4

        ramp_rate = 30000.0
        events = obs.get("events") or []
        best = None; best_dte = None
        for ev in events:
            try: te = float(ev.get("t", 0.0))
            except Exception: continue
            dte = te - t
            if -150.0 <= dte <= 95.0:
                if best is None or abs(dte) < abs(best_dte):
                    best = ev; best_dte = dte
        ev_up_soon = False
        if best is not None:
            kind = best.get("kind", "")
            if kind in ("job_start", "pause_end"):
                desired = 0.90*nameplate
                if best_dte > 0:
                    ramp_rate = 100000.0; ev_up_soon = True
            elif kind in ("job_end", "pause_start"):
                if best_dte > 0.0: desired = self.f4
                else: desired = 0.29*nameplate

        if b_kwh > 0:
            bias = (0.5 - b_soc/b_kwh)*600000.0
            if bias > 250000.0: bias = 250000.0
            elif bias < -250000.0: bias = -250000.0
            desired += bias

        # Rigid hold: during large transients/notches (storage demand >1.6MW)
        # freeze the grid setpoint instead of letting the filter drag it.
        S_now = f - self.g
        if abs(S_now) > 1600000.0 and not ev_up_soon:
            desired = self.g

        dg = desired - self.g
        md = ramp_rate*dt
        if dg > md: dg = md
        elif dg < -md: dg = -md
        self.g += dg
        g = self.g
        S = f - g

        ab = 1.0 - math.exp(-dt/6.0)
        self.bf += ab*(S-self.bf)
        b = self.bf
        if c_kwh > 0:
            tr = (c_soc/c_kwh - 0.5)*6000000.0
            if tr > 2000000.0: tr = 2000000.0
            elif tr < -2000000.0: tr = -2000000.0
            b -= tr
        if b > b_kw: b = b_kw
        elif b < -b_kw: b = -b_kw
        if b_kwh > 0:
            if b > 0 and b_soc < 0.05*b_kwh: b *= max(0.0, b_soc/(0.05*b_kwh))
            if b < 0 and b_soc > 0.95*b_kwh: b *= max(0.0, (b_kwh-b_soc)/(0.05*b_kwh))
        c = S - b
        if c > c_kw: c = c_kw
        elif c < -c_kw: c = -c_kw
        if c_kwh > 0:
            if c > 0 and c_soc < 0.04*c_kwh: c *= max(0.0, c_soc/(0.04*c_kwh))
            if c < 0 and c_soc > 0.96*c_kwh: c *= max(0.0, (c_kwh-c_soc)/(0.04*c_kwh))
        resid = S - b - c
        burner = 0.0
        if resid < 0.0:
            burner = -resid
            head = gpu_max - gpu_w
            if burner > head: burner = head
            if burner < 0.0: burner = 0.0
        elif resid > 0.0:
            extra = b_kw - b
            if extra > 0:
                add = resid if resid < extra else extra
                b += add
        return {"burner_w": float(burner), "battery_w": float(b), "cap_w": float(c)}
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
