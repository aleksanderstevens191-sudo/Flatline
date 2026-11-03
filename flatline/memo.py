"""Interconnection memo: turn a finished agent run into the document a
data-centre team would send its utility.

`write_memo(run_dir)` reads `run.json` (plus the best iteration's code and
diagnostics) and writes `memo.md`. Behavioural statements come only from the
run record — the designer's own rationale, the diagnostics numbers, and the
verifier's report. Nothing is invented.
"""

from __future__ import annotations

import json
from pathlib import Path


# Copied from the README section "What is measured and what is assumed",
# which is the honesty record this memo must repeat.
HONESTY_NOTES = """\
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
  in depth for a research tool, not a security boundary."""


def _pct(v) -> str:
    return f"{v * 100:.2f}%" if isinstance(v, (int, float)) else "—"


def _money(v) -> str:
    return f"${v:,.0f}" if isinstance(v, (int, float)) else "—"


def _result(ok) -> str:
    return "PASS" if ok else "FAIL"


def write_memo(run_dir: str | Path) -> Path:
    run_dir = Path(run_dir)
    run = json.loads((run_dir / "run.json").read_text())
    spec = run["spec"]
    scn = run["scenario"]
    iters = run.get("iterations", [])
    best_iter = run.get("best_iter")
    best = next((i for i in iters if i["iter"] == best_iter), None) if best_iter else None
    focus = best or (iters[-1] if iters else None)
    if focus is None:
        raise ValueError(f"{run_dir} has no iterations to report on")
    rep = focus.get("report") or {}
    metrics = rep.get("metrics", {})
    margins = rep.get("margins") or {}
    cost = rep.get("cost") or {}
    checks = rep.get("checks") or {}
    design = rep.get("design") or {}
    diag = focus.get("diagnostics") or {}
    verdict = bool(rep.get("passed", False))

    ov = metrics.get("overhead_frac")
    ov_margin = round(spec["overhead_max_frac"] / ov, 3) if isinstance(ov, (int, float)) and ov > 0 else None

    def margin(v):
        return f"{v:.2f}x" if isinstance(v, (int, float)) else "—"

    rows = [
        ("Max ramp rate",
         f"at most {_pct(spec.get('ramp_max_frac_per_s'))} per second over "
         f"{spec.get('ramp_window_s')} s windows",
         _pct(metrics.get("ramp_max_frac_per_s")), margin(margins.get("ramp")),
         _result(checks.get("ramp"))),
        ("Oscillation in the regulated band",
         f"at most {_pct(spec.get('band_rms_max_frac'))} RMS in "
         f"{spec.get('band_lo_hz')}-{spec.get('band_hi_hz')} Hz over "
         f"{spec.get('band_window_s')} s windows",
         _pct(metrics.get("band_rms_max_frac")), margin(margins.get("band_rms")),
         _result(checks.get("band_rms"))),
        ("Peak-to-trough swing",
         (f"at most {_pct(spec.get('swing_max_frac'))} within any "
          f"{spec.get('swing_window_s')} s window"
          if spec.get("swing_max_frac") is not None else "no limit stated"),
         _pct(metrics.get("swing_max_frac")), margin(margins.get("swing")),
         _result(checks.get("swing"))),
        ("Wasted energy (overhead)",
         f"at most {_pct(spec.get('overhead_max_frac'))} extra energy vs uncontrolled",
         _pct(ov), margin(ov_margin), _result(checks.get("overhead"))),
        ("Storage design limits",
         "no C-rate violations",
         "; ".join(rep.get("problems") or []) or "no design problems",
         "—", _result(checks.get("design_limits"))),
    ]
    table = ("| Check | Limit | Achieved | Margin | Result |\n"
             "|---|---|---|---|---|\n" + "".join(
                 f"| {lab} | {lim} | {ach} | {mar} | {res} |\n" for lab, lim, ach, mar, res in rows))

    events = scn.get("events", [])
    event_lines = "".join(f"- {e.get('kind')} at t={e.get('t')} s (announced {e.get('t_announce')} s)\n"
                          for e in events) or "- none published\n"

    b = run["baselines"]
    ff, gs = b["fixed_floor"], b["grid_search"]
    ff_rep, gs_best = ff["report"], gs["best"]
    ff_cost = (ff_rep.get("cost") or {}).get("total_usd_per_yr")
    lines = [
        f"# Grid interconnection memo — {spec.get('name', 'unnamed spec')}",
        "",
        f"Run `{run_dir.name}` ({'live' if run.get('live') else 'offline/scripted'} run, "
        f"{run.get('created', '')}). Overall verdict for the selected design: "
        f"**{_result(verdict)}** (iteration {focus['iter']}, stop reason: {run.get('stop_reason')}).",
        "",
        "## 1. Site",
        "",
        f"- Workload trace: {scn.get('source', '')}",
        f"- Cluster: {scn.get('n_gpus', 0):,} GPUs at {scn.get('gpu_tdp_w', 0):.0f} W TDP, "
        f"{scn.get('nameplate_mw', '')} MW nameplate; mean site draw {scn.get('facility_mean_mw', '')} MW "
        f"(range {scn.get('facility_min_mw', '')}–{scn.get('facility_max_mw', '')} MW).",
        f"- Simulated {scn.get('duration_s', '')} s at {scn.get('fs_hz', '')} Hz.",
        "",
        "## 2. Utility requirements, as read by the spec reader",
        "",
        f"_Limits extracted by {run['config'].get('fast_model', 'the spec reader')} "
        f"from the utility text; every number below is a fraction of facility nameplate._",
        "",
        table,
        "",
        "> The utility's own wording behind these limits:",
        ">",
        *[f"> {line}" for line in (spec.get("source_excerpt") or "(no excerpt recorded)").splitlines()],
    ]
    ambiguities = ((run.get("spec_meta") or {}).get("raw") or {}).get("ambiguities")
    if ambiguities:
        lines += ["", f"Ambiguities and how they were resolved: {ambiguities}"]
    lines += [
        "",
        "## 3. Selected mitigation (iteration %d, in plain English)" % focus["iter"],
        "",
        f"- Facility battery: {design.get('battery_kwh', 0):.1f} kWh at {design.get('battery_kw', 0):.0f} kW. "
        f"Supercapacitor bank: {design.get('cap_kwh', 0):.1f} kWh at {design.get('cap_kw', 0):.0f} kW.",
        f"- Power floor use: the burner supplies {_pct(metrics.get('burner_energy_frac'))} of site energy "
        f"(mean {diag.get('burner_mean_mw', '—')} MW); the rest of the smoothing comes from storage.",
        f"- Storage duty observed in simulation: battery SoC {diag.get('battery_soc_min_frac', '—')}–"
        f"{diag.get('battery_soc_max_frac', '—')} of capacity, pinned empty or full "
        f"{diag.get('battery_time_empty_or_full_frac', '—')} of the time; supercapacitor SoC "
        f"{diag.get('cap_soc_min_frac', '—')}–{diag.get('cap_soc_max_frac', '—')}, pinned "
        f"{diag.get('cap_time_empty_or_full_frac', '—')} of the time. "
        f"Worst ramp at {diag.get('worst_ramp_context', '—')}; "
        f"worst band window at {diag.get('worst_band_window_context', '—')}.",
        "- Scheduler events in this run (all published to the controller in advance):",
        event_lines.rstrip(),
        "- Designer's own account of this iteration (their words, not independently verified): "
        f"{focus.get('rationale') or '—'}",
        f"- Vision critic's reading of the simulated plots: {focus.get('critique') or '—'}",
        "",
        "## 4. Cost",
        "",
        f"- Wasted energy: {_pct(ov)} of site energy "
        f"({_money((cost.get('energy_usd_per_yr')))}/yr at the assumed energy price).",
        f"- Storage capex annualised: {_money(cost.get('capex_usd_per_yr'))}/yr.",
        f"- **Total: {_money(cost.get('total_usd_per_yr'))}/yr.**",
        f"- Fixed GPU power floor baseline"
        + (f" (floor {ff.get('floor_frac')} of TDP): {_result(ff_rep.get('passed'))} at "
           f"{_money(ff_cost)}/yr." if ff_cost is not None else ": no passing floor found."),
        f"- Tuned classical baseline ({gs.get('n_evaluated')} designs tried): "
        + (f"best passes at {_money((gs_best['report'].get('cost') or {}).get('total_usd_per_yr'))}/yr."
           if gs_best else "no passing design."),
        "",
        "## 5. Method and limitations",
        "",
        HONESTY_NOTES,
        "",
        "All compliance numbers above come from the deterministic verifier, not from a model: "
        "only it can say pass. Dollar figures use the planning assumptions in `flatline/plant.py`.",
        "",
        f"## Appendix A. Selected controller (iteration {focus['iter']})",
        "",
        "```python",
        focus.get("code", "").rstrip(),
        "```",
        "",
        "## Appendix B. Full utility text, as given to the spec reader",
        "",
        "```",
        (run.get("spec_text") or "").rstrip(),
        "```",
        "",
    ]
    path = run_dir / "memo.md"
    path.write_text("\n".join(lines))
    return path
