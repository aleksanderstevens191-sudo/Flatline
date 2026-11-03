"""Copy run reports into docs/ and write an index for GitHub Pages."""

import html
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
runs = sorted((ROOT / "runs").glob("*/run.json"), reverse=True)
docs = ROOT / "docs" / "runs"
docs.mkdir(parents=True, exist_ok=True)
rows = []
for rj in runs:
    run = json.loads(rj.read_text())
    if not run.get("live"):
        continue
    name = rj.parent.name
    if (rj.parent / "report.html").exists():
        shutil.copy(rj.parent / "report.html", docs / f"{name}.html")
    replay_link = ""
    if (rj.parent / "replay.html").exists():
        shutil.copy(rj.parent / "replay.html", docs / f"{name}-replay.html")
        replay_link = f"<a href='runs/{name}-replay.html'>Replay</a>"
    best = next((i for i in run["iterations"] if i["iter"] == run["best_iter"]), None)
    gsb = run["baselines"]["grid_search"]["best"]
    rows.append(
        f"<tr><td><a href='runs/{name}.html'>{html.escape(name)}</a></td>"
        f"<td>{html.escape(run['spec'].get('name', ''))}</td><td>{run['config']['scenario']}</td>"
        f"<td>{'$' + format(best['report']['cost']['total_usd_per_yr'], ',') if best else 'no pass'}</td>"
        f"<td>{'$' + format(gsb['report']['cost']['total_usd_per_yr'], ',') if gsb else 'no pass'}</td>"
        f"<td>${run['usage']['usd']:.2f}</td><td>{replay_link or '—'}</td></tr>")
latest = f"runs/{runs[0].parent.name}.html" if runs and rows else ""
(ROOT / "docs" / "index.html").write_text(f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Flatline Runs</title>
{'<meta http-equiv="refresh" content="0; url=' + latest + '">' if latest and len(rows) == 1 else ''}
<style>body{{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:40px auto;padding:0 16px}}
td,th{{padding:6px 10px;border-bottom:1px solid #ddd;text-align:left}}</style></head><body>
<h1>Flatline: live agent runs</h1><p>Every run below was produced by Meta's Muse models through the Meta Model API.</p>
<table><tr><th>Run</th><th>Spec</th><th>Scenario</th><th>Agent $/yr</th><th>Best classical $/yr</th><th>API spend</th><th>Replay</th></tr>
{''.join(rows) or '<tr><td colspan=7>No live runs yet.</td></tr>'}</table></body></html>""")
print(f"{len(rows)} live runs indexed")
