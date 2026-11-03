# Grid interconnection memo — Large Computational Load — Illustrative

Run `20261103-195550-nlr_fast` (live run, 20261103-195550). Overall verdict for the selected design: **PASS** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 10.693 MW (range 3.526–13.592 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 1.60% | 1.25x | PASS |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 0.41% | 1.21x | PASS |
| Peak-to-trough swing | no limit stated | 15.97% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 0.40% | 24.88x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> "The facility's net demand at the point of interconnection shall not change by more than 2 percent of nameplate per second, measured as the change between any two instants one second apart." "Power fluctuations inside the 0.1 Hz to 20 Hz band are of particular concern because they can excite electromechanical modes on the system." "The root-mean-square value of the facility's demand, after removing content outside this band, shall not exceed 0.5 percent of nameplate when evaluated over any 60-second window." "the facility owner will not accept a mitigation that increases total energy drawn from the grid by more than 10 percent compared with operating without mitigation, after accounting for any energy left in on-site storage."

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text. Set swing_max_frac=null per instruction and omitted swing_window_s rather than invent a value. No convention for missing values is stated in the text for swing. Training throughput constraint in Sec 5 is non-numeric and not encoded. Nameplate 13.763 MW given in request is not an encoded field; all limits encoded as fractions of nameplate.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 0.0 kWh at 0 kW. Supercapacitor bank: 40.0 kWh at 6800 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC —–— of capacity, pinned empty or full — of the time; supercapacitor SoC 0.093–0.708, pinned 0.0 of the time. Worst ramp at steady training; worst band window at within 20 s of job_start (t=89.2).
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
- Designer's own account of this iteration (their words, not independently verified): Back off the failed 32kWh/7s-pole step to an intermediate proven point: 40kWh/6.8MW cap, restored 8s two-pole filter and 0.016 ramp rate, SoC bias 4.5MW/unit centred 0.48 clamp 1.8MW. Keeps ~$30k capex saving vs the 45kWh passing design while restoring band-RMS margin.
- Vision critic's reading of the simulated plots: Passes all. Closest is band RMS 0.41% vs 0.50% limit at t=71s window.

Physical: uncontrolled 8-13 MW Hz-level pulsing (middle: 5-10 MW notches at 89-100s; top grey 8-14 MW hash) leaks into 0.1-20Hz regulated band — see spectrum grey >> orange in yellow. Ramp 1.6%/s at 117.4s vs 2% limit ok via slow 4.2→8.1 MW grid ramp 71-89s while storage bridges.

Overhead only 0.4% vs 10%. Cost dominated by capex $30.8k/yr vs $22.6k energy. Trim storage power/energy to use band margin.

## 4. Cost

- Wasted energy: 0.40% of site energy ($22,589/yr at the assumed energy price).
- Storage capex annualised: $30,800/yr.
- **Total: $53,389/yr.**
- Fixed GPU power floor baseline (floor 0.97 of TDP): FAIL at $1,444,466/yr.
- Tuned classical baseline (500 designs tried): best passes at $301,219/yr.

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

DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 40.0, "cap_kw": 6800.0}

class Controller:
    def __init__(self):
        self.G = None
        self.lp1 = None
        self.lp2 = None

    def step(self, obs):
        dt = float(obs.get("dt", 0.02) or 0.02)
        if dt <= 0.0 or dt > 0.1:
            dt = 0.02
        F = float(obs["facility_w"])
        nameplate = float(obs.get("nameplate_w", 13763000.0))
        d = obs.get("design") or {}
        cap_kwh = float(d.get("cap_kwh", 40.0))
        cap_kw = float(d.get("cap_kw", 6800.0))
        soc = float(obs.get("cap_soc_kwh", 0.5 * cap_kwh))
        soc_frac = soc / cap_kwh if cap_kwh > 1e-9 else 0.5
        t = float(obs.get("t", 0.0))

        if self.G is None:
            self.G = F
            self.lp1 = F
            self.lp2 = F

        alpha = 1.0 - math.exp(-dt / 8.0)
        self.lp1 += (F - self.lp1) * alpha
        self.lp2 += (self.lp1 - self.lp2) * alpha
        lp = self.lp2

        bias = -(soc_frac - 0.48) * 4.5e6
        if bias > 1.8e6:
            bias = 1.8e6
        elif bias < -1.8e6:
            bias = -1.8e6
        desired = lp + bias

        R = 0.016 * nameplate

        prev_kind = None
        prev_dt = -1e30
        next_kind = None
        next_te = 1e30
        events = obs.get("events") or []
        for ev in events:
            try:
                te = float(ev.get("t", 0.0))
                kind = ev.get("kind", "")
            except Exception:
                continue
            if te <= t and te > prev_dt:
                prev_dt = te
                prev_kind = kind
            if te > t and te < next_te:
                next_te = te
                next_kind = kind
        dt_next = next_te - t

        mid = 0.57 * nameplate
        hi = 0.81 * nameplate
        lo_end = 3.6e6

        in_pause = (prev_kind == "pause_start" and next_kind == "pause_end")

        if in_pause:
            desired = mid
            if soc_frac < 0.7:
                desired = mid + 5.0e5
        elif next_kind == "pause_start":
            need = abs(mid - self.G) / R if R > 0 else 0.0
            if dt_next <= 0.55 * need + 0.5:
                desired = mid
        elif next_kind == "pause_end" and F < 0.45 * nameplate:
            desired = mid
        elif next_kind in ("job_start",):
            need = abs(hi - self.G) / R if R > 0 else 0.0
            if dt_next <= 0.55 * need + 0.5:
                desired = hi
            elif prev_kind in ("job_end", "pause_start"):
                desired = hi
        elif next_kind == "job_end":
            need = abs(lo_end - self.G) / R if R > 0 else 0.0
            if dt_next <= 0.55 * need + 0.5:
                desired = lo_end
        elif next_kind == "pause_end":
            desired = hi
        elif prev_kind == "job_end":
            desired = lo_end
        elif prev_kind == "pause_end":
            desired = hi

        if soc_frac < 0.10:
            alt = F + 1.2e6
            if alt > desired:
                desired = alt

        dG = desired - self.G
        max_d = R * dt
        if dG > max_d:
            dG = max_d
        elif dG < -max_d:
            dG = -max_d
        self.G += dG

        N = self.G - F
        burner = 0.0
        if N > 0.0 and soc_frac > 0.82:
            fb = (soc_frac - 0.82) / 0.18
            if fb > 1.0:
                fb = 1.0
            burner = N * fb
        cap_w = burner - N
        pmax = cap_kw * 1000.0
        if cap_w > pmax:
            cap_w = pmax
        elif cap_w < -pmax:
            cap_w = -pmax
        head = float(obs.get("gpu_max_w", 0.0)) - float(obs.get("gpu_w", 0.0))
        if burner > head:
            burner = head
        if burner < 0.0:
            burner = 0.0
        return {"burner_w": float(burner), "battery_w": 0.0, "cap_w": float(cap_w)}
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
