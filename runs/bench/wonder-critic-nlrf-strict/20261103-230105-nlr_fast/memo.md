# Grid interconnection memo — Weak-Grid Interconnection Annex — Oscillation-Sensitive Area (ILLUSTRATIVE)

Run `20261103-230105-nlr_fast` (live run, 20261103-230105). Overall verdict for the selected design: **FAIL** (iteration 8, stop reason: max_iters).

## 1. Site

- Workload trace: NREL/NLR Generative AI Workload Power Profiles (CC BY 4.0), Llama-2-70B LoRA, 16x4 H100
- Cluster: 16,384 GPUs at 700 W TDP, 13.763 MW nameplate; mean site draw 10.693 MW (range 3.526–13.592 MW).
- Simulated 1874.0 s at 50.0 Hz.

## 2. Utility requirements, as read by the spec reader

_Limits extracted by muse-spark-1.3 from the utility text; every number below is a fraction of facility nameplate._

| Check | Limit | Achieved | Margin | Result |
|---|---|---|---|---|
| Max ramp rate | at most 1.00% per second over 1.0 s windows | 24.11% | 0.04x | FAIL |
| Oscillation in the regulated band | at most 0.25% RMS in 0.05-15.0 Hz over 60.0 s windows | 5.45% | 0.05x | FAIL |
| Peak-to-trough swing | at most 8.00% within any 10.0 s window | 24.62% | 0.33x | FAIL |
| Wasted energy (overhead) | at most 6.00% extra energy vs uncontrolled | 1.01% | 5.94x | PASS |
| Storage design limits | no C-rate violations | no design problems | — | PASS |


> The utility's own wording behind these limits:
>
> 1. Net demand shall not change faster than one percent of contracted capacity per second, assessed over one-second intervals, at all times. 2. Over any sixty-second period, the RMS of demand fluctuations between 0.05 Hz and 15 Hz shall remain at or below a quarter of one percent of contracted capacity. 3. Within any ten-second interval, demand shall not swing peak-to-trough by more than eight percent of contracted capacity. 4. The customer has stated that mitigation may not raise annual energy consumption by more than six percent.

Ambiguities and how they were resolved: No values missing; all limits stated explicitly. 'Contracted capacity' taken as facility nameplate (13.763 MW). 'Quarter of one percent' interpreted as 0.25% = 0.0025 fraction.

## 3. Selected mitigation (iteration 8, in plain English)

- Facility battery: 3200.0 kWh at 6400 kW. Supercapacitor bank: 25.0 kWh at 4000 kW.
- Power floor use: the burner supplies 0.00% of site energy (mean 0.0 MW); the rest of the smoothing comes from storage.
- Storage duty observed in simulation: battery SoC 0.291–0.529 of capacity, pinned empty or full 0.0 of the time; supercapacitor SoC 0.01–0.544, pinned 0.0 of the time. Worst ramp at within 20 s of job_end (t=1856.2); worst band window at within 20 s of pause_start (t=1613.0).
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
- Designer's own account of this iteration (their words, not independently verified): Diagnosis: battery power (3MW) saturated during transitions/slow swings, cap (40kWh) drained supplying sustained residual, then grid passed through. Fix: battery takes full S directly (no slow split), 6.4MW battery + 4MW cap overflow, larger battery energy.
- Vision critic's reading of the simulated plots: Fails ramp - also band-RMS, swing. Ramp 24.1%/s vs 1%/s limit at t~1855.4s; swing 24.6% vs 8% at t~1850.8s; band-RMS 5.45% vs 0.25% at t~1584s.

Mechanism: controller passes 0.5-1Hz ~8-13.5MW training pulses through to grid (~4-7MW chopping at 1850-1855s, middle) then steps grid ~6.5->3.7MW at end-of-run ~1855s.

Fix: add 1%/s rate-limiter + larger low-pass/storage to hold grid ~11MW flat through pulses/gaps; overhead only 1.0% vs 6% allows it.

## 4. Cost

- Wasted energy: 1.01% of site energy ($56,802/yr at the assumed energy price).
- Storage capex annualised: $211,000/yr.
- **Total: $267,802/yr.**
- Fixed GPU power floor baseline (floor 0.98 of TDP): FAIL at $1,493,104/yr.
- Tuned classical baseline (500 designs tried): best passes at $308,590/yr.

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

DESIGN = {"battery_kwh": 3200.0, "battery_kw": 6400.0, "cap_kwh": 25.0, "cap_kw": 4000.0}

class Controller:
    def __init__(self):
        self.init=False
        self.f=[0.0]*6
        self.grid=0.0
        self.b_frac=0.5
        self.c_frac=0.5
        self.b_mode=0
        self.c_mode=0
    def _detect(self, raw, kwh):
        if raw is None: return 0
        try: v=float(raw)
        except Exception: return 0
        if 0.2<=v<=0.8 and kwh>5: return 1
        if abs(v-500.0*kwh)<=300.0*kwh: return 2
        return 0
    def _conv(self, raw, kwh, mode, fb):
        if raw is None or kwh<=0: return fb
        try: v=float(raw)
        except Exception: return fb
        if mode==1: return max(0.0,min(1.0,v))
        if mode==2: return max(0.0,min(1.0,v/(1000.0*kwh)))
        if 0.0<=v<=kwh*1.3: return v/kwh
        return fb
    def step(self, obs):
        dt=float(obs.get("dt",0.02) or 0.02)
        if dt<=0 or dt>1.0: dt=0.02
        fac=float(obs["facility_w"])
        nameplate=float(obs.get("nameplate_w",0.0) or 0.0)
        if nameplate<=0: nameplate=13763.0
        kw=nameplate/13763.0
        bkwh=3200.0; bkw_o=6400.0*kw; ckwh=25.0; ckw_o=4000.0*kw
        t=float(obs.get("t",0.0))
        if not self.init:
            self.b_mode=self._detect(obs.get("battery_soc_kwh"), bkwh)
            self.c_mode=self._detect(obs.get("cap_soc_kwh"), ckwh)
            for i in range(6): self.f[i]=fac
            self.grid=fac; self.init=True
        self.b_frac=self._conv(obs.get("battery_soc_kwh"), bkwh, self.b_mode, self.b_frac)
        self.c_frac=self._conv(obs.get("cap_soc_kwh"), ckwh, self.c_mode, self.c_frac)
        vin=fac; events=obs.get("events") or []; best=1e18; exp=None
        for e in events:
            try: te=float(e.get("t",0.0)); kind=e.get("kind","")
            except Exception: continue
            dte=te-t
            if 0.0<dte<best:
                best=dte
                if kind=="job_start" or kind=="pause_end": exp=0.81*nameplate
                elif kind=="job_end": exp=0.261*nameplate
                elif kind=="pause_start": exp=0.30*nameplate
                else: exp=None
        if exp is not None and best<=92.0: vin=exp
        a=dt/(6.0+dt); x=vin
        for i in range(6):
            self.f[i]+=a*(x-self.f[i]); x=self.f[i]
        bias=(0.5-self.c_frac)*0.02*nameplate + (0.5-self.b_frac)*0.015*nameplate
        lim=0.02*nameplate
        if bias>lim: bias=lim
        if bias<-lim: bias=-lim
        desired=x+bias
        max_d=0.007*nameplate*dt; d=desired-self.grid
        if d>max_d: d=max_d
        elif d<-max_d: d=-max_d
        self.grid+=d; G=self.grid
        S=fac-G
        bf=self.b_frac; cf=self.c_frac
        batt=S
        if batt>0:
            if bf<0.15: batt*=max(0.0,(bf-0.01)/0.14)
        else:
            if bf>0.85: batt*=max(0.0,(0.99-bf)/0.14)
        if batt>bkw_o: batt=bkw_o
        if batt<-bkw_o: batt=-bkw_o
        cap=S-batt
        if cap>0:
            if cf<0.15: cap*=max(0.0,(cf-0.01)/0.14)
        else:
            if cf>0.85: cap*=max(0.0,(0.99-cf)/0.14)
        if cap>ckw_o: cap=ckw_o
        if cap<-ckw_o: cap=-ckw_o
        resid=S-batt-cap
        burner=0.0
        if resid<0.0:
            gpu=float(obs.get("gpu_w",0.0)); gmax=float(obs.get("gpu_max_w",gpu)); head=gmax-gpu
            if head>0:
                burner=-resid
                if burner>head: burner=head
        self.b_frac=max(0.0,min(1.0,self.b_frac-batt*dt/3600.0/(bkwh*kw)))
        self.c_frac=max(0.0,min(1.0,self.c_frac-cap*dt/3600.0/(ckwh*kw)))
        return {"burner_w":float(burner),"battery_w":float(batt),"cap_w":float(cap)}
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
