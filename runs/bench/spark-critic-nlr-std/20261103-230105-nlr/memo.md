# Grid interconnection memo — Large Computational Load — Power Quality Requirements (ILLUSTRATIVE)

Run `20261103-230105-nlr` (live run, 20261103-230105). Overall verdict for the selected design: **PASS** (iteration 7, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 11.806 MW (range 3.526–13.617 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 2.00% per second over 1.0 s windows | 1.60% | 1.25x | PASS |
| Oscillation in the regulated band | at most 0.50% RMS in 0.1-20.0 Hz over 60.0 s windows | 0.30% | 1.65x | PASS |
| Peak-to-trough swing | no limit stated | 15.95% | — | PASS |
| Wasted energy (overhead) | at most 10.00% extra energy vs uncontrolled | 0.27% | 36.56x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> "shall not change by more than 2 percent of nameplate per second, measured as the change between any two instants one second apart." / "Power fluctuations inside the 0.1 Hz to 20 Hz band" / "shall not exceed 0.5 percent of nameplate when evaluated over any 60-second window." / "increases total energy drawn from the grid by more than 10 percent compared with operating without mitigation"

Ambiguities and how they were resolved: No peak-to-trough swing limit is stated in the text; per instructions set swing_max_frac to null and do not invent a value. All other limits are explicitly stated as percentages of contracted nameplate demand.

## 3. Selected mitigation (iteration 7, in plain English)

- Facility battery: 0.0 kWh at 0 kW. Supercapacitor bank: 65.0 kWh at 9000 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC —–— of capacity, pinned empty or full — of the time; supercapacitor SoC 0.035–0.915, pinned 0.0 of the time. Worst ramp at steady training; worst band window at within 20 s of pause_start (t=1390.0).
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
- Designer's own account of this iteration (their words, not independently verified): Downsize to 65kWh/9MW with strong SoC prepositioning: goal shifts to 0.85 before up-ramps and 0.15 before down-ramps over 70s with 4MW gain/2MW authority, freeing 50kWh swing from a smaller tank. Epoch-flat reference plus 220kW/s centered pre-ramp cuts transition energy to ~40kWh.
- Vision critic's reading of the simulated plots: Passes all limits. Binding limit is 1-s ramp: 1.60%/s vs 2% limit, margin 1.25x.

Occurs on bulk slews: initial 4->11 MW rise ~80-95s, and phase-end drops e.g. zoom t=1371-1390s: grid 11.7->7.7 MW to follow demand drop 13.5->11 MW.

Mechanism: low-pass / storage smoothing of fast GPU step chatter 10.5 <->13.5 MW to ~12 MW grid. Worst 60s window t=1363s gives band RMS 0.30% vs 0.50% limit, margin 1.65x. Overhead 0.27% <<10%.

Cost $64,972/yr = $48k/yr capex + $17k energy. Most valuable change: downsize battery power/energy, allow band RMS closer to 0.50% to cut capex.

## 4. Cost

- Wasted energy: 0.27% of site energy ($16,972/yr at the assumed energy price).
- Storage capex annualised: $48,000/yr.
- **Total: $64,972/yr.**
- Fixed GPU power floor baseline (floor 0.97 of TDP): FAIL at $869,389/yr.
- Tuned classical baseline (500 designs tried): best passes at $291,364/yr.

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
DESIGN = {"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 65.0, "cap_kw": 9000.0}
class Controller:
    def __init__(self):
        self.gref = None
        self.high_mean = 12.36e6
        self.low_mean = 4.0e6
        self.known = {}
        self.slew = 220000.0
        self.Tpre = 18.0
        self.Tsoc = 70.0
    def step(self, obs):
        t = float(obs["t"]); dt = float(obs["dt"])
        if dt <= 0: dt = 0.02
        fac = float(obs["facility_w"])
        gmax = float(obs["gpu_max_w"]); gpu_w = float(obs["gpu_w"])
        cap_soc = float(obs["cap_soc_kwh"])
        des = obs["design"]
        cap_kwh = float(des["cap_kwh"]); cap_kw = float(des["cap_kw"])*1000.0
        if self.gref is None: self.gref = fac
        try: evs = obs.get("events", [])
        except Exception: evs = []
        for e in evs:
            try: self.known[float(e["t"])] = e.get("kind","")
            except Exception: pass
        fut_dt=None; fut_kind=None; past_dt=None; past_kind=None
        for te,k in self.known.items():
            d = te - t
            if d >= 0:
                if fut_dt is None or d < fut_dt: fut_dt=d; fut_kind=k
            else:
                age=-d
                if past_dt is None or age < past_dt: past_dt=age; past_kind=k
        if past_kind in ("job_start","pause_end"): epoch_high=True
        elif past_kind in ("job_end","pause_start"): epoch_high=False
        else:
            mid0=(self.high_mean+self.low_mean)*0.5
            epoch_high = fac>mid0
            if fut_kind in ("job_start","pause_end") and fut_dt is not None and fut_dt>self.Tpre:
                epoch_high=False
        far_fut=(fut_dt is None or fut_dt>40.0); far_past=(past_dt is None or past_dt>40.0)
        if far_fut and far_past:
            b=dt/80.0
            if b>1.0: b=1.0
            if epoch_high: self.high_mean+=(fac-self.high_mean)*b
            else: self.low_mean+=(fac-self.low_mean)*b
        if self.high_mean<9.0e6: self.high_mean=9.0e6
        if self.high_mean>14.0e6: self.high_mean=14.0e6
        if self.low_mean<2.0e6: self.low_mean=2.0e6
        if self.low_mean>7.0e6: self.low_mean=7.0e6
        cur_mean = self.high_mean if epoch_high else self.low_mean
        if fut_dt is not None and fut_dt<=self.Tpre:
            if fut_kind in ("job_start","pause_end"): base_target=self.high_mean
            elif fut_kind in ("job_end","pause_start"): base_target=self.low_mean
            else: base_target=cur_mean
        else: base_target=cur_mean
        # SoC goal preposition over Tsoc horizon
        goal=0.5
        if fut_dt is not None and fut_dt<=self.Tsoc and fut_dt>=0:
            w=1.0-fut_dt/self.Tsoc
            if fut_kind in ("job_start","pause_end"): goal=0.5+0.35*w
            elif fut_kind in ("job_end","pause_start"): goal=0.5-0.35*w
        soc_frac = cap_soc/cap_kwh if cap_kwh>0 else 0.5
        err = goal - soc_frac
        corr = err*4000000.0
        if corr>2000000.0: corr=2000000.0
        elif corr<-2000000.0: corr=-2000000.0
        base_target+=corr
        max_step=self.slew*dt
        dref=base_target-self.gref
        if dref>max_step: dref=max_step
        elif dref<-max_step: dref=-max_step
        self.gref+=dref
        if self.gref<0: self.gref=0.0
        need=self.gref-fac
        avail_kwh=cap_soc-0.02*cap_kwh
        if avail_kwh<0: avail_kwh=0.0
        room_kwh=0.98*cap_kwh-cap_soc
        if room_kwh<0: room_kwh=0.0
        maxdis_step=avail_kwh*3600000.0/dt
        maxchg_step=room_kwh*3600000.0/dt
        if maxdis_step>cap_kw: maxdis_step=cap_kw
        if maxchg_step>cap_kw: maxchg_step=cap_kw
        burner=0.0; capw=0.0
        soc_frac2 = soc_frac
        if need>=0:
            if soc_frac2>0.93:
                bmax=gmax-gpu_w
                if bmax<0: bmax=0.0
                burner=need
                if burner>bmax: burner=bmax
                capw=0.0
                if need>bmax:
                    over=need-bmax; c=over
                    if c>maxchg_step: c=maxchg_step
                    capw=-c
            else:
                c=need
                if c>maxchg_step: c=maxchg_step
                capw=-c
                rem=need-c
                if rem>0:
                    bmax=gmax-gpu_w
                    if bmax<0: bmax=0.0
                    burner=rem
                    if burner>bmax: burner=bmax
        else:
            d=-need
            if d>maxdis_step: d=maxdis_step
            capw=d; burner=0.0
        bmax=gmax-gpu_w
        if bmax<0: bmax=0.0
        if burner<0: burner=0.0
        if burner>bmax: burner=bmax
        return {"burner_w":float(burner),"battery_w":0.0,"cap_w":float(capw)}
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
