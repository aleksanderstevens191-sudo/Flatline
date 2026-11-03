# Physics and verifier review

Independent review of `flatline/plant.py`, `flatline/verifier.py`,
`flatline/baselines.py`, `flatline/traces.py` and `flatline/sandbox.py`,
done as a reviewer: every claim below was either demonstrated with a probe
or a test (confirmed) or is explicitly left as a suspicion with reasoning.
Regression tests for the confirmed bugs are in `tests/test_review.py`.
Default numbers in `ASSUMPTIONS` and `Spec` were not changed.

## Confirmed bugs — tested, then fixed

1. **Band check exempted the first and last 5 s of the trace**
   (`flatline/verifier.py`, `metrics`). The band-passed signal was trimmed
   by `int(5 * fs)` at both ends before the sliding-window RMS, but utility
   specs allow no such exemption. Probe: a 1 Hz burst (2% of nameplate,
   ~1.41% RMS while on, limit 0.5%) present only in the first 4 s measured
   **0.029%**; the identical burst mid-trace measured **0.89%**. A controller
   could hide oscillation at the trace edges — including around job start.
   Fix: no trim (`sosfiltfilt` already pads the signal). Verified that the
   worst-window band RMS of every committed passing run is unchanged
   (its worst window is mid-trace), and guarded by
   `test_band_rms_counts_burst_at_trace_start`.

2. **Ramp metric divided by the requested window, not the sampled window**
   (`flatline/verifier.py:77`, `metrics`). With `ramp_window_s=0.03` at
   50 Hz, `w = round(0.03 * 50) = 2` samples is really 0.04 s, but the code
   divided by 0.03 — a true 1.00%/s ramp reported as **1.33%/s**. Defaults
   (1.0 s) were unaffected, which is why existing tests never saw it.
   Fix: divide by `w / fs`. Guarded by `test_ramp_with_non_divisible_window`.

3. **Overhead measured state-of-charge change from the wrong starting point**
   (`flatline/verifier.py:125-131`, `evaluate`). SoC arrays are recorded
   *after* each step, so `soc[0]` is not the starting inventory; the plant
   starts every store at `initial_soc_frac` of capacity
   (`flatline/plant.py`, `_Store.__init__`). Probe: a battery at a constant
   40 kWh in a 100 kWh design (started at 50 kWh) reported **0** overhead —
   a 10 kWh inventory drawdown was invisible. In real runs the error is one
   step's worth of SoC change (small), but the formula was wrong in
   principle. Fix: measure from `initial_soc_frac * kwh`. Guarded by
   `test_overhead_charges_net_soc_drawdown_from_initial` and
   `test_overhead_credits_net_soc_increase_from_initial`.

4. **Sandbox allow-list could be walked around** (`flatline/sandbox.py`,
   `check_code`). The AST checks banned dunder *attributes*, banned *names*
   and non-allow-listed *imports*, but all of these were accepted:
   - `getattr((), '__class__')`, including the constant-folded spelling
     `'__cl' + 'ass__'` and f-strings — exactly what the attribute ban
     exists to stop;
   - `__builtins__['eval']` — the name `__builtins__` was not banned, and
     subscripting it hands back every banned builtin;
   - numpy's file/native surface under an allowed import: `np.savetxt`,
     `np.load`, `np.ctypeslib.load_library`, `from numpy import savetxt`,
     `import numpy.ctypeslib`, `from numpy import *`. Probe through the real
     `run_controller` path confirmed a controller **writing an arbitrary
     file** (`/tmp/sandbox_escape_probe.txt` was created), despite the
     contract promising model code no file access.
   Fix: `__builtins__` added to `BANNED_NAMES`; a `BANNED_ATTRS` set
   (numpy load/save/text-file/memmap/ctypes names) rejected as attributes,
   as import targets and as from-imports, with star imports rejected;
   `getattr`/`hasattr` calls whose attribute argument statically folds to
   a dunder string are rejected. Plain `getattr(self, 't_train', ...)`
   remains allowed (the hand-written reference controller uses it), and all
   28 committed model-written controllers in `runs/` still pass
   `check_code`. Guarded by `test_sandbox_rejects_allowlist_escapes` and
   `test_sandbox_still_allows_plain_getattr`.

Because the fixes change verifier outputs, the baselines cache was
invalidated: `flatline/baselines.py:147` `_VERSION` 2 → 3 (the cache key
in `run_baselines` does not otherwise include verifier code).

## Checked — no bug found

- **Storage efficiency direction and SoC clipping** (`_Store.apply`,
  `flatline/plant.py:100-129`). Charge stores `drawn * sqrt(rt_eff)`;
  discharge removes `delivered / sqrt(rt_eff)`; clipping at empty/full
  recomputes the delivered power consistently. Probe: 100 kWh drawn →
  95.92 kWh stored → 92.00 kWh delivered, exactly the 0.92 round-trip.
  Guarded by `test_storage_round_trip_efficiency`.
- **Overhead double-counting** (`evaluate`). Storage losses are already in
  `e_grid` because the plant moves less energy than it draws; the SoC term
  only corrects the endpoint inventory. That is not double counting (see
  the valuation caveat below).
- **NaN handling.** Controller outputs pass through `plant._num`
  (non-finite → 0), and `evaluate` fails any run whose grid trace contains
  NaN. `Design.from_dict` also neutralises NaN sizes to 0. No NaN path to
  a pass was found.

## Suspicions — not confirmed, not fixed

1. **Net SoC is valued 1:1 in stored kWh, not in grid kWh**
   (`flatline/verifier.py:132`). Ending 10 kWh down is charged as 10 kWh,
   but restoring that inventory costs `10 / sqrt(rt_eff)` kWh at the meter
   on the way in and returned `10 * sqrt(rt_eff)` on the way out. The
   overhead term therefore misprices a net drawdown by up to ~8% *of the
   net change* (not of total energy). Valuing inventory at par is a
   defensible convention and changing it would move every published cost,
   so this is flagged, not changed.
2. **The sandbox is still not a boundary against dynamic strings.**
   `getattr(x, chr(95) * 2 + 'class' + chr(95) * 2)` builds a dunder name
   at runtime, which no AST check can fold; `"{0.__class__}".format(x)`
   leaks reprs as text; and numpy's full surface cannot be enumerated by
   an attribute denylist. `flatline/sandbox.py:35` closes the spelled-out
   routes, but the module docstring's position stands: this is defence in
   depth, and model code must be run in a container for anything serious.
3. **`metrics` crashes on very short traces** (`flatline/verifier.py:73`).
   A trace no longer than the ramp window makes `np.argmax` raise on an
   empty array, and `sosfiltfilt` has its own minimum length. In the
   sandbox path this still fails safe (the runner reports a crash and the
   design fails), but direct `evaluate` callers get an exception instead
   of a failed report.
4. **Swing windows are strided and one sample short**
   (`flatline/verifier.py:96-101`). Windows start every 0.2 s and span
   `(w - 1) * dt`, so a peak-to-trough pair straddling a stride boundary
   can be slightly underestimated versus a true any-offset window. The
   default spec sets no swing limit (`swing_max_frac=None`), so this has
   no effect on current runs; specs that set one would inherit the bias.
5. **Band edge clamping is silent** (`flatline/verifier.py:67-70`).
   `band_filter` clamps `band_hi_hz` to `0.45 * fs`, and neither
   `evaluate` nor `flatline/sandbox_runner.py:25` calls `Spec.validate`,
   so a spec asking for a band above Nyquist would be silently evaluated
   on a narrower band. Current scenarios run at 50 Hz against a 20 Hz
   band, so nothing published is affected.
6. **Non-dict controller returns escape `simulate`'s error channel**
   (`flatline/plant.py:181`). `controller.step` raising is caught and
   reported as `SimResult.error`, but a step that *returns* a list raises
   `AttributeError` out of `simulate`. The sandbox runner converts that
   to a failed "controller crashed" report, so verdicts are safe; direct
   callers (baselines, tests) crash instead of receiving a report.
7. **Controllers share mutable observation state**
   (`flatline/plant.py:151-172`). `obs["design"]` is the same dict every
   step and `obs["events"]` holds the scenario's own event dicts, so a
   controller can mutate state later steps (and later readers of the
   scenario object) will see. Within one sandboxed run the scenario is
   rebuilt per process, so no verdict was shown to be affected.
8. **Floor bisection assumes monotonicity**
   (`flatline/baselines.py:84-102`). `min_passing_floor` bisects on
   "passes the grid checks" as if it were monotone in floor fraction, and
   the rounded-up floor can exceed 1.0 (where the plant clips the burner
   at TDP headroom anyway). No non-monotone case was demonstrated on the
   real scenario; flagged for anyone reusing it on another spec.

Built with Muse Code.
