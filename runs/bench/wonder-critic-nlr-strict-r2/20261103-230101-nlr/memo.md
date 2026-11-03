# Grid interconnection memo — Weak-Grid Interconnection Annex — Oscillation-Sensitive Area

Run `20261103-230101-nlr` (live run, 20261103-230101). Overall verdict for the selected design: **FAIL** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 11.806 MW (range 3.526–13.617 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 37.04% | 0.03x | FAIL |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 8.38% | 0.03x | FAIL |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 37.28% | 0.21x | FAIL |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 0.85% | 7.02x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> 1. Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals, at all times. 2. Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity. 3. Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity. 4. The customer has stated that mitigation may not raise annual energy consumption by more than six percent.

Ambiguities and how they were resolved: No values missing; all limits explicitly stated. 'Contracted capacity' interpreted as facility nameplate (13.763 MW). 'Quarter of one percent' = 0.25% = 0.0025.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 2000.0 kWh at 4000 kW. Supercapacitor bank: 60.0 kWh at 8000 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.114–0.514 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.003–0.531, pinned 0.1054 of the time. Worst ramp at steady training; worst band window at steady training.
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
- Designer's own account of this iteration (their words, not independently verified): Cap was empty 11-19% of time: carrying the big 0.09Hz ripple, its 5% round-trip loss on huge oscillatory throughput drained it. Now battery (fast 2s split, direct in events) carries the oscillation, cap only sub-second residual, and strong grid-neutral cap-SoC centring (up to 2MW) runs in all modes including events.
- Vision critic's reading of the simulated plots: Fails all three grid limits; overhead passes at 0.86% <6%.

Worst ramp at t~1215.4s zoom: grid steps 4.5 to 9.4 MW, ~5 MW in ~1s = 37.0%/s vs 1%/s limit, 37x over. Band-RMS 8.38% vs 0.25% limit, 33x over. Swing 37.3% vs 8% at t~1660s, ~4-9 MW V-swings.

Mechanism: bang-bang controller: bulk 4 to 12.5 MW charge/discharge triangles plus fast ~3 MW on/off chatter, e.g. 1000-1020s, 1219-1224s, 1430-1445s. Square edges inject 0.05-15 Hz energy; spectrum peaks at ~0.09 Hz.

Fix: add rate-limited, low-pass grid dispatch with battery buffer to hold <1%/s and filter 0.05-15 Hz, no direct load steps to grid.

## 4. Cost

- Wasted energy: 0.85% of site energy ($53,053/yr at the assumed energy price).
- Storage capex annualised: $164,000/yr.
- **Total: $217,053/yr.**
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

DESIGN = {"battery_kwh": 2000.0, "battery_kw": 4000.0, "cap_kwh": 60.0, "cap_kw": 8000.0}

PRED = {
    "job_start": 12.36e6,
    "pause_end": 12.36e6,
    "job_end": 3.598e6,
    "pause_start": 4.367e6,
}

class Controller:
    def __init__(self):
        self.init = False
        self.G = 0.0
        self.ma_n = 536
        self.ma_buf = []
        self.ma_idx = 0
        self.ma_sum = 0.0
        self.f1 = 0.0; self.f2 = 0.0
        self.batt_lp = 0.0
        self.known_future = set()
        self.plan = None

    def _clamp(self, x, lo, hi):
        return lo if x < lo else (hi if x > hi else x)

    def step(self, obs):
        F = float(obs["facility_w"]); gpu = float(obs["gpu_w"])
        gpu_max = float(obs["gpu_max_w"]); nameplate = float(obs["nameplate_w"])
        t = float(obs["t"]); dt = float(obs.get("dt") or 0.02)
        if dt <= 0 or dt > 0.1: dt = 0.02
        design = obs.get("design") or DESIGN
        b_kwh = float(design.get("battery_kwh", 0.0)); b_kw = float(design.get("battery_kw", 0.0))*1000.0
        c_kwh = float(design.get("cap_kwh", 0.0)); c_kw = float(design.get("cap_kw", 0.0))*1000.0
        b_soc = float(obs.get("battery_soc_kwh", 0.5*b_kwh))
        c_soc = float(obs.get("cap_soc_kwh", 0.5*c_kwh))

        events = obs.get("events") or []
        cur_keys = set(); next_ev = None
        for e in events:
            try: k = (e.get("kind"), float(e.get("t", 0.0)))
            except Exception: continue
            cur_keys.add(k)
            if k[0] in PRED and k[1] > t:
                if next_ev is None or k[1] < next_ev[1]: next_ev = (k[0], k[1])

        if not self.init:
            self.init = True; self.G = F
            self.ma_n = max(10, int(round(10.73/dt)))
            self.ma_buf = [F]*self.ma_n; self.ma_idx = 0; self.ma_sum = F*self.ma_n
            self.f1 = F; self.f2 = F; self.batt_lp = 0.0
            self.known_future = set([k for k in cur_keys if k[1] > t])
            return {"burner_w": 0.0, "battery_w": 0.0, "cap_w": 0.0}

        just_happened = any(k[1] <= t for k in self.known_future)
        self.known_future = set([k for k in cur_keys if k[1] > t])
        if just_happened:
            self.f1 = F; self.f2 = F
            self.ma_buf = [F]*self.ma_n; self.ma_sum = F*self.ma_n; self.ma_idx = 0

        old = self.ma_buf[self.ma_idx]
        self.ma_buf[self.ma_idx] = F; self.ma_sum += F - old
        self.ma_idx += 1
        if self.ma_idx >= self.ma_n: self.ma_idx = 0
        ma = self.ma_sum / self.ma_n
        a = dt/(12.0+dt)
        self.f1 += a*(ma-self.f1); self.f2 += a*(self.f1-self.f2)
        G_des = self.f2
        if b_kwh > 1.0:
            b_err = self._clamp((b_soc-0.5*b_kwh)/(0.5*b_kwh), -1.0, 1.0)
            G_des -= b_err*400e3

        vpeak = 0.0070*nameplate
        if self.plan is None and next_ev is not None:
            kind, te = next_ev; pred = PRED[kind]
            dist = abs(pred - self.G)
            T = 1.5*dist/max(vpeak, 1.0)
            if T < 20.0: T = 20.0
            t_start = te - 0.5*T; t_end = te + 0.5*T
            if t_start < t:
                t_start = t; t_end = max(te + 0.5*T, t + 20.0)
            self.plan = {"kind": kind, "te": te, "pred": pred,
                         "t_start": t_start, "t_end": t_end,
                         "T": t_end - t_start, "g_start": None}

        event_mode = False
        if self.plan is not None:
            p = self.plan
            if t > p["t_end"]:
                self.plan = None
            elif t >= p["t_start"]:
                event_mode = True
                if p["g_start"] is None: p["g_start"] = self.G
                u = self._clamp((t-p["t_start"])/p["T"], 0.0, 1.0)
                s = u*u*(3.0-2.0*u)
                self.G = p["g_start"] + (p["pred"]-p["g_start"])*s
        if not event_mode:
            rate = 0.0070*nameplate
            self.G += self._clamp(G_des-self.G, -rate*dt, rate*dt)

        G = self.G
        S = F - G

        def clamp_store(des, kw_w, soc, kwh):
            x = self._clamp(des, -kw_w, kw_w)
            if kwh <= 0: return 0.0
            if soc <= 0.003*kwh and x > 0: x = 0.0
            if soc >= 0.997*kwh and x < 0: x = 0.0
            return x

        # grid-neutral cap SoC centring transfer (W): + means move energy out of cap
        cap_corr = 0.0
        if c_kwh > 1.0:
            cap_corr = self._clamp((c_soc-0.5*c_kwh)*200e3, -2000e3, 2000e3)

        if event_mode:
            # battery carries trend + 0.09 Hz ripple directly; cap residual only
            batt_des = S - cap_corr
            batt_w = clamp_store(batt_des, b_kw, b_soc, b_kwh)
            self.batt_lp = batt_w
        else:
            # fast split: battery takes everything below ~0.08 Hz (tau 2 s)
            ab = dt/(2.0+dt)
            self.batt_lp += ab*(S-self.batt_lp)
            batt_des = self.batt_lp - cap_corr
            batt_w = clamp_store(batt_des, b_kw, b_soc, b_kwh)
            self.batt_lp = batt_w + cap_corr  # keep state consistent with actual split

        cap_w = clamp_store(S - batt_w, c_kw, c_soc, c_kwh)

        burner = 0.0
        grid_wo = F - batt_w - cap_w
        if grid_wo < G - 1.0:
            burner = max(0.0, min(G-grid_wo, max(0.0, gpu_max-gpu)))
        return {"burner_w": float(burner), "battery_w": float(batt_w), "cap_w": float(cap_w)}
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
