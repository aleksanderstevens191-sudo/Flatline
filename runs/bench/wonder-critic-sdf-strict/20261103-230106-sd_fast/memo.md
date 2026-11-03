# Grid interconnection memo — Weak-Grid Interconnection Annex — Oscillation-Sensitive Area

Run `20261103-230106-sd_fast` (live run, 20261103-230106). Overall verdict for the selected design: **PASS** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 8.92 MW (range 3.497–13.495 MW).
- Simulated 1626.6 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 0.47% | 2.12x | PASS |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 0.23% | 1.10x | PASS |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 4.71% | 1.70x | PASS |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 1.76% | 3.40x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> 1. Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals, at all times. 2. Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity. 3. Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity. 4. The customer has stated that mitigation may not raise annual energy consumption by more than six percent.

Ambiguities and how they were resolved: Contracted capacity assumed equal to facility nameplate 13.763 MW for normalization; text states limits as fractions of contracted capacity with no separate numeric value.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 700.0 kWh at 1400 kW. Supercapacitor bank: 20.0 kWh at 8000 kW.
- Power floor use: the burner supplies 1.02% of site energy (mean 0.091 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.346–0.518 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.188–1.0, pinned 0.0297 of the time. Worst ramp at within 20 s of job_start (t=66.0); worst band window at within 20 s of pause_end (t=1155.4).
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
- Designer's own account of this iteration (their words, not independently verified): Downsize to battery 700kWh/1400kW and cap 20kWh/8MW (capex $620k vs $748k), same slow-grid/split/SoC-assist control. Extra cap energy offsets lower battery power; combined 9.4MW still exceeds max grid-facility mismatch.
- Vision critic's reading of the simulated plots: Passes all limits; band-RMS binds.

Worst 60-s at t=1137s: 0.23% vs 0.25% limit (margin 1.1x). Ramp 0.47%/s at t=67.4s (limit 1%/s), swing 4.7% at t=1434.4s (limit 8%).

Mechanism: controller low-pass filters ~8-11 MW ~0.5 Hz chop plus 4.3→13 MW pause-restart [1108-1167s] to smooth ~10.4→8.8 MW grid draw, using thermal/burner make-up.

Overhead 1.76% <<6% limit. Cheapest saving: keep high-frequency attenuation but allow faster <0.05 Hz tracking / smaller storage; cut $620k capex ($62k/yr) and $82.7k/yr energy.

## 4. Cost

- Wasted energy: 1.76% of site energy ($82,690/yr at the assumed energy price).
- Storage capex annualised: $62,000/yr.
- **Total: $144,690/yr.**
- Fixed GPU power floor baseline (floor 0.97 of TDP): FAIL at $2,365,305/yr.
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

DESIGN = {"battery_kwh": 700.0, "battery_kw": 1400.0, "cap_kwh": 20.0, "cap_kw": 8000.0}

class Controller:
    def __init__(self):
        self.g = None
        self.ema = None
        self.b_lp = 0.0
        self.rate = 65000.0

    def _step_event(self, obs):
        t = obs["t"]
        evs = sorted(obs.get("events", []), key=lambda e: e.get("t", 0.0))
        best = None
        for i, ev in enumerate(evs):
            te = ev.get("t", 0.0); kind = ev.get("kind", "")
            if te < t - 90.0:
                continue
            if kind in ("job_start", "job_end"):
                pass
            elif kind == "pause_start":
                dur = None
                for ev2 in evs[i+1:]:
                    if ev2.get("kind") == "pause_end":
                        dur = ev2.get("t", te) - te; break
                if dur is None or dur < 45.0:
                    continue
            elif kind == "pause_end":
                dur = None
                for ev2 in reversed(evs[:i]):
                    if ev2.get("kind") == "pause_start":
                        dur = te - ev2.get("t", te); break
                if dur is None or dur < 45.0:
                    continue
            else:
                continue
            if best is None or te < best.get("t", 1e18):
                best = ev
        return best

    def step(self, obs):
        t = obs["t"]; dt = obs["dt"] if obs["dt"] > 0 else 0.02
        fac = obs["facility_w"]
        dsgn = obs["design"]
        cap_kwh = float(dsgn["cap_kwh"]); cap_kw = float(dsgn["cap_kw"])*1000.0
        bat_kwh = float(dsgn["battery_kwh"]); bat_kw = float(dsgn["battery_kw"])*1000.0
        if self.g is None:
            self.g = fac; self.ema = fac
        a = dt/(120.0+dt)
        self.ema += (fac-self.ema)*a
        train = 10223000.0; idle = 4285000.0
        target = self.ema
        ev = self._step_event(obs)
        event_mode = False
        if ev is not None:
            te = ev.get("t", t); kind = ev.get("kind", "")
            up = kind in ("job_start", "pause_end")
            post = train if up else idle
            pre = idle if up else train
            mid = 0.5*(pre+post)
            dte = te - t
            if dte >= 0.0:
                arrive = abs(mid-self.g)/self.rate + 2.0
                if dte <= arrive:
                    target = mid; event_mode = True
            elif dte > -90.0:
                target = post; event_mode = True
        cap_frac = obs["cap_soc_kwh"]/cap_kwh if cap_kwh > 0 else 0.5
        bat_frac = obs["battery_soc_kwh"]/bat_kwh if bat_kwh > 0 else 0.5
        if not event_mode:
            bias = (cap_frac-0.5)*3000000.0 + (bat_frac-0.5)*1000000.0
            target -= bias
            tau = 6.0 if abs(cap_frac-0.5) > 0.25 else 30.0
            stepv = (target-self.g)*dt/tau
            mx = self.rate*dt
            if stepv > mx: stepv = mx
            elif stepv < -mx: stepv = -mx
            self.g += stepv
        else:
            d = target-self.g
            mx = self.rate*dt
            if d > mx: d = mx
            elif d < -mx: d = -mx
            self.g += d
        e = fac - self.g
        ab = dt/(1.5+dt)
        self.b_lp += (e-self.b_lp)*ab
        cap_des = (e - self.b_lp) + (cap_frac-0.5)*8000000.0
        cap = cap_des
        if cap > cap_kw: cap = cap_kw
        elif cap < -cap_kw: cap = -cap_kw
        if cap > 0:
            mxp = obs["cap_soc_kwh"]*3600000.0/dt*0.98
            if cap > mxp: cap = mxp
        elif cap < 0:
            mxp = (cap_kwh-obs["cap_soc_kwh"])*3600000.0/dt*0.98
            if -cap > mxp: cap = -mxp
        bat = e - cap
        if bat > bat_kw: bat = bat_kw
        elif bat < -bat_kw: bat = -bat_kw
        if bat > 0:
            mxp = obs["battery_soc_kwh"]*3600000.0/dt*0.98
            if bat > mxp: bat = mxp
        elif bat < 0:
            mxp = (bat_kwh-obs["battery_soc_kwh"])*3600000.0/dt*0.98
            if -bat > mxp: bat = -mxp
        cap = e - bat
        if cap > cap_kw: cap = cap_kw
        elif cap < -cap_kw: cap = -cap_kw
        if cap > 0:
            mxp = obs["cap_soc_kwh"]*3600000.0/dt*0.98
            if cap > mxp: cap = mxp
        elif cap < 0:
            mxp = (cap_kwh-obs["cap_soc_kwh"])*3600000.0/dt*0.98
            if -cap > mxp: cap = -mxp
        rem = e - bat - cap
        burner = 0.0
        if rem < 0.0:
            burner = -rem
            head = obs["gpu_max_w"]-obs["gpu_w"]
            if burner > head: burner = head
            if burner < 0.0: burner = 0.0
        return {"burner_w": float(burner), "battery_w": float(bat), "cap_w": float(cap)}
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
