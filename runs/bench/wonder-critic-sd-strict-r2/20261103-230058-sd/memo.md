# Grid interconnection memo — Weak-Grid Interconnection Annex — Oscillation-Sensitive Area (ILLUSTRATIVE)

Run `20261103-230058-sd` (live run, 20261103-230058). Overall verdict for the selected design: **PASS** (iteration 7, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 9.645 MW (range 3.497–13.501 MW).
- Simulated 1626.6 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 0.51% | 1.97x | PASS |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 0.20% | 1.24x | PASS |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 4.81% | 1.66x | PASS |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 1.45% | 4.14x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> 1. Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals, at all times. 2. Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity. 3. Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity. 4. The customer has stated that mitigation may not raise annual energy consumption by more than six percent.

Ambiguities and how they were resolved: No values missing; all limits explicitly stated. 'one percent' interpreted as 0.01, 'a quarter of one percent' as 0.0025, 'eight percent' as 0.08, 'six percent' as 0.06.

## 3. Selected mitigation (iteration 7, in plain English)

- Facility battery: 250.0 kWh at 500 kW. Supercapacitor bank: 55.0 kWh at 9000 kW.
- Power floor use: the burner supplies 1.05% of site energy (mean 0.101 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.398–0.53 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.009–1.0, pinned 0.0229 of the time. Worst ramp at steady training; worst band window at within 20 s of pause_end (t=1214.2).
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
- Designer's own account of this iteration (their words, not independently verified): Same passing control architecture, downsized storage: battery 1000kWh/2000kW -> 250/500 (it barely cycled), cap 80kWh/10MW -> 55/9MW. Capex drops $1.18M -> $0.57M. Cap still has >2x the per-cycle energy need (~13 kWh per dwell) plus SoC feedback and battery rebalance.
- Vision critic's reading of the simulated plots: Passes all 4: tightest is band-RMS 0.20% vs 0.25% limit, margin 1.24x at t=1195s.

There demand cycles 4.3 MW <-> ~13.5 MW square-wave: low 1166-1192s, high 1192-1206s, low 1206-1212s, high 1212-1225s. Top plot shows this as dense pause_start/end lines 1180-1460s. ~0.05Hz on/off batch-pause energy falls inside 0.05-15Hz regulated band.

Controller low-passes to ~10.3 to 9.1 MW grid drift in zoom, killing spectrum >0.05Hz.

Cost could fall: overhead 1.45% << 6% allowed, capex $570k/$57k-yr dominates $130k-yr total. Raise filter corner / shrink storage-burner headroom to trade RMS margin for capex.

## 4. Cost

- Wasted energy: 1.45% of site energy ($73,545/yr at the assumed energy price).
- Storage capex annualised: $57,000/yr.
- **Total: $130,545/yr.**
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

## Appendix A. Selected controller (iteration 7)

```python
import math

DESIGN = {"battery_kwh": 250.0, "battery_kw": 500.0, "cap_kwh": 55.0, "cap_kw": 9000.0}

class Controller:
    def __init__(self):
        self.target = None
        self.lp1 = None
        self.lp2 = None
        self.seen = set()
        self.pending = []
        self.active = None
        self.high_est = None
        self.low_est = None
        self.pause_starts = []
        self.in_pause = False
        self.pause_since = None
        self.long_pause_ramped = False
        self.known = []

    def _schedule(self, start, end, dest):
        self.pending.append({"start": start, "end": end, "dest": dest, "from": None})
        self.pending.sort(key=lambda d: d["start"])

    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"]); nameplate = float(obs["nameplate_w"])
        if self.target is None:
            self.target = fac; self.lp1 = fac; self.lp2 = fac
            self.high_est = 0.8077 * nameplate
            self.low_est = 0.3115 * nameplate
        self.lp1 += (dt/(40.0+dt))*(fac-self.lp1)
        self.lp2 += (dt/(90.0+dt))*(self.lp1-self.lp2)

        new_long_end = []
        for ev in obs.get("events", []):
            try:
                kind = ev["kind"]; te = float(ev["t"])
            except Exception:
                continue
            key = (kind, te)
            if key in self.seen: continue
            self.seen.add(key)
            self.known.append((te, kind))
            if kind == "pause_start":
                self.pause_starts.append(te)
            elif kind in ("job_start", "job_end"):
                if te > t:
                    dest = self.high_est if kind == "job_start" else self.low_est
                    self._schedule(te-90.0, te+90.0, dest)
            elif kind == "pause_end" and te > t:
                st = None
                for s in self.pause_starts:
                    if s < te and (st is None or s > st): st = s
                if st is not None and (te-st) >= 45.0:
                    new_long_end.append(te)
        for te in new_long_end:
            if self.target < self.high_est - 1200000.0 or (self.active is not None and self.active["dest"] < self.low_est + 500000.0):
                self._schedule(te-90.0, te+90.0, self.high_est)

        latest_kind = None; latest_te = -1.0
        for (te, kind) in self.known:
            if te <= t and te > latest_te:
                latest_te = te; latest_kind = kind
        if latest_kind == "pause_start":
            if not self.in_pause:
                self.in_pause = True; self.pause_since = latest_te; self.long_pause_ramped = False
        elif latest_kind in ("pause_end", "job_start", "job_end"):
            self.in_pause = False; self.pause_since = None

        if self.in_pause and not self.long_pause_ramped and self.pause_since is not None:
            if t - self.pause_since > 40.0:
                has_end = any(k == "pause_end" and te2 > self.pause_since for (te2, k) in self.known)
                if not has_end:
                    self.active = None
                    self.pending = [p for p in self.pending if p["dest"] > self.low_est + 500000.0]
                    self._schedule(t, t+180.0, self.low_est)
                    self.long_pause_ramped = True

        if self.active is None and self.pending and self.pending[0]["start"] <= t:
            self.active = self.pending.pop(0)
            self.active["from"] = self.target

        if self.active is not None:
            seg = self.active
            p = (t - seg["start"]) / max(1.0, seg["end"]-seg["start"])
            if p >= 1.0:
                self.target = seg["dest"]; self.active = None
                self.lp1 = seg["dest"]; self.lp2 = seg["dest"]
            else:
                if p < 0.0: p = 0.0
                s = 0.5 - 0.5*math.cos(math.pi*p)
                self.target = seg["from"] + (seg["dest"]-seg["from"])*s
        else:
            design = obs["design"]
            bkwh = float(design.get("battery_kwh",0.0)); ckwh = float(design.get("cap_kwh",0.0))
            off = 0.0
            if bkwh > 0:
                off += -(float(obs["battery_soc_kwh"]) - 0.5*bkwh)*3000.0
            if ckwh > 0:
                off += -(float(obs["cap_soc_kwh"]) - 0.5*ckwh)*15000.0
            if off > 700000.0: off = 700000.0
            elif off < -700000.0: off = -700000.0
            imminent = False
            for p in self.pending:
                if p["start"] - t < 30.0:
                    imminent = True; break
            goal = self.target if imminent else self.lp2 + off
            diff = goal - self.target
            maxstep = 70000.0*dt
            if diff > maxstep: diff = maxstep
            elif diff < -maxstep: diff = -maxstep
            self.target += diff
            if abs(fac - self.lp2) < 0.02*nameplate:
                if fac > 0.55*nameplate:
                    self.high_est += (dt/(60.0+dt))*(self.lp2-self.high_est)
                elif fac < 0.45*nameplate:
                    self.low_est += (dt/(60.0+dt))*(self.lp2-self.low_est)

        delta = self.target - fac
        s_des = -delta

        design = obs["design"]
        bkwh = float(design.get("battery_kwh",0.0)); bkw = float(design.get("battery_kw",0.0))*1000.0
        ckwh = float(design.get("cap_kwh",0.0)); ckw = float(design.get("cap_kw",0.0))*1000.0
        bsoc = float(obs["battery_soc_kwh"]); csoc = float(obs["cap_soc_kwh"])

        def clip(cmd, kw, soc, kwh):
            if kw <= 0 or kwh <= 0: return 0.0
            if cmd > kw: cmd = kw
            elif cmd < -kw: cmd = -kw
            if cmd > 0:
                mx = soc*3.6e6/dt*0.98
                if cmd > mx: cmd = mx
            elif cmd < 0:
                mx = (kwh-soc)*3.6e6/dt*0.98
                if cmd < -mx: cmd = -mx
            return cmd

        batt_cmd = s_des
        if batt_cmd > bkw: batt_cmd = bkw
        elif batt_cmd < -bkw: batt_cmd = -bkw
        batt_cmd = clip(batt_cmd, bkw, bsoc, bkwh)
        cap_cmd = s_des - batt_cmd
        if ckwh > 0 and bkwh > 0:
            dev_c = csoc - 0.5*ckwh
            reb = dev_c*3600.0/30.0*1000.0
            if reb > 1500000.0: reb = 1500000.0
            elif reb < -1500000.0: reb = -1500000.0
            batt2 = clip(batt_cmd - reb, bkw, bsoc, bkwh)
            applied = batt_cmd - batt2
            batt_cmd = batt2
            cap_cmd += applied
        cap_cmd = clip(cap_cmd, ckw, csoc, ckwh)

        burner = delta + batt_cmd + cap_cmd
        max_burn = float(obs["gpu_max_w"]) - float(obs["gpu_w"])
        if max_burn < 0: max_burn = 0.0
        if burner < 0.0: burner = 0.0
        elif burner > max_burn: burner = max_burn
        return {"burner_w": float(burner), "battery_w": float(batt_cmd), "cap_w": float(cap_cmd)}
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
