# Grid interconnection memo — Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

Run `20261103-230111-sd` (live run, 20261103-230111). Overall verdict for the selected design: **FAIL** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 9.645 MW (range 3.497–13.501 MW).
- Simulated 1626.6 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 42.80% | 0.05x | FAIL |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 6.82% | 0.07x | FAIL |
| Peak-to-trough swing | no limit stated | 63.61% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 0.25% | 40.53x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> Ramp: "The facility's net demand at the point of interconnection shall not change by more than 2 percent of nameplate per second, measured as the change between any two instants one second apart." Oscillation: "Power fluctuations inside the 0.1 Hz to 20 Hz band are of particular concern..." "The root-mean-square value of the facility's demand, after removing content outside this band, shall not exceed 0.5 percent of nameplate when evaluated over any 60-second window." Efficiency: "the facility owner will not accept a mitigation that increases total energy drawn from the grid by more than 10 percent compared with operating without mitigation, after accounting for any energy left in on-site storage."

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text, so swing_max_frac is set to null per tool definition. All other values are explicitly stated. Facility nameplate (13.763 MW) is given in the prompt, not the requirement text, and is not encoded in this tool call which uses fractions of nameplate.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 0.0 kWh at 0 kW. Supercapacitor bank: 60.0 kWh at 9000 kW.
- Power floor use: the burner supplies 0.01% of site energy (mean 0.001 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC —–— of capacity, pinned empty or full — of the time; supercapacitor SoC 0.0–0.98, pinned 0.0968 of the time. Worst ramp at within 20 s of pause_end (t=1194.2); worst band window at within 20 s of pause_end (t=1194.2).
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
- Designer's own account of this iteration (their words, not independently verified): Level-tracking with centered pre-ramps: grid follows pause/job DC levels (not mean) so long dwells cost zero energy; nearest announced event triggers ramp need/2 early to center transition and halve storage energy. Cap absorbs ripple + transitions. Fixes depletion from mean-hold.
- Vision critic's reading of the simulated plots: Fails ramp and 0.1-20Hz oscillation.

Ramp: 42.8%/s at t=1203.5s vs 2%/s limit. Band-RMS: 6.82% at t=1158s vs 0.50% limit, ~13.6x over.

Where: t=1115-1445s dense pause-start/end cycling. Top: grid 5-13MW sawtooth. Zoom: demand steps 4.3 to ~13.5MW at ~1192s and ~1212s, ~9MW in <1s, repeating ~20s period.

Mechanism: storage too small to ride through. Controller holds grid at 7-9MW while discharging, empties, then grid snaps to load: e.g. 13.2 to 7.2MW at ~1203-1204s. Snap injects broadband power in regulated band - bottom spectrum: controlled ~ uncontrolled in 0.1-20Hz.

Fix: add energy+power to cover full 60s window: ~9MW x 60s ~150kWh usable plus headroom, with ramp-limited grid reference.

## 4. Cost

- Wasted energy: 0.25% of site energy ($12,508/yr at the assumed energy price).
- Storage capex annualised: $45,000/yr.
- **Total: $57,508/yr.**
- Fixed GPU power floor baseline (floor 0.96 of TDP): FAIL at $1,930,692/yr.
- Tuned classical baseline (500 designs tried): best passes at $301,255/yr.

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
DESIGN = {"battery_kwh": 0.0, "battery_kw": 0.0, "cap_kwh": 60.0, "cap_kw": 9000.0}
class Controller:
    def __init__(self):
        self.tgt = None
        self.high = 11.15e6
        self.low = 4.30e6
        self.RMAX = 200.0e3
        self.CAP = 60.0
        self.SOC_T = 30.0
        self.off_f = 0.0
        self.BUF = 2.0
    def step(self, obs):
        fac = obs["facility_w"]
        dt = obs["dt"]
        t = obs["t"]
        if dt <= 0:
            dt = 0.02
        if self.tgt is None:
            self.tgt = fac
        try:
            evs = obs.get("events", [])
        except Exception:
            evs = []
        last_job_t = None
        last_job_k = None
        last_pause_t = None
        last_pause_k = None
        nd = None
        nLn_kind = None
        for e in evs:
            try:
                te = float(e["t"]); k = e["kind"]
            except Exception:
                continue
            d = te - t
            if d <= 0.0:
                if k == "job_start" or k == "job_end":
                    if last_job_t is None or te > last_job_t:
                        last_job_t = te; last_job_k = k
                elif k == "pause_start" or k == "pause_end":
                    if last_pause_t is None or te > last_pause_t:
                        last_pause_t = te; last_pause_k = k
            else:
                if d > 95.0:
                    continue
                if k not in ("job_start","job_end","pause_start","pause_end"):
                    continue
                if nd is None or d < nd:
                    nd = d; nLn_kind = k
        if last_job_k == "job_start":
            in_job = True
        elif last_job_k == "job_end":
            in_job = False
        else:
            in_job = fac > 8.0e6
        if last_pause_k == "pause_start":
            in_pause = True
        elif last_pause_k == "pause_end":
            in_pause = False
        else:
            in_pause = False
        # adapt levels (only when settled near them)
        if fac > 9.0e6:
            self.high += (fac - self.high) * dt / 30.0
        elif fac < 7.0e6:
            self.low += (fac - self.low) * dt / 30.0
        # current level
        if (not in_job) or (in_job and in_pause):
            Lc = self.low
        else:
            Lc = self.high
        # next level
        Ln = None
        if nLn_kind == "job_start" or nLn_kind == "pause_end":
            Ln = self.high
        elif nLn_kind == "job_end" or nLn_kind == "pause_start":
            Ln = self.low
        des = Lc
        if Ln is not None and nd is not None:
            need = abs(Ln - self.tgt) / self.RMAX
            # centered ramp: start need/2 before event
            if nd <= need * 0.5 + self.BUF:
                des = Ln
            else:
                des = Lc
        # rate limit
        dd = des - self.tgt
        mx = self.RMAX * dt
        if dd > mx:
            dd = mx
        elif dd < -mx:
            dd = -mx
        self.tgt += dd
        # SoC recenter (slow, small)
        cap_soc = obs["cap_soc_kwh"]
        off_raw = (self.SOC_T - cap_soc) * 1000.0
        if off_raw > 50.0e3:
            off_raw = 50.0e3
        elif off_raw < -50.0e3:
            off_raw = -50.0e3
        ao = dt / (30.0 + dt)
        self.off_f += (off_raw - self.off_f) * ao
        tgt_eff = self.tgt + self.off_f
        net = fac - tgt_eff
        cap_cmd = net
        if cap_cmd > 9000.0e3:
            cap_cmd = 9000.0e3
        elif cap_cmd < -9000.0e3:
            cap_cmd = -9000.0e3
        if cap_cmd > 0.0:
            if cap_soc < 2.0:
                cap_cmd *= max(cap_soc / 2.0, 0.0)
                if cap_soc <= 0.02:
                    cap_cmd = 0.0
        else:
            head = self.CAP - cap_soc
            if head < 2.0:
                cap_cmd *= max(head / 2.0, 0.0)
                if head <= 0.02:
                    cap_cmd = 0.0
        uncovered = net - cap_cmd
        burner = 0.0
        if uncovered < 0.0:
            need_b = -uncovered
            mb = obs["gpu_max_w"] - obs["gpu_w"]
            if mb < 0:
                mb = 0.0
            if need_b > mb:
                need_b = mb
            burner = need_b
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_cmd)}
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
