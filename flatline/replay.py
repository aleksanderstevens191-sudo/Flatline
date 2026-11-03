"""Animated replay of one agent run: the grid trace, iteration by iteration.

Reads ``run.json`` plus the per-iteration ``iterNN_grid.npy`` traces saved by
``Agent.run`` (grid power in watts, downsampled to 5 Hz) and writes a single
self-contained ``replay.html`` next to them. Plotly comes from the same CDN
as the report; everything else is inline.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

import numpy as np

from .report import PLOTLY, _ds
from .traces import load_scenario

CHECKS = (("ramp", "Ramp"), ("band_rms", "Band RMS"), ("overhead", "Overhead"))


def _grid_mw(run_dir: Path, k: int, fs: float, best_iter) -> list | None:
    path = run_dir / f"iter{k:02d}_grid.npy"
    if path.exists():
        return [round(float(v) / 1e6, 4) for v in np.load(path)]
    if k == best_iter and (run_dir / "best_arrays.npz").exists():
        # Runs saved before per-iteration traces existed: replay the best only.
        with np.load(run_dir / "best_arrays.npz") as z:
            return _ds(z["grid_w"].astype(float) / 1e6, fs)
    return None


def write_replay(run_dir: str | Path) -> Path:
    run_dir = Path(run_dir)
    run = json.loads((run_dir / "run.json").read_text())
    scn = load_scenario(run["config"]["scenario"])
    fs = scn.fs
    best_iter = run.get("best_iter")
    frames = []
    for rec in run.get("iterations", []):
        rep = rec.get("report") or {}
        raw_checks = rep.get("checks") or {}
        frames.append({
            "iter": rec["iter"],
            "passed": bool(rep.get("passed")),
            "cost": (rep.get("cost") or {}).get("total_usd_per_yr"),
            "checks": {key: (bool(raw_checks[key]) if key in raw_checks else None)
                       for key, _ in CHECKS},
            "rationale": rec.get("rationale") or "",
            "critique": rec.get("critique") or "",
            "grid": _grid_mw(run_dir, rec["iter"], fs, best_iter),
        })
    best = next((f for f in frames if f["iter"] == best_iter), None)
    data = {"t": _ds(scn.t, fs), "demand": _ds(scn.facility_w / 1e6, fs),
            "events": scn.events, "frames": frames, "best_iter": best_iter,
            "best_cost": best["cost"] if best else None}
    data_json = json.dumps(data).replace("</", "<\\/")
    banner = "" if run.get("live") else (
        '<div class="banner">Offline test run: model replies were scripted, not generated. '
        'Run <code>flatline run</code> with MODEL_API_KEY for a live run.</div>')
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Flatline Replay</title>
<script src="{PLOTLY}"></script>
<style>
:root{{--bg:#fbfaf7;--fg:#1d1b16;--mut:#6b665c;--line:#e4e0d6;--card:#fff;--acc:#d9480f;--ok:#2b8a3e;--bad:#c92a2a;--code:#f3f1ea}}
@media (prefers-color-scheme:dark){{:root{{--bg:#14130f;--fg:#ece8df;--mut:#a39e92;--line:#2e2b24;--card:#1c1a15;--acc:#ff8a4c;--ok:#69db7c;--bad:#ff8787;--code:#211f19}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 ui-sans-serif,system-ui,-apple-system,Segoe UI,sans-serif}}
main{{max-width:1100px;margin:0 auto;padding:28px 16px 80px}}h1{{font-size:30px;margin:0 0 4px;letter-spacing:-.02em}}
h2{{font-size:18px;margin:24px 0 10px}}.s{{color:var(--mut);font-size:13px}}
.layout{{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:12px;margin-top:18px;align-items:start}}
.layout>*{{min-width:0}}
@media(max-width:760px){{.layout{{grid-template-columns:1fr}}main{{padding:20px 12px 60px}}h1{{font-size:26px}}}}
.plot{{background:var(--card);border:1px solid var(--line);border-radius:10px;height:380px;overflow:hidden}}
@media(max-width:760px){{.plot{{height:320px}}}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}}
.k{{font-size:13px;color:var(--mut)}}.v{{font-size:24px;font-weight:650;margin:4px 0;font-variant-numeric:tabular-nums}}
.controls{{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:12px}}
button{{background:var(--acc);color:#fff;border:0;border-radius:8px;padding:8px 16px;font:inherit;font-weight:600;cursor:pointer;min-width:96px}}
input[type=range]{{flex:1;min-width:120px;accent-color:var(--acc)}}
.pills{{display:flex;gap:6px;flex-wrap:wrap;margin:8px 0}}
.pill{{font-size:12px;font-weight:700;border-radius:999px;padding:3px 10px;border:1px solid var(--line);color:var(--mut)}}
.pill.pass{{color:var(--ok);border-color:var(--ok)}}.pill.fail{{color:var(--bad);border-color:var(--bad)}}
.final{{display:none;margin-top:12px;background:var(--card);border:2px solid var(--ok);color:var(--ok);
border-radius:10px;padding:14px;text-align:center;font-size:28px;font-weight:750;letter-spacing:-.01em}}
.final.show{{display:block}}
.banner{{background:#fff3bf;color:#5c3c00;padding:10px 14px;border-radius:8px;margin:12px 0}}
@media (prefers-color-scheme:dark){{.banner{{background:#3d2e00;color:#ffe8a3}}}}
</style></head><body><main>
<h1>Flatline replay</h1>
<div class="s">The agent's grid draw, iteration by iteration. Scenario: {html.escape(str(run['scenario'].get('source', '')))}, scaled to {run['scenario'].get('n_gpus', 0):,} GPUs ({run['scenario'].get('nameplate_mw', '')} MW nameplate).</div>
{banner}
<div class="layout"><section>
<div id="chart" class="plot"></div>
<div class="controls"><button id="play" type="button">Play</button>
<input id="slider" type="range" min="0" max="0" step="1" value="0" aria-label="Iteration">
<span id="iterLabel" class="s"></span></div>
<div id="final" class="final" role="status"></div>
</section>
<aside class="card"><div class="k" id="sideK">Iteration</div><div class="v" id="cost">—</div>
<div class="pills" id="pills"></div>
<h2>Designer</h2><p id="rationale">—</p>
<h2>Critic</h2><p id="critique">—</p>
<p class="s" id="note"></p></aside></div>
</main>
<script>
const D={data_json};
"""
    page += r"""
const css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const CHECKS=[['ramp','Ramp'],['band_rms','Band RMS'],['overhead','Overhead']];
const frames=D.frames||[];
const display=frames.slice();
const bestIdx=frames.findIndex(f=>f.iter===D.best_iter);
if(bestIdx>=0){
  if(bestIdx===frames.length-1) display[display.length-1]=Object.assign({},display[display.length-1],{finalBest:true});
  else display.push(Object.assign({},frames[bestIdx],{finalBest:true}));
}
let idx=0, timer=null;
const $=id=>document.getElementById(id);
const slider=$('slider'), playBtn=$('play');
slider.max=Math.max(0,display.length-1);
function layout(){
  return {paper_bgcolor:'rgba(0,0,0,0)',plot_bgcolor:'rgba(0,0,0,0)',
    font:{color:css('--fg'),size:12},margin:{l:56,r:16,t:16,b:44},
    legend:{orientation:'h',y:1.12},xaxis:{title:'seconds',gridcolor:css('--line')},
    yaxis:{title:'MW',gridcolor:css('--line')},
    shapes:(D.events||[]).map(e=>({type:'line',x0:e.t,x1:e.t,yref:'paper',y0:0,y1:1,
      line:{dash:'dot',width:1,color:css('--mut')}}))};
}
function fmtCost(c){return c==null?'—':'$'+Math.round(c).toLocaleString('en-US')+'/yr';}
function render(i){
  if(!display.length){$('iterLabel').textContent='No iterations';return;}
  idx=Math.max(0,Math.min(i,display.length-1));
  const f=display[idx];
  slider.value=idx;
  $('iterLabel').textContent='Iteration '+f.iter+(f.finalBest?' · best':'');
  $('sideK').textContent='Iteration '+f.iter+' · '+(f.passed?'PASS':'FAIL');
  $('cost').textContent=fmtCost(f.cost);
  const pills=$('pills'); pills.textContent='';
  CHECKS.forEach(([key,lab])=>{
    const s=document.createElement('span');
    const v=f.checks?f.checks[key]:null;
    s.className='pill '+(v===true?'pass':v===false?'fail':'');
    s.textContent=lab+' '+(v===true?'PASS':v===false?'FAIL':'—');
    pills.appendChild(s);
  });
  $('rationale').textContent=f.rationale||'—';
  $('critique').textContent=f.critique||'—';
  $('note').textContent=f.grid?'':'No grid trace saved for this iteration.';
  const fin=$('final');
  if(f.finalBest && f.passed){fin.textContent='PASS · '+fmtCost(f.cost);fin.classList.add('show');}
  else{fin.textContent='';fin.classList.remove('show');}
  if(window.Plotly){
    const traces=[{x:D.t,y:D.demand,name:'Uncontrolled',line:{color:css('--mut'),width:1}}];
    if(f.grid) traces.push({x:D.t,y:f.grid,name:'Grid draw · iteration '+f.iter,
      line:{color:css('--acc'),width:1.6}});
    Plotly.react('chart',traces,layout(),{displayModeBar:false,responsive:true});
  }
}
function pause(){if(timer){clearInterval(timer);timer=null;}playBtn.textContent='Play';}
function play(){
  if(!display.length) return;
  if(idx>=display.length-1) render(0);
  playBtn.textContent='Pause';
  timer=setInterval(()=>{
    if(idx>=display.length-1){pause();return;}
    render(idx+1);
    if(idx>=display.length-1) pause();
  },1500);
}
playBtn.addEventListener('click',()=>{timer?pause():play();});
slider.addEventListener('input',e=>{pause();render(+e.target.value);});
render(0);
</script></body></html>"""
    path = run_dir / "replay.html"
    path.write_text(page)
    return path
