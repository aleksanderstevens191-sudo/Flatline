"""The Flatline agent.

Three roles, two Meta models, one deterministic judge:

* Spec reader  (Muse Spark)  -- turns a utility's power-quality requirements, written in
                                prose, into the verifier's machine-checkable limits.
* Designer     (Muse Wonder) -- writes a complete controller (Python) plus a storage design,
                                reads the verifier's report and the critic's notes, rewrites.
* Critic       (Muse Spark)  -- *looks at* the rendered waveform and spectrum (image input)
                                and says, in plain words, what is failing and why.
* Verifier     (code)        -- the only thing allowed to say "pass". See verifier.py.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .baselines import run_baselines
from .plant import ASSUMPTIONS
from .plots import critic_png
from .sandbox import ALLOWED_IMPORTS, run_controller
from .traces import load_scenario, Scenario
from .verifier import Spec, score

DESIGNER_MODEL = "muse-wonder-1.0"
FAST_MODEL = "muse-spark-1.3"


@dataclass
class AgentConfig:
    scenario: str = "nlr"
    spec_path: str = "specs/illustrative_large_load.md"
    designer_model: str = DESIGNER_MODEL
    fast_model: str = FAST_MODEL
    max_iters: int = 8
    patience: int = 2               # stop after this many passing iterations without >2% gain
    use_critic: bool = True
    reasoning_effort: str | None = "medium"
    quick_baselines: bool = False
    out_dir: str = "runs"
    extra: dict = field(default_factory=dict)


SPEC_TOOL = {
    "type": "function",
    "function": {
        "name": "set_constraints",
        "description": "Record the machine-checkable limits extracted from the utility's requirements.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "ramp_window_s": {"type": "number", "description": "window for ramp measurement, s"},
                "ramp_max_frac_per_s": {"type": "number", "description": "max ramp as a fraction of facility nameplate per second (2%/s -> 0.02)"},
                "band_lo_hz": {"type": "number"},
                "band_hi_hz": {"type": "number"},
                "band_rms_max_frac": {"type": "number", "description": "max RMS of band-passed power as fraction of nameplate (0.5% -> 0.005)"},
                "band_window_s": {"type": "number", "description": "sliding window over which band RMS is evaluated, s"},
                "swing_window_s": {"type": "number"},
                "swing_max_frac": {"type": ["number", "null"], "description": "max peak-to-trough within swing_window_s as fraction of nameplate; null if the text sets no such limit"},
                "overhead_max_frac": {"type": "number", "description": "max extra energy vs. uncontrolled, as a fraction (10% -> 0.10)"},
                "source_excerpt": {"type": "string", "description": "the sentences each number came from, quoted"},
                "ambiguities": {"type": "string", "description": "anything unclear and how you resolved it"},
            },
            "required": ["name", "ramp_window_s", "ramp_max_frac_per_s", "band_lo_hz", "band_hi_hz",
                         "band_rms_max_frac", "band_window_s", "overhead_max_frac", "source_excerpt"],
        },
    },
}

PROPOSE_TOOL = {
    "type": "function",
    "function": {
        "name": "propose_controller",
        "description": "Submit a complete controller module to be simulated and verified.",
        "parameters": {
            "type": "object",
            "properties": {
                "rationale": {"type": "string", "description": "<=120 words: the idea and what changed vs. the last attempt"},
                "code": {"type": "string", "description": "complete Python module defining DESIGN and class Controller"},
            },
            "required": ["rationale", "code"],
        },
    },
}


def _png_data_url(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode()


def _tool_args(msg) -> dict:
    calls = getattr(msg, "tool_calls", None) or []
    if not calls:
        content = (getattr(msg, "content", "") or "").strip()
        # tolerate models that answer with a JSON object instead of a tool call
        try:
            start = content.index("{")
            return json.loads(content[start:content.rindex("}") + 1])
        except ValueError:
            raise ValueError("model replied without a tool call") from None
    return json.loads(calls[0].function.arguments)


def trace_facts(scn: Scenario) -> dict:
    """Numbers about the workload the designer can reason from (no solution hints)."""
    f = scn.facility_w
    ev = {e["kind"]: e["t"] for e in scn.events}
    t = scn.t
    m = np.ones_like(t, bool)
    if "job_start" in ev:
        m &= t > ev["job_start"] + 60
    if "job_end" in ev:
        m &= t < ev["job_end"] - 10
    for e in scn.events:
        if e["kind"] == "pause_start":
            m &= ~((t > e["t"] - 5) & (t < e["t"] + 25))
    seg = f[m]
    spec = np.abs(np.fft.rfft(seg - seg.mean())) ** 2
    freqs = np.fft.rfftfreq(len(seg), scn.dt)
    k = int(np.argmax(spec[1:]) + 1)
    return {
        "nameplate_mw": round(scn.nameplate_w / 1e6, 3),
        "gpu_max_mw": round(scn.gpu_max_w / 1e6, 3),
        "base_load_mw": round(scn.base_w / 1e6, 3),
        "idle_before_job_mw": round(float(np.median(f[t < ev.get("job_start", 0) - 5])) / 1e6, 3) if "job_start" in ev else None,
        "steady_training_mean_mw": round(float(seg.mean()) / 1e6, 3),
        "steady_training_p5_p95_mw": [round(float(np.percentile(seg, 5)) / 1e6, 3), round(float(np.percentile(seg, 95)) / 1e6, 3)],
        "dominant_oscillation_hz": round(float(freqs[k]), 4),
        "after_job_end_mw": round(float(np.median(f[t > ev["job_end"] + 5])) / 1e6, 3) if "job_end" in ev and (t > ev["job_end"] + 5).any() else None,
        "duration_s": round(scn.n * scn.dt, 1),
        "steps": scn.n,
    }


def designer_system_prompt(scn: Scenario, spec: Spec, baselines: dict) -> str:
    a = ASSUMPTIONS
    gs = baselines["grid_search"]
    gs_best = gs["best"]
    closest = sorted([p for p in gs["points"] if p["metrics"]],
                     key=lambda p: max(p["metrics"]["ramp_max_frac_per_s"] / spec.ramp_max_frac_per_s,
                                       p["metrics"]["band_rms_max_frac"] / spec.band_rms_max_frac))[:1]
    ff = baselines["fixed_floor"]
    base_summary = {
        "no_control": {"metrics": baselines["no_control"]["metrics"]},
        "fixed_gpu_power_floor": {"min_floor_frac_passing_grid_checks": ff["floor_frac"],
                                  "passed": ff["report"].get("passed"),
                                  "metrics": ff["report"].get("metrics"), "cost": ff["report"].get("cost")},
        "tuned_lowpass_plus_storage_grid_search": {
            "n_designs_tried": gs["n_evaluated"],
            "best_passing": (None if not gs_best else {"params": gs_best["params"], "design": gs_best["report"]["design"],
                                                       "cost": gs_best["report"]["cost"]}),
            "closest_failing": closest[0] if closest and not gs_best else None,
        },
    }
    return f"""You are a power-electronics and control engineer. You design the controller that lets an
AI training cluster connect to the grid: the site's grid draw must satisfy the utility's
power-quality limits while training runs at full speed. Training must never be slowed.

## The plant (simulated at {scn.fs:.0f} Hz, {scn.n} steps)
Each step your controller receives `obs` and returns actuator commands. The grid draw is
    grid_w = facility_w + burner_w - battery_w - cap_w
* `burner_w` >= 0: extra GPU power burned on top of the training demand (firmware power floor
  / filler kernels). Limited to gpu_max_w - gpu_w. Every joule is wasted energy.
* `battery_w`: facility battery. +discharge (lowers grid draw), -charge. |battery_w| <= battery_kw.
  Round-trip efficiency {a['battery_round_trip_eff']}. battery_kw <= {a['battery_max_c_rate']} x battery_kwh.
* `cap_w`: supercapacitor bank. Same sign convention. Round-trip efficiency {a['cap_round_trip_eff']}.
  cap_kw <= {a['cap_max_c_rate']:.0f} x cap_kwh (it can empty in ~2 s).
Commands outside physical limits (power, SoC 0..capacity) are clipped by the plant; clipping is
reported back to you. Both stores start at {a['initial_soc_frac']:.0%} state of charge.

`obs` keys: t (s), dt (s), gpu_w (training GPU demand now, W), facility_w (gpu_w + base load, W),
gpu_max_w, base_w, nameplate_w, grid_w_prev, battery_soc_kwh, cap_soc_kwh,
design (your DESIGN dict), events (list of scheduler announcements already published:
dicts with kind in job_start/job_end/pause_start/pause_end, t = when it will happen,
t_announce = when it was announced). You do NOT see future demand; only what is in obs.

## Workload (measured, not synthetic unless noted)
{json.dumps(scn.summary()['notes'])}
Facts: {json.dumps(trace_facts(scn))}
All events in this run: they are published to you only at t_announce.

## Grid limits you must meet (fractions of facility nameplate {scn.nameplate_w / 1e6:.3f} MW)
{json.dumps({k: v for k, v in spec.to_dict().items() if k != 'source_excerpt'})}
Checked by a deterministic verifier: max |P(t+w)-P(t)|/w; worst sliding-window RMS of power
band-passed to [band_lo_hz, band_hi_hz]; optional peak-to-trough swing; and energy overhead
vs. uncontrolled (including storage losses and net state-of-charge change).

## Objective
Pass every check. Then minimise total_usd_per_yr = wasted energy at ${a['energy_usd_per_mwh']:.0f}/MWh
+ storage capex / {a['capex_years']:.0f} yr. Capex: battery ${a['battery_usd_per_kwh']:.0f}/kWh +
${a['battery_usd_per_kw']:.0f}/kW; supercap ${a['cap_usd_per_kwh']:.0f}/kWh + ${a['cap_usd_per_kw']:.0f}/kW.

## Baselines you must beat (already computed)
{json.dumps(base_summary, default=float)}

## How to answer
Call `propose_controller` with a complete module:
```
import math            # allowed imports: {sorted(ALLOWED_IMPORTS)}
DESIGN = {{"battery_kwh": 0, "battery_kw": 0, "cap_kwh": 0, "cap_kw": 0}}
class Controller:
    def __init__(self): ...
    def step(self, obs): return {{"burner_w": 0.0, "battery_w": 0.0, "cap_w": 0.0}}
```
step() runs {scn.n} times: keep it O(1) and pure Python/math (numpy per-step is slow).
No file, network, or process access. You will get the verifier report, diagnostics and a
critic's reading of the plots back, then you iterate. Think about the physics; invent the
control structure the problem needs rather than tuning a generic one."""


def diagnostics(scn: Scenario, rep: dict) -> dict:
    arr = rep.get("_arrays")
    if not arr:
        return {}
    d = rep.get("design", {})
    out = {}
    for store, soc_key, cap_key in (("battery", "battery_soc_kwh", "battery_kwh"), ("cap", "cap_soc_kwh", "cap_kwh")):
        cap = d.get(cap_key, 0) or 0
        if cap > 0:
            soc = arr[soc_key]
            out[f"{store}_soc_min_frac"] = round(float(soc.min() / cap), 3)
            out[f"{store}_soc_max_frac"] = round(float(soc.max() / cap), 3)
            out[f"{store}_time_empty_or_full_frac"] = round(float(((soc < 0.01 * cap) | (soc > 0.99 * cap)).mean()), 4)
    out["burner_mean_mw"] = round(float(arr["burner_w"].mean()) / 1e6, 3)

    def phase(t):
        ev = scn.events
        lab = "steady training"
        for e in ev:
            if abs(t - e["t"]) < 20:
                return f"within 20 s of {e['kind']} (t={e['t']})"
        return lab

    m = rep.get("metrics", {})
    if m:
        out["worst_ramp_context"] = phase(m["ramp_worst_t"])
        out["worst_band_window_context"] = phase(m["band_rms_worst_t"] + 30)
    return out


def _public_report(rep: dict) -> dict:
    return {k: v for k, v in rep.items() if not k.startswith("_")}


class Agent:
    def __init__(self, llm, cfg: AgentConfig, log=print):
        self.llm = llm
        self.cfg = cfg
        self.log = log

    # ---- plumbing ----------------------------------------------------------------------
    def _call_for_tool(self, *, model: str, messages: list, tool: dict, max_tokens: int,
                       effort: str | None, tag: str, tries: int = 3):
        """Call until the model returns the tool call. Reasoning models can spend their whole
        output budget thinking, so each retry nudges and doubles the budget. Nudges stay out
        of the caller's conversation."""
        name = tool["function"]["name"]
        msgs = list(messages)
        last = None
        for attempt in range(tries):
            msg = self.llm.chat(model=model, messages=msgs, tools=[tool],
                                tool_choice={"type": "function", "function": {"name": name}},
                                max_tokens=max_tokens, reasoning_effort=effort,
                                tag=tag if attempt == 0 else f"{tag}-retry{attempt}")
            try:
                return msg, _tool_args(msg)
            except (ValueError, json.JSONDecodeError) as exc:
                last = exc
                self.log(f"      {tag}: no usable `{name}` call (attempt {attempt + 1}); retrying")
                msgs = list(messages) + [{"role": "user", "content":
                        f"Respond now by calling `{name}`. Keep reasoning brief; put the substance in the arguments."}]
                max_tokens *= 2
        raise ValueError(f"{model} did not return a `{name}` call after {tries} attempts: {last}")

    # ---- roles -------------------------------------------------------------------------
    def read_spec(self, text: str, scn: Scenario) -> tuple[Spec, dict]:
        msgs = [
            {"role": "system", "content": "You convert utility interconnection requirements into exact numeric limits. "
                                          "Use fractions, not percents. Do not invent limits the text does not state; "
                                          "if a value is missing, use the convention stated in the text, and explain in `ambiguities`."},
            {"role": "user", "content": f"Facility nameplate is {scn.nameplate_w / 1e6:.3f} MW. Extract the limits:\n\n{text}"},
        ]
        _, raw = self._call_for_tool(model=self.cfg.fast_model, messages=msgs, tool=SPEC_TOOL,
                                     max_tokens=8000, effort="low", tag="spec")
        spec = Spec.from_dict(raw)
        problems = spec.validate(scn.fs)
        return spec, {"raw": raw, "problems": problems}

    def critique(self, scn: Scenario, spec: Spec, rep: dict, png: bytes) -> str:
        public = {k: rep.get(k) for k in ("passed", "checks", "metrics", "margins", "cost", "problems", "clipped_steps")}
        msgs = [
            {"role": "system", "content": "You are a grid-integration engineer reviewing a controller's simulated result. "
                                          "Read the plots carefully. In <=120 words: which limit fails or binds, where in time, "
                                          "what physical mechanism causes it, and the single most valuable change. If it passes, "
                                          "say where cost could fall. Be concrete; cite times and MW from the figure."},
            {"role": "user", "content": [
                {"type": "text", "text": f"Limits: {json.dumps(spec.to_dict())}\nVerifier: {json.dumps(public, default=float)}"},
                {"type": "image_url", "image_url": {"url": _png_data_url(png)}},
            ]},
        ]
        msg = self.llm.chat(model=self.cfg.fast_model, messages=msgs, max_tokens=6000,
                            reasoning_effort="low", tag="critic")
        return (getattr(msg, "content", "") or "").strip()

    # ---- main loop ---------------------------------------------------------------------
    def run(self) -> dict:
        cfg = self.cfg
        t0 = time.time()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out = Path(cfg.out_dir) / f"{stamp}-{cfg.scenario.replace('+', '_')}"
        out.mkdir(parents=True, exist_ok=True)
        scn = load_scenario(cfg.scenario)
        spec_text = Path(cfg.spec_path).read_text()

        self.log(f"[1/4] Reading the spec with {cfg.fast_model}")
        spec, spec_meta = self.read_spec(spec_text, scn)
        self.log(f"      -> {json.dumps({k: v for k, v in spec.to_dict().items() if k != 'source_excerpt'})}")
        if spec_meta["problems"]:
            self.log(f"      spec problems: {spec_meta['problems']}")

        self.log("[2/4] Computing baselines (no model involved)")
        base = run_baselines(scn, spec, quick=cfg.quick_baselines)
        gs_best = base["grid_search"]["best"]
        self.log(f"      fixed floor: {base['fixed_floor']['floor_frac']} | grid-search best: "
                 f"{gs_best['report']['cost']['total_usd_per_yr'] if gs_best else 'none passed'}")

        self.log(f"[3/4] Designing controllers with {cfg.designer_model}")
        messages = [{"role": "system", "content": designer_system_prompt(scn, spec, base)},
                    {"role": "user", "content": "Design the first controller."}]
        iters, best = [], None
        no_gain = 0
        stop_reason = "max_iters"
        for k in range(1, cfg.max_iters + 1):
            try:
                msg, args = self._call_for_tool(model=cfg.designer_model, messages=messages, tool=PROPOSE_TOOL,
                                                max_tokens=24000, effort=cfg.reasoning_effort, tag=f"design{k}")
            except Exception as exc:  # budget, API, no tool call, etc.
                stop_reason = f"designer call failed: {type(exc).__name__}: {exc}"
                self.log("      " + stop_reason)
                break
            code, why = args.get("code", ""), args.get("rationale", "")
            rep = run_controller(code, cfg.scenario, spec.to_dict())
            if rep.get("_arrays") is not None and "grid_w" in rep["_arrays"]:
                _g = np.asarray(rep["_arrays"]["grid_w"], dtype=float)
                _k = max(1, int(round(scn.fs / 5.0)))
                _n = len(_g) // _k * _k
                if _n:
                    np.save(out / f"iter{k:02d}_grid.npy",
                            _g[:_n].reshape(-1, _k).mean(axis=1).astype(np.float32))
            diag = diagnostics(scn, rep)
            critique = ""
            if cfg.use_critic and rep.get("metrics") and "_arrays" in rep:
                png = critic_png(scn, spec, rep["_arrays"]["grid_w"], rep, title=f"Iteration {k}")
                (out / f"iter{k:02d}.png").write_bytes(png)
                try:
                    critique = self.critique(scn, spec, rep, png)
                except Exception as exc:
                    critique = f"(critic unavailable: {exc})"
            s = score(rep)
            rec = {"iter": k, "rationale": why, "code": code, "report": _public_report(rep),
                   "diagnostics": diag, "critique": critique, "score": None if s == float("inf") else s}
            iters.append(rec)
            (out / f"iter{k:02d}_controller.py").write_text(code)
            status = "PASS" if rep.get("passed") else "fail"
            self.log(f"      iter {k}: {status}  cost/yr={rep.get('cost', {}).get('total_usd_per_yr')}  "
                     f"{rep.get('problems') or ''}")
            if rep.get("passed"):
                if best is None or s < best["score"] * 0.98:
                    no_gain = 0
                else:
                    no_gain += 1
                if best is None or s < best["score"]:
                    best = {"iter": k, "score": s, "code": code, "report": rep}
            # feed back
            calls = getattr(msg, "tool_calls", None) or []
            fb = {"verifier": _public_report(rep), "diagnostics": diag, "critic": critique,
                  "best_so_far": None if not best else {"iter": best["iter"], "total_usd_per_yr": best["score"]}}
            fb_text = json.dumps(fb, default=float)
            if calls:
                messages.append({"role": "assistant", "content": getattr(msg, "content", None) or "",
                                 "tool_calls": [{"id": c.id, "type": "function",
                                                 "function": {"name": c.function.name, "arguments": c.function.arguments}}
                                                for c in calls[:1]]})
                messages.append({"role": "tool", "tool_call_id": calls[0].id, "content": fb_text})
            else:
                messages.append({"role": "assistant", "content": json.dumps(args)})
                messages.append({"role": "user", "content": fb_text})
            if best and no_gain >= cfg.patience:
                stop_reason = "converged"
                break
            messages.append({"role": "user", "content": "Improve it." if rep.get("passed") else "Fix the failures."})

        self.log("[4/4] Writing report")
        run = {
            "live": bool(getattr(self.llm, "live", False)),
            "created": stamp,
            "config": cfg.__dict__,
            "scenario": scn.summary(),
            "spec": spec.to_dict(),
            "spec_meta": spec_meta,
            "spec_text": spec_text,
            "baselines": {
                "no_control": _public_report(base["no_control"]),
                "fixed_floor": {"floor_frac": base["fixed_floor"]["floor_frac"],
                                "report": _public_report(base["fixed_floor"]["report"])},
                "grid_search": {"n_evaluated": base["grid_search"]["n_evaluated"],
                                "best": base["grid_search"]["best"] and {
                                    "params": base["grid_search"]["best"]["params"],
                                    "report": _public_report(base["grid_search"]["best"]["report"])},
                                "points": base["grid_search"]["points"]},
            },
            "iterations": iters,
            "best_iter": best["iter"] if best else None,
            "stop_reason": stop_reason,
            "usage": self.llm.usage.to_dict(),
            "usage_by_model": {k: v.to_dict() for k, v in self.llm.by_model.items()},
            "wall_s": round(time.time() - t0, 1),
        }
        (out / "run.json").write_text(json.dumps(run, indent=1, default=float))
        if best:
            (out / "best_controller.py").write_text(best["code"])
            np.savez_compressed(out / "best_arrays.npz", **best["report"]["_arrays"])
        from .report import write_report
        write_report(out)
        from .replay import write_replay
        write_replay(out)
        from .memo import write_memo
        write_memo(out)
        self.log(f"      {out}/report.html  (spend ${self.llm.usage.usd:.3f})")
        return {"out": str(out), **{k: run[k] for k in ("best_iter", "stop_reason", "usage")}}
