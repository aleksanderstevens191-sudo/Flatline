# Grid interconnection memo — Large Computational Load — Power Quality Requirements

Run `20261103-230105-sd` (live run, 20261103-230105). Overall verdict for the selected design: **PASS** (iteration 7, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Stable Diffusion training, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 9.645 MW (range 3.497–13.501 MW).
- Simulated 1626.6 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 1.68% | 1.19x | PASS |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 0.40% | 1.25x | PASS |
| Peak-to-trough swing | no limit stated | 16.63% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 5.09% | 1.96x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> The facility's net demand at the point of interconnection shall not change by more than 2 percent of nameplate per second, measured as the change between any two instants one second apart. Power fluctuations inside the 0.1 Hz to 20 Hz band are of particular concern because they can excite electromechanical modes on the system. The root-mean-square value of the facility's demand, after removing content outside this band, shall not exceed 0.5 percent of nameplate when evaluated over any 60-second window. In addition, the facility owner will not accept a mitigation that increases total energy drawn from the grid by more than 10 percent compared with operating without mitigation, after accounting for any energy left in on-site storage.

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text; swing_max_frac set to null and swing_window_s omitted. No convention for missing values is stated in the text. Facility name not given; name set to document title.

## 3. Selected mitigation (iteration 7, in plain English)

- Facility battery: 500.0 kWh at 1000 kW. Supercapacitor bank: 50.0 kWh at 7000 kW.
- Power floor use: the burner supplies 4.84% of site energy (mean 0.467 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.462–0.511 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.494–0.957, pinned 0.0 of the time. Worst ramp at within 20 s of job_end (t=1460.2); worst band window at within 20 s of job_end (t=1460.2).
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
- Designer's own account of this iteration (their words, not independently verified): V-dip preview: sag during pauses, return to TRAIN only when announced pause_end/job_start requires it. Battery 500kWh/1MW charges first on negative offsets, cap overflow, burner last; discharge battery low-pass + cap fast, SoC tapers and recentring kept.
- Vision critic's reading of the simulated plots: Passes all.

Binding is 1-s ramp at t~1457s: 0.0168/s vs 0.02 limit, during controlled tail ramp 11 to 4.3 MW at ~1445-1480s. Next is 0.1-20 Hz RMS 0.40% vs 0.50% in 60-s window t=1424s, where uncontrolled training demand cycles 13.5 to 4.3 MW pauses. Controller holds grid ~11.0 MW with only ~10.2 MW dip at 1438-1440s — pause energy supplied from storage/burner, leaving small in-band residue seen in spectrum.

Overhead only 5.1% vs 10% limit.

Cut cost by de-tuning: allow more in-band swing, e.g. let grid dip to ~8 MW in the 1424s window. Saves $258k/yr grid energy + 4.8% burner fuel and $670k capex storage.

## 4. Cost

- Wasted energy: 5.09% of site energy ($258,087/yr at the assumed energy price).
- Storage capex annualised: $67,000/yr.
- **Total: $325,087/yr.**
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

## Appendix A. Selected controller (iteration 7)

```python
import math

DESIGN = {"battery_kwh": 500.0, "battery_kw": 1000.0, "cap_kwh": 50.0, "cap_kw": 7000.0}

def _clamp(x, lo, hi):
    return lo if x < lo else (hi if x > hi else x)

class Controller:
    def __init__(self):
        self.target = None
        self.vel = 0.0
        self.slow = None
        self.events = {}
        self.rec = 0.0
        self.b_lp = 0.0

    def step(self, obs):
        t = float(obs.get("t", 0.0))
        dt = float(obs.get("dt", 0.02))
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        fac = float(obs["facility_w"])
        gpu = float(obs.get("gpu_w", 0.0))
        gpu_max = float(obs.get("gpu_max_w", gpu))
        nameplate = float(obs.get("nameplate_w", 13.763e6))
        dsgn = obs.get("design", {}) or {}
        cap_kwh = float(dsgn.get("cap_kwh", DESIGN["cap_kwh"]) or 0.0)
        cap_kw = float(dsgn.get("cap_kw", DESIGN["cap_kw"]) or 0.0)
        batt_kwh = float(dsgn.get("battery_kwh", DESIGN["battery_kwh"]) or 0.0)
        batt_kw = float(dsgn.get("battery_kw", DESIGN["battery_kw"]) or 0.0)
        cap_soc = float(obs.get("cap_soc_kwh", 0.5 * cap_kwh))
        batt_soc = float(obs.get("battery_soc_kwh", 0.5 * batt_kwh))
        cap_max = cap_kw * 1000.0 if cap_kwh > 0 else 0.0
        batt_max = batt_kw * 1000.0 if batt_kwh > 0 else 0.0

        for e in obs.get("events", []) or []:
            try:
                self.events[(e.get("kind"), float(e.get("t", 0.0)))] = 1
            except Exception:
                pass
        if len(self.events) > 300:
            self.events = {k: 1 for k in self.events if k[1] > t - 120.0}

        if self.target is None:
            self.target = fac
            self.slow = fac
        a_slow = 1.0 - math.exp(-dt / 12.0)
        self.slow += (fac - self.slow) * a_slow

        TRAIN = 11.116e6
        vmax = 0.0165 * nameplate
        next_up = None
        for (kind, te) in self.events:
            if kind in ("job_start", "pause_end") and te >= t - 0.001:
                if next_up is None or te < next_up:
                    next_up = te

        # Default: lagging/sagging target. Only drive to TRAIN when the
        # announced up-step is close enough that we must start returning:
        # this makes a shallow V-dip in a pause instead of holding flat
        # (burner) or sagging fully (storage exhaustion on the step).
        D = self.slow
        if next_up is not None:
            dist = TRAIN - self.target
            if dist > 0.0:
                if next_up - t <= dist / vmax + 1.0:
                    D = TRAIN
            else:
                D = TRAIN

        amax = vmax / 1.5
        des_vel = _clamp((D - self.target) / 2.0, -vmax, vmax)
        dv = _clamp(des_vel - self.vel, -amax * dt, amax * dt)
        self.vel += dv
        self.target += self.vel * dt

        cap_frac = (cap_soc / cap_kwh) if cap_kwh > 0 else 0.5
        batt_frac = (batt_soc / batt_kwh) if batt_kwh > 0 else 0.5

        err_w = 0.0
        if batt_kwh > 0:
            err_w += (batt_soc - 0.5 * batt_kwh) * 3000.0
        if cap_kwh > 0:
            err_w += (cap_soc - 0.5 * cap_kwh) * 3000.0
        des_rec = _clamp(err_w, -4.0e5, 4.0e5)
        dr = _clamp(des_rec - self.rec, -5.0e4 * dt, 5.0e4 * dt)
        self.rec += dr

        desired_grid = self.target - self.rec
        S = fac - desired_grid  # need (batt+cap discharge) - burner = S
        burner_max = max(0.0, gpu_max - gpu)
        burner = 0.0
        cap = 0.0
        batt = 0.0

        cap_dis_f = _clamp((cap_frac - 0.04) / 0.30, 0.0, 1.0)
        cap_chg_f = _clamp((0.96 - cap_frac) / 0.30, 0.0, 1.0)
        batt_dis_f = _clamp((batt_frac - 0.04) / 0.30, 0.0, 1.0)
        batt_chg_f = _clamp((0.96 - batt_frac) / 0.30, 0.0, 1.0)

        if S >= 0.0:
            a_b = 1.0 - math.exp(-dt / 2.0)
            self.b_lp += (S - self.b_lp) * a_b
            batt = _clamp(self.b_lp, 0.0, batt_max * batt_dis_f)
            cap = S - batt
            if cap > cap_max * cap_dis_f:
                cap = cap_max * cap_dis_f
                batt = _clamp(S - cap, 0.0, batt_max * batt_dis_f)
                cap = S - batt
                if cap > cap_max * cap_dis_f:
                    cap = cap_max * cap_dis_f
            if cap < 0.0:
                cap = 0.0
                batt = _clamp(S, 0.0, batt_max * batt_dis_f)
        else:
            self.b_lp *= math.exp(-dt / 1.0)
            neg = -S
            # Battery charges first (sustained), cap takes the overflow/fast
            # part, burner only what neither store can take.
            charge_batt = min(neg, batt_max * batt_chg_f)
            rem = neg - charge_batt
            charge_cap = min(rem, cap_max * cap_chg_f)
            rem -= charge_cap
            burner = rem
            if burner > burner_max:
                extra = burner - burner_max
                burner = burner_max
                add_c = min(extra, cap_max - charge_cap)
                charge_cap += add_c
                extra -= add_c
                add_b = min(extra, batt_max - charge_batt)
                charge_batt += add_b
            cap = -charge_cap
            batt = -charge_batt

        burner = _clamp(burner, 0.0, burner_max)
        cap = _clamp(cap, -cap_max, cap_max)
        batt = _clamp(batt, -batt_max, batt_max)
        return {"burner_w": float(burner), "battery_w": float(batt), "cap_w": float(cap)}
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
