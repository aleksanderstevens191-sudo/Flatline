"""Build the GitHub Pages site in docs/.

* Copies each live run's report.html and replay.html into docs/runs/.
* Writes docs/assets/flatline.json: the featured run's measured demand and the agent's grid
  draw, downsampled, for the 3D hero scene.
* Fills scripts/site/index.html with the comparison table and the list of live runs.
"""

import html
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from flatline.traces import load_scenario  # noqa: E402

DOCS = ROOT / "docs"
(DOCS / "runs").mkdir(parents=True, exist_ok=True)
(DOCS / "assets").mkdir(parents=True, exist_ok=True)

SCENARIO_LABEL = {"nlr": "Measured trace", "nlr+fast": "Measured trace plus synthetic sub-second swings"}
SPEC_LABEL = {"illustrative_large_load.md": "Standard large-load spec", "illustrative_strict.md": "Strict weak-grid spec"}


def money(v):
    return "—" if v is None else f"${v / 1000:,.0f}k"


def load_runs():
    out = []
    for rj in sorted((ROOT / "runs").glob("*/run.json"), reverse=True):
        run = json.loads(rj.read_text())
        if run.get("live"):
            out.append((rj.parent, run))
    return out


def best_of(run):
    return next((i for i in run["iterations"] if i["iter"] == run["best_iter"]), None)


def ds(x, fs, target):
    k = max(1, int(round(fs / target)))
    n = len(x) // k * k
    return x[:n].reshape(-1, k).mean(axis=1)


def featured(runs):
    for d, r in runs:   # newest default-spec run on the measured trace that passed
        if r["config"]["scenario"] == "nlr" and r["config"]["spec_path"].endswith("illustrative_large_load.md") \
                and r["best_iter"] and (d / "best_arrays.npz").exists():
            return d, r
    return None, None


def scene_data(d, run):
    scn = load_scenario(run["config"]["scenario"])
    fs_out = 4.0
    with np.load(d / "best_arrays.npz") as z:
        grid = z["grid_w"].astype(float)
        storage = z["battery_w"].astype(float) + z["cap_w"].astype(float)
        burner = z["burner_w"].astype(float)
    r1 = lambda a: [round(float(v), 3) for v in ds(a / 1e6, scn.fs, fs_out)]
    fac = scn.facility_w
    ev = {e["kind"]: e["t"] for e in scn.events}
    t = scn.t
    m = (t > ev.get("job_start", 0) + 60) & (t < ev.get("job_end", t[-1]) - 10)
    spec = run["spec"]
    nc = run["baselines"]["no_control"]["metrics"]
    bm = best_of(run)["report"]["metrics"]
    lim = spec["ramp_max_frac_per_s"] * 100
    return {
        "fs": fs_out,
        "nameplate_mw": round(scn.nameplate_w / 1e6, 3),
        "gpu_max_mw": round(scn.gpu_max_w / 1e6, 3),
        "training_mean_mw": round(float(fac[m].mean()) / 1e6, 3),
        "storage_max_mw": round(max(1e-3, float(np.abs(storage).max()) / 1e6), 3),
        "ramp_limit_pct": lim,
        "start_s": ev.get("job_start", 0) + 110,
        "demand": r1(fac), "gpu": r1(scn.gpu_w), "grid": r1(grid), "storage": r1(storage), "burner": r1(burner),
        "verdict": {
            "raw": {"text": "Fails the utility's limits", "limit": f"{lim:g}% / s",
                    "worst": f"Worst ramp {nc['ramp_max_frac_per_s'] * 100:.0f}% per second, "
                             f"oscillation {nc['band_rms_max_frac'] * 100:.1f}% against {spec['band_rms_max_frac'] * 100:g}%"},
            "flat": {"text": "Passes every limit", "limit": f"{lim:g}% / s",
                     "worst": f"Worst ramp {bm['ramp_max_frac_per_s'] * 100:.1f}% per second, "
                              f"oscillation {bm['band_rms_max_frac'] * 100:.2f}%, {bm['overhead_frac'] * 100:.1f}% extra energy"},
        },
    }


def storage_text(design):
    parts = []
    if design.get("battery_kwh"):
        parts.append(f"{design['battery_kwh']:,.0f} kWh battery")
    if design.get("cap_kwh"):
        parts.append(f"{design['cap_kwh']:,.0f} kWh supercap")
    return " + ".join(parts) or "none"


def compare_rows(run):
    b = run["baselines"]
    ff = b["fixed_floor"]
    gs = b["grid_search"]["best"]
    best = best_of(run)
    rows = [
        ("Uncontrolled", b["no_control"], "", False),
        (f"Fixed GPU power floor ({ff['floor_frac'] * 100:.0f}% of peak)", ff["report"], "", False),
        (f"Best of {b['grid_search']['n_evaluated']} tuned classical designs", gs and gs["report"], "", False),
        ("Flatline, designed by Muse Wonder", best and best["report"], "flat", True),
    ]
    costs = [r[1]["cost"]["total_usd_per_yr"] for r in rows if r[1] and r[1].get("cost") and r[0] != "Uncontrolled"]
    top = max(costs) if costs else 1
    out = []
    for name, rep, cls, _ in rows:
        if not rep:
            continue
        ok = bool(rep.get("passed"))
        uncontrolled = name == "Uncontrolled"
        cost = None if uncontrolled else rep.get("cost", {}).get("total_usd_per_yr")
        ov = rep.get("metrics", {}).get("overhead_frac")
        why = ""
        if not ok:
            ch = rep.get("checks", {})
            failing = [k for k in ("ramp", "band_rms", "overhead") if ch.get(k) is False]
            why = {"ramp": "ramp", "band_rms": "oscillation", "overhead": "energy"}
            why = " (" + ", ".join(why[f] for f in failing) + ")" if failing else ""
        width = 0 if cost is None else max(1.0, 100 * cost / top)
        klass = " ".join(x for x in (cls, "" if ok else "fail") if x)
        out.append(
            f"<tr class='{klass}'><td>{html.escape(name)}</td>"
            f"<td class='{'yes' if ok else 'no'}'>{'Yes' if ok else 'No' + why}</td>"
            f"<td class='wide'>{'—' if uncontrolled or ov is None else f'{ov * 100:.1f}%'}</td>"
            f"<td class='wide'>{'—' if uncontrolled else storage_text(rep.get('design', {}))}</td>"
            f"<td class='n'>{'—' if cost is None else money(cost)}</td>"
            f"<td class='wide'>{'' if cost is None else f'<div class=bar style=width:{width:.1f}%></div>'}</td></tr>")
    return "".join(out)


def run_rows(runs):
    out = []
    for d, run in runs:
        name = d.name
        shutil.copy(d / "report.html", DOCS / "runs" / f"{name}.html")
        links = [f"<a href='runs/{name}.html'>Report</a>"]
        if (d / "replay.html").exists():
            shutil.copy(d / "replay.html", DOCS / "runs" / f"{name}-replay.html")
            links.append(f"<a href='runs/{name}-replay.html'>Replay</a>")
        best = best_of(run)
        gsb = run["baselines"]["grid_search"]["best"]
        spec_name = SPEC_LABEL.get(Path(run["config"]["spec_path"]).name, run["spec"].get("name", ""))
        out.append(
            f"<tr><td>{html.escape(spec_name)}<br><span class='note'>{SCENARIO_LABEL.get(run['config']['scenario'], run['config']['scenario'])}</span></td>"
            f"<td class='n {'yes' if best else 'no'}'>{money(best['report']['cost']['total_usd_per_yr']) if best else 'No pass'}</td>"
            f"<td class='n wide'>{money(gsb['report']['cost']['total_usd_per_yr']) if gsb else 'No pass'}</td>"
            f"<td class='wide'>${run['usage']['usd']:.2f}</td><td>{' '.join(links)}</td></tr>")
    return "".join(out)


ARM_ORDER = ["Muse Wonder, with vision critic", "Muse Wonder, no critic", "Muse Spark, with vision critic"]
WORKLOAD_LABEL = {"nlr": "Llama-2-70B", "nlr+fast": "Llama-2-70B + fast swings", "sd": "Stable Diffusion",
                  "sd+fast": "Stable Diffusion + fast swings"}
SPEC_SHORT = {"illustrative_large_load": "standard", "illustrative_strict": "strict"}


def pct(v):
    return '—' if v is None else f'{v * 100:.0f}%'


def bench_section():
    path = ROOT / "runs" / "bench" / "summary.json"
    if not path.exists():
        return ""
    b = json.loads(path.read_text())
    if not b["runs"]:
        return ""
    arms = sorted(b["arms"], key=lambda a: ARM_ORDER.index(a["arm"]) if a["arm"] in ARM_ORDER else 9)
    arm_rows = "".join(
        f"<tr><td>{html.escape(a['arm'])}</td><td class='n'>{a['passed']} / {a['runs']}</td>"
        f"<td class='n'>{a['wins']} / {a['runs']}</td>"
        f"<td class='n wide'>{pct(a['median_cost_vs_classical'])}</td>"
        f"<td class='wide'>${a['api_usd']:.2f}</td></tr>" for a in arms)
    run_rows = []
    for r in sorted(b["runs"], key=lambda r: (ARM_ORDER.index(r["arm"]) if r["arm"] in ARM_ORDER else 9, r["scenario"], r["spec"], r["id"])):
        d = ROOT / r["dir"]
        link = ""
        if (d / "report.html").exists():
            name = f"bench-{r['id']}"
            shutil.copy(d / "report.html", DOCS / "runs" / f"{name}.html")
            link = f"<a href='runs/{name}.html'>Report</a>"
            if (d / "replay.html").exists():
                shutil.copy(d / "replay.html", DOCS / "runs" / f"{name}-replay.html")
                link += f" <a href='runs/{name}-replay.html'>Replay</a>"
        agent = money(r["agent_usd_yr"]) if r["passed"] else "No pass"
        run_rows.append(
            f"<tr><td>{html.escape(WORKLOAD_LABEL.get(r['scenario'], r['scenario']))}<br><span class='note'>{SPEC_SHORT.get(r['spec'], r['spec'])} spec · {html.escape(r['arm'])}</span></td>"
            f"<td class='n {'yes' if r['win'] else ('no' if not r['passed'] else '')}'>{agent}</td>"
            f"<td class='n wide'>{money(r['classical_usd_yr']) if r['classical_usd_yr'] else 'No pass'}</td>"
            f"<td class='wide'>${r['api_usd']:.2f}</td><td>{link}</td></tr>")
    main_arm = next((a for a in arms if a["arm"] == ARM_ORDER[0]), None)
    lede = (f"{len(b['runs'])} independent live runs on GitHub Actions: two measured workloads, each also with synthetic "
            "sub-second swings, two utility specs, and three agent setups. A run wins when its design passes every limit "
            "and costs less per year than the best of 500 tuned classical designs. "
            f"Total API cost: ${b['total_api_usd']:.2f}.")
    hard = [r for r in b["runs"] if r["classical_passing"] == 0]
    hard_pass = sum(r["passed"] for r in hard)
    by_arm = {a["arm"]: a for a in arms}
    w, nc = by_arm.get(ARM_ORDER[0]), by_arm.get(ARM_ORDER[1])
    findings = []
    findings.append(f"The agent produced a passing design in {sum(r['passed'] for r in b['runs'])} of {len(b['runs'])} runs "
                    f"and beat the best classical design in {sum(r['win'] for r in b['runs'])}.")
    if hard:
        findings.append(f"Where none of the 500 classical designs and no fixed power floor could meet the spec "
                        f"(Stable Diffusion under the strict spec, with and without fast swings), it passed in {hard_pass} of {len(hard)} runs.")
    if w and nc:
        findings.append(f"The vision critic did not measurably help in this sample: Muse Wonder alone passed "
                        f"{nc['passed']} of {nc['runs']} with a median cost of {pct(nc['median_cost_vs_classical'])} of classical, "
                        f"against {w['passed']} of {w['runs']} and {pct(w['median_cost_vs_classical'])} with the critic. "
                        "Four runs per arm is too few to call either way.")
    s_arm = by_arm.get(ARM_ORDER[2])
    if s_arm:
        findings.append(f"Muse Spark as the designer passed {s_arm['passed']} of {s_arm['runs']} at about "
                        f"${s_arm['api_usd'] / max(1, s_arm['runs']):.2f} a run, under half Wonder's cost.")
    findings.append("Results vary from run to run. Two identical Muse Wonder runs on the Llama trace and standard spec landed at "
                    "20% and 59% of the classical cost, and both benchmark runs on the Llama trace with synthetic sub-second "
                    "swings failed, though an earlier run on that scenario passed.")
    return f"""<section>
    <h2>{len(b['runs'])} more live runs</h2>
    <p class="lede">{lede}</p>
    <p class="lede">{' '.join(html.escape(x) for x in findings)}</p>
    <table><thead><tr><th>Agent setup</th><th>Passed</th><th>Beat classical</th><th class="wide">Median cost vs classical</th><th class="wide">API cost</th></tr></thead>
    <tbody>{arm_rows}</tbody></table>
    <details class="all"><summary>Every benchmark run</summary>
    <table class="runs"><thead><tr><th>Workload</th><th>Flatline</th><th class="wide">Best classical</th><th class="wide">API cost</th><th>Open</th></tr></thead>
    <tbody>{''.join(run_rows)}</tbody></table></details>
  </section>"""


def main():
    runs = load_runs()
    d, run = featured(runs)
    page = (ROOT / "scripts" / "site" / "index.html").read_text()
    if run:
        (DOCS / "assets" / "flatline.json").write_text(json.dumps(scene_data(d, run), separators=(",", ":")))
        page = (page.replace("{{COMPARE_ROWS}}", compare_rows(run))
                    .replace("{{N_GPUS}}", f"{run['scenario']['n_gpus']:,}")
                    .replace("{{BEST_ITER}}", {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth",
                                               7: "seventh", 8: "eighth"}.get(run["best_iter"], f"#{run['best_iter']}"))
                    .replace("{{NAMEPLATE}}", f"{run['scenario']['nameplate_mw']:.1f}"))
    else:
        page = page.replace("{{COMPARE_ROWS}}", "<tr><td colspan=6>No live run yet. Run the autopilot workflow.</td></tr>")
    page = (page.replace("{{RUN_ROWS}}", run_rows(runs) or "<tr><td colspan=5>No live runs yet.</td></tr>")
                .replace("{{BENCH}}", bench_section())
                .replace("{{UPDATED}}", time.strftime("%B %-d, %Y")))
    (DOCS / "index.html").write_text(page)
    print(f"{len(runs)} live runs indexed; featured: {d.name if d else 'none'}")


if __name__ == "__main__":
    main()
