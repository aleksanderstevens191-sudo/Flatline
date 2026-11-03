"""Self-contained HTML report for a run (also the demo screen)."""

from __future__ import annotations

import html
import json
from pathlib import Path

import numpy as np

from .traces import load_scenario
from .verifier import Spec, psd

PLOTLY = "https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.2/plotly.min.js"


def _ds(x: np.ndarray, fs: float, target_hz: float = 5.0) -> list:
    k = max(1, int(round(fs / target_hz)))
    n = len(x) // k * k
    return [round(float(v), 4) for v in x[:n].reshape(-1, k).mean(axis=1)]


def _psd_series(x: np.ndarray, fs: float) -> dict:
    f, p = psd(x, fs)
    keep = f > 0
    f, p = f[keep], np.maximum(p[keep], 1e-3)
    idx = np.unique(np.geomspace(1, len(f) - 1, 400).astype(int))
    return {"f": [round(float(v), 5) for v in f[idx]], "p": [float(f"{v:.4g}") for v in p[idx]]}


def _card(title: str, rep: dict | None, note: str = "", show_cost: bool = True) -> str:
    if not rep:
        return f'<div class="card"><div class="k">{title}</div><div class="v">—</div><div class="s">{note}</div></div>'
    ok = rep.get("passed")
    cost = rep.get("cost", {}).get("total_usd_per_yr")
    ov = rep.get("metrics", {}).get("overhead_frac")
    badge = '<span class="pass">PASS</span>' if ok else '<span class="fail">FAIL</span>'
    cost_s = (f"${cost:,.0f}/yr" if cost is not None else "—") if show_cost else "no mitigation"
    ov_s = f"{ov * 100:.1f}% wasted energy" if (ov is not None and show_cost) else ""
    return (f'<div class="card"><div class="k">{title} {badge}</div><div class="v">{cost_s}</div>'
            f'<div class="s">{" · ".join(x for x in (ov_s, note) if x)}</div></div>')


def write_report(run_dir: str | Path) -> Path:
    run_dir = Path(run_dir)
    run = json.loads((run_dir / "run.json").read_text())
    scn = load_scenario(run["config"]["scenario"])
    spec = Spec.from_dict(run["spec"])
    fs = scn.fs
    data: dict = {"t": _ds(scn.t, fs), "demand": _ds(scn.facility_w / 1e6, fs),
                  "psd_raw": _psd_series(scn.facility_w, fs), "band": [spec.band_lo_hz, spec.band_hi_hz],
                  "events": scn.events}
    best_rep = None
    if (run_dir / "best_arrays.npz").exists():
        with np.load(run_dir / "best_arrays.npz") as z:
            g = z["grid_w"].astype(float)
            data["grid"] = _ds(g / 1e6, fs)
            data["psd_best"] = _psd_series(g, fs)
            data["burner"] = _ds(z["burner_w"].astype(float) / 1e6, fs)
            data["storage"] = _ds((z["cap_w"].astype(float) + z["battery_w"].astype(float)) / 1e6, fs)
        best_rep = next(i["report"] for i in run["iterations"] if i["iter"] == run["best_iter"])
    b = run["baselines"]
    data["iters"] = [{"k": i["iter"], "passed": bool(i["report"].get("passed")),
                      "cost": i["report"].get("cost", {}).get("total_usd_per_yr"),
                      "overhead": i["report"].get("metrics", {}).get("overhead_frac"),
                      "capex_yr": i["report"].get("cost", {}).get("capex_usd_per_yr")} for i in run["iterations"]]
    data["grid_points"] = [{"passed": p["passed"], "overhead": p["metrics"].get("overhead_frac"),
                            "capex_yr": p["cost"].get("capex_usd_per_yr")} for p in b["grid_search"]["points"] if p["metrics"]]
    ff = b["fixed_floor"]["report"]
    data["floor_point"] = {"overhead": ff.get("metrics", {}).get("overhead_frac"), "capex_yr": 0}
    gsb = b["grid_search"]["best"]["report"] if b["grid_search"]["best"] else None

    floor_note = f"floor {b['fixed_floor']['floor_frac']:.2f}×TDP" if b["fixed_floor"]["floor_frac"] else ""
    cards = "".join([
        _card("Uncontrolled", b["no_control"], "fails every grid check", show_cost=False),
        _card("Fixed GPU power floor", ff, floor_note),
        _card("Tuned classical (grid search)", gsb, f"{b['grid_search']['n_evaluated']} designs tried"),
        _card("Flatline agent", best_rep, f"iteration {run['best_iter']}" if run["best_iter"] else "no passing design"),
    ])
    nc = b["no_control"]["metrics"]
    bm = (best_rep or {}).get("metrics", {})

    def pct(v):
        return f"{v * 100:.2f}%" if isinstance(v, (int, float)) else "—"

    rows = "".join(
        f"<tr><td>{lab}</td><td>{pct(nc.get(key))}</td><td>{pct(bm.get(key))}</td><td>{pct(lim)}</td></tr>"
        for lab, key, lim in [("Max ramp (per s)", "ramp_max_frac_per_s", spec.ramp_max_frac_per_s),
                              (f"Band RMS {spec.band_lo_hz:g}–{spec.band_hi_hz:g} Hz", "band_rms_max_frac", spec.band_rms_max_frac),
                              ("Wasted energy", "overhead_frac", spec.overhead_max_frac)])
    iter_html = "".join(
        f"""<details{' open' if i['iter'] == run['best_iter'] else ''}><summary>Iteration {i['iter']} —
        {'<span class="pass">PASS</span>' if i['report'].get('passed') else '<span class="fail">FAIL</span>'}
        {('$' + format(i['report']['cost']['total_usd_per_yr'], ',') + '/yr') if i['report'].get('cost') else ''}</summary>
        <p><b>Designer ({html.escape(run['config']['designer_model'])}):</b> {html.escape(i['rationale'])}</p>
        <p><b>Critic ({html.escape(run['config']['fast_model'])}, reading the plots):</b> {html.escape(i['critique'] or '—')}</p>
        <p class="s">{html.escape('; '.join(i['report'].get('problems') or []))}</p>
        <pre><code>{html.escape(i['code'])}</code></pre></details>"""
        for i in run["iterations"])
    banner = "" if run["live"] else ('<div class="banner">Offline test run: model replies were scripted, not generated. '
                                     'Run <code>flatline run</code> with MODEL_API_KEY for a live run.</div>')
    u = run["usage"]
    usage_s = (f"{u['calls']} model calls · {u['prompt_tokens']:,} in / {u['completion_tokens']:,} out tokens · "
               f"${u['usd']:.3f} · {run['wall_s']:.0f} s wall")
    spec_json = html.escape(json.dumps({k: v for k, v in run["spec"].items() if k != "source_excerpt"}, indent=1))
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Flatline Run</title>
<script src="{PLOTLY}"></script>
<style>
:root{{--bg:#fbfaf7;--fg:#1d1b16;--mut:#6b665c;--line:#e4e0d6;--card:#fff;--acc:#d9480f;--ok:#2b8a3e;--bad:#c92a2a;--code:#f3f1ea}}
@media (prefers-color-scheme:dark){{:root:not([data-theme="light"]){{--bg:#14130f;--fg:#ece8df;--mut:#a39e92;--line:#2e2b24;--card:#1c1a15;--acc:#ff8a4c;--ok:#69db7c;--bad:#ff8787;--code:#211f19}}}}
:root[data-theme="dark"]{{--bg:#14130f;--fg:#ece8df;--mut:#a39e92;--line:#2e2b24;--card:#1c1a15;--acc:#ff8a4c;--ok:#69db7c;--bad:#ff8787;--code:#211f19}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 ui-sans-serif,system-ui,-apple-system,Segoe UI,sans-serif}}
main{{max-width:1100px;margin:0 auto;padding:28px 16px 80px}}h1{{font-size:30px;margin:0 0 4px;letter-spacing:-.02em}}
h2{{font-size:18px;margin:36px 0 10px}}.s{{color:var(--mut);font-size:13px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-top:18px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}}.k{{font-size:13px;color:var(--mut)}}
.v{{font-size:24px;font-weight:650;margin:4px 0;font-variant-numeric:tabular-nums}}
.pass{{color:var(--ok);font-weight:700;font-size:12px}}.fail{{color:var(--bad);font-weight:700;font-size:12px}}
.plot{{background:var(--card);border:1px solid var(--line);border-radius:10px;height:380px}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}td,th{{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left}}
pre{{background:var(--code);padding:12px;border-radius:8px;overflow:auto;font-size:12px;max-height:480px}}
details{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;margin:8px 0}}summary{{cursor:pointer;font-weight:600}}
.banner{{background:#fff3bf;color:#5c3c00;padding:10px 14px;border-radius:8px;margin:12px 0}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:12px}}@media(max-width:760px){{.two{{grid-template-columns:1fr}}}}
</style></head><body><main>
<h1>Flatline</h1>
<div class="s">An agent that writes the controller keeping an AI training cluster's grid draw inside utility limits.
Scenario: {html.escape(run['scenario']['source'])}, scaled to {run['scenario']['n_gpus']:,} GPUs ({run['scenario']['nameplate_mw']} MW nameplate).</div>
{banner}
<div class="cards">{cards}</div>
<h2>Grid draw: before and after</h2><div id="wave" class="plot"></div>
<div class="two"><div><h2>Spectrum vs. regulated band</h2><div id="psd" class="plot"></div></div>
<div><h2>Cost per design</h2><div id="iters" class="plot"></div></div></div>
<h2>Every design tried: wasted energy vs. storage cost</h2><div id="pareto" class="plot"></div>
<h2>Limits</h2><table><tr><th>Check</th><th>Uncontrolled</th><th>Flatline</th><th>Limit</th></tr>{rows}</table>
<h2>Spec, as read by {html.escape(run['config']['fast_model'])}</h2>
<div class="two"><pre>{html.escape(run['spec_text'])}</pre><pre>{spec_json}</pre></div>
<h2>Design iterations</h2>{iter_html}
<p class="s">{usage_s} · stop: {html.escape(run['stop_reason'])}. Assumptions and model notes: {html.escape(' '.join(run['scenario']['notes']))}</p>
</main>
<script>
const D={json.dumps(data)};
const css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const L=(o)=>Object.assign({{paper_bgcolor:'rgba(0,0,0,0)',plot_bgcolor:'rgba(0,0,0,0)',font:{{color:css('--fg'),size:12}},
 margin:{{l:56,r:16,t:16,b:44}},legend:{{orientation:'h',y:1.12}},xaxis:{{gridcolor:css('--line')}},yaxis:{{gridcolor:css('--line')}}}},o);
const cfg={{displayModeBar:false,responsive:true}};
const wave=[{{x:D.t,y:D.demand,name:'Uncontrolled',line:{{color:css('--mut'),width:1}}}}];
if(D.grid) wave.push({{x:D.t,y:D.grid,name:'With Flatline controller',line:{{color:css('--acc'),width:1.6}}}});
Plotly.newPlot('wave',wave,L({{xaxis:{{title:'seconds',rangeslider:{{visible:true}},gridcolor:css('--line')}},yaxis:{{title:'MW',gridcolor:css('--line')}},
 shapes:D.events.map(e=>({{type:'line',x0:e.t,x1:e.t,yref:'paper',y0:0,y1:1,line:{{dash:'dot',width:1,color:css('--mut')}}}}))}}),cfg);
const ps=[{{x:D.psd_raw.f,y:D.psd_raw.p,name:'Uncontrolled',line:{{color:css('--mut')}}}}];
if(D.psd_best) ps.push({{x:D.psd_best.f,y:D.psd_best.p,name:'Flatline',line:{{color:css('--acc')}}}});
Plotly.newPlot('psd',ps,L({{xaxis:{{type:'log',title:'Hz',gridcolor:css('--line')}},yaxis:{{type:'log',title:'W²/Hz',gridcolor:css('--line')}},
 shapes:[{{type:'rect',x0:D.band[0],x1:D.band[1],yref:'paper',y0:0,y1:1,fillcolor:'rgba(255,200,0,.15)',line:{{width:0}}}}]}}),cfg);
const it=D.iters;
Plotly.newPlot('iters',[{{x:it.map(i=>i.k),y:it.map(i=>i.cost),mode:'lines+markers',name:'agent design',
 marker:{{size:11,color:it.map(i=>i.passed?css('--ok'):css('--bad'))}},line:{{color:css('--acc')}}}}],
 L({{xaxis:{{title:'iteration',dtick:1,gridcolor:css('--line')}},yaxis:{{title:'$/yr (green = passes)',gridcolor:css('--line')}}}}),cfg);
const gp=D.grid_points;
Plotly.newPlot('pareto',[
 {{x:gp.map(p=>p.overhead*100),y:gp.map(p=>p.capex_yr),mode:'markers',name:'grid search',marker:{{color:gp.map(p=>p.passed?css('--ok'):css('--mut')),size:7,opacity:.6}}}},
 {{x:[D.floor_point.overhead*100],y:[0],mode:'markers',name:'fixed floor',marker:{{symbol:'square',size:11,color:css('--fg')}}}},
 {{x:it.map(i=>(i.overhead||0)*100),y:it.map(i=>i.capex_yr),mode:'markers+text',text:it.map(i=>i.k),textposition:'top center',name:'agent',
   marker:{{size:12,color:it.map(i=>i.passed?css('--acc'):css('--bad')),symbol:'diamond'}}}}],
 L({{xaxis:{{title:'wasted energy, %',gridcolor:css('--line')}},yaxis:{{title:'storage capex, $/yr',gridcolor:css('--line')}}}}),cfg);
</script></body></html>"""
    path = run_dir / "report.html"
    path.write_text(page)
    return path
