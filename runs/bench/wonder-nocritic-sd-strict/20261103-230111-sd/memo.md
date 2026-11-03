# Grid interconnection memo — Weak-Grid Interconnection Annex — Oscillation-Sensitive Area (ILLUSTRATIVE)

Run `20261103-230111-sd` (live run, 20261103-230111). Overall verdict for the selected design: **PASS** (iteration 5, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 9.645 MW (range 3.497–13.501 MW).
- Simulated 1626.6 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 0.41% | 2.43x | PASS |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 0.04% | 6.27x | PASS |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 4.05% | 1.97x | PASS |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 0.64% | 9.32x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> 1. Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals, at all times. 2. Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity. 3. Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity. 4. The customer has stated that mitigation may not raise annual energy consumption by more than six percent.

Ambiguities and how they were resolved: Contracted capacity equated to stated facility nameplate 13.763 MW; no separate contracted value given. All four limits explicitly stated, no defaults needed.

## 3. Selected mitigation (iteration 5, in plain English)

- Facility battery: 4000.0 kWh at 8000 kW. Supercapacitor bank: 20.0 kWh at 8000 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.426–0.508 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.5–0.5, pinned 0.0 of the time. Worst ramp at within 20 s of job_start (t=66.0); worst band window at within 20 s of pause_end (t=1294.2).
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
- Designer's own account of this iteration (their words, not independently verified): Test saturation hypothesis with brute-force capacity: 4000kWh/8MW battery plus 20kWh/8MW cap cover the full 6.8MW step even without pre-positioning, and transition lengthened to 180s. Prior gains from 2->3.6->5MW suggest residual events are power/energy saturation; passing first, cost optimization later.
- Vision critic's reading of the simulated plots: —

## 4. Cost

- Wasted energy: 0.64% of site energy ($32,620/yr at the assumed energy price).
- Storage capex annualised: $260,000/yr.
- **Total: $292,620/yr.**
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

## Appendix A. Selected controller (iteration 5)

```python
import math

DESIGN = {"battery_kwh": 4000.0, "battery_kw": 8000.0, "cap_kwh": 20.0, "cap_kw": 8000.0}

class Controller:
    def __init__(self):
        self.events = {}
        self.ref = None

    def _get(self, e, *names):
        for n in names:
            try:
                v = e.get(n)
            except Exception:
                try:
                    v = getattr(e, n)
                except Exception:
                    v = None
            if v is not None:
                return v
        return None

    def _smooth(self, u):
        if u <= 0.0:
            return 0.0
        if u >= 1.0:
            return 1.0
        return u*u*(3.0-2.0*u)

    def step(self, obs):
        t = float(obs.get("t", 0.0))
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 1.0:
            dt = 0.02
        fac = float(obs["facility_w"])
        gpu = float(obs.get("gpu_w", fac))
        gpu_max = float(obs.get("gpu_max_w", 0.0))
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        design = obs.get("design") or DESIGN
        b_cap = float(design.get("battery_kwh", DESIGN["battery_kwh"]))
        b_kw = float(design.get("battery_kw", DESIGN["battery_kw"]))*1000.0
        c_cap = float(design.get("cap_kwh", DESIGN["cap_kwh"]))
        c_kw = float(design.get("cap_kw", DESIGN["cap_kw"]))*1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_cap))
        c_soc = float(obs.get("cap_soc_kwh", 0.5*c_cap))
        if b_cap > 10.0 and 0.0 <= b_soc <= 1.5:
            b_soc = b_soc*b_cap
        if c_cap > 50.0 and 0.0 <= c_soc <= 1.5:
            c_soc = c_soc*c_cap

        if self.ref is None:
            self.ref = fac

        for e in (obs.get("events") or []):
            te = self._get(e, "t", "time", "t_s", "event_t")
            kind = self._get(e, "kind", "type", "name")
            if te is None or kind is None:
                continue
            try:
                te = float(te)
            except Exception:
                continue
            self.events[(round(te, 3), str(kind))] = (te, str(kind))
        parsed = sorted(self.events.values())

        HIGH = 11.116e6
        LOW = 4.285e6
        if abs(nameplate-13.763e6) > 1.0:
            HIGH = 0.8076*nameplate
            LOW = 0.3113*nameplate

        if parsed:
            first_kind = parsed[0][1]
            base = LOW if first_kind in ("job_start", "pause_end") else HIGH
            target = base
            T = 180.0
            span = HIGH-LOW
            for te, kind in parsed:
                if kind in ("job_start", "pause_end"):
                    delta = span
                elif kind in ("job_end", "pause_start"):
                    delta = -span
                else:
                    continue
                target += delta*self._smooth((t-(te-0.5*T))/T)
            self.ref = target
        else:
            a = 1.0-math.exp(-dt/40.0)
            self.ref += a*(fac-self.ref)
            target = self.ref

        if b_cap > 0:
            corr = (0.5*b_cap-b_soc)*1000.0*3600.0/2400.0
            if corr > 30000.0:
                corr = 30000.0
            elif corr < -30000.0:
                corr = -30000.0
            target += corr

        D = fac-target

        def clamp_store(cmd, kw_w, soc, capkwh):
            if kw_w <= 0.0 or capkwh <= 0.0:
                return 0.0
            if cmd > kw_w:
                cmd = kw_w
            elif cmd < -kw_w:
                cmd = -kw_w
            if cmd > 0.0 and soc <= 0.005*capkwh:
                cmd = 0.0
            if cmd < 0.0 and soc >= 0.995*capkwh:
                cmd = 0.0
            return cmd

        batt = clamp_store(D, b_kw, b_soc, b_cap)
        rem = D-batt
        cap = clamp_store(rem, c_kw, c_soc, c_cap)
        rem = D-batt-cap
        burner = 0.0
        if rem < -1.0:
            burner = -rem
            head = gpu_max-gpu
            if head < 0.0:
                head = 0.0
            if burner > head:
                burner = head
        return {"burner_w": float(max(0.0, burner)), "battery_w": float(batt), "cap_w": float(cap)}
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
