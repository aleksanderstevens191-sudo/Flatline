# Grid interconnection memo — Weak-Grid Interconnection Annex — Oscillation-Sensitive Area

Run `20261103-230105-nlr` (live run, 20261103-230105). Overall verdict for the selected design: **PASS** (iteration 6, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 11.806 MW (range 3.526–13.617 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 0.44% | 2.29x | PASS |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 0.24% | 1.03x | PASS |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 4.35% | 1.84x | PASS |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 0.98% | 6.15x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> 1. Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals, at all times. 2. Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity. 3. Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity. 4. The customer has stated that mitigation may not raise annual energy consumption by more than six percent.

Ambiguities and how they were resolved: No ambiguities; all limits explicitly stated. Facility nameplate 13.763 MW stated in request but name not given, so name field uses annex title.

## 3. Selected mitigation (iteration 6, in plain English)

- Facility battery: 4500.0 kWh at 9000 kW. Supercapacitor bank: 0.0 kWh at 0 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.258–0.513 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC —–—, pinned — of the time. Worst ramp at steady training; worst band window at steady training.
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
- Designer's own account of this iteration (their words, not independently verified): Simplify to proven 4500kWh/9MW direct battery compensation, remove grid-feedback trim and cap transfers, and hard slew-limit grid target to 60kW/s so ramp and 10s swing are bounded by construction. Event cosine targets and tau=90s lowpass feed the slew limiter.
- Vision critic's reading of the simulated plots: —

## 4. Cost

- Wasted energy: 0.98% of site energy ($60,582/yr at the assumed energy price).
- Storage capex annualised: $270,000/yr.
- **Total: $330,582/yr.**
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

## Appendix A. Selected controller (iteration 6)

```python
import math

DESIGN = {"battery_kwh": 4500, "battery_kw": 9000, "cap_kwh": 0, "cap_kw": 0}

class Controller:
    def __init__(self):
        self.init=False
        self.g=0.0; self.f_lp=0.0
        self.train_est=None; self.low_est=None
        self.active=None; self.handled=[]

    def step(self, obs):
        t=float(obs.get("t",0.0)); dt=float(obs.get("dt",0.02))
        if dt<=0: dt=0.02
        fac=float(obs["facility_w"]); gpu=float(obs["gpu_w"])
        gpu_max=float(obs["gpu_max_w"]); nameplate=float(obs.get("nameplate_w",13.763e6))
        b_soc=float(obs.get("battery_soc_kwh",0.0))
        b_kwh=float(DESIGN["battery_kwh"])
        b_kw=float(DESIGN["battery_kw"])*1000.0
        if not self.init:
            self.init=True; self.g=fac; self.f_lp=fac; self.low_est=fac
            if fac>9.0e6: self.train_est=fac
        if fac>9.0e6:
            self.train_est=fac if self.train_est is None else (0.999*self.train_est+0.001*fac)
        elif fac<5.5e6:
            self.low_est=fac if self.low_est is None else (0.999*self.low_est+0.001*fac)
        self.f_lp += (fac-self.f_lp)*(dt/(90.0+dt))

        events=obs.get("events") or []
        cand=None
        for ev in events:
            try:
                te=float(ev.get("t",1e18)); kind=ev.get("kind","")
            except Exception:
                continue
            if kind in ("job_start","pause_end"): start=te-90.0; end=te+20.0
            elif kind in ("job_end","pause_start"): start=te-20.0; end=te+90.0
            else: continue
            key=(te,kind)
            if key in self.handled: continue
            if start<=t<end:
                cand=(key,kind,start,end); break
        if cand is not None and (self.active is None or self.active["key"]!=cand[0]):
            key,kind,start,end=cand
            self.handled.append(key)
            if len(self.handled)>50: self.handled=self.handled[-50:]
            g1=(self.train_est if self.train_est else 0.898*nameplate) if kind in ("job_start","pause_end") else (self.low_est if self.low_est else 0.30*nameplate)
            self.active={"key":key,"kind":kind,"start":start,"end":end,"g0":self.g,"g1":float(g1)}

        # desired grid level
        if self.active is not None:
            ac=self.active
            if t>=ac["end"]:
                self.active=None
                g_des=self.f_lp-max(-400e3,min(400e3,(b_soc-0.5*b_kwh)*1000.0))
            else:
                p=max(0.0,min(1.0,(t-ac["start"])/(ac["end"]-ac["start"])))
                s=0.5-0.5*math.cos(math.pi*p)
                g_des=ac["g0"]+(ac["g1"]-ac["g0"])*s
        else:
            g_des=self.f_lp-max(-400e3,min(400e3,(b_soc-0.5*b_kwh)*1000.0))

        # hard slew limit on grid target: 60 kW/s = 0.0044 frac/s (limit 0.01),
        # 10-s swing at most 0.044 frac (limit 0.08)
        dg=g_des-self.g
        max_dg=60000.0*dt
        if dg>max_dg: dg=max_dg
        elif dg<-max_dg: dg=-max_dg
        self.g+=dg

        C=fac-self.g
        b_cmd=max(-b_kw,min(b_kw,C))
        if b_soc<=0.005*b_kwh and b_cmd>0: b_cmd=0.0
        if b_soc>=0.995*b_kwh and b_cmd<0: b_cmd=0.0
        R=C-b_cmd
        burner=0.0
        if R<0:
            burner=min(-R, max(0.0,gpu_max-gpu))
        return {"burner_w":float(burner),"battery_w":float(b_cmd),"cap_w":0.0}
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
