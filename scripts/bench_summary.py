"""Summarise the live benchmark in runs/bench/ into runs/bench/summary.json.

A run "wins" when the agent's best design passes every check and costs less per year than the
best of the 500 tuned classical designs (or when no classical design passes at all).
"""

import json
import statistics
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "runs" / "bench"


def arm_of(run):
    c = run["config"]
    designer = "Muse Wonder" if "wonder" in c["designer_model"] else "Muse Spark"
    critic = "with vision critic" if c["use_critic"] else "no critic"
    return f"{designer}, {critic}"


def row(job_id, d, run):
    best = next((i for i in run["iterations"] if i["iter"] == run["best_iter"]), None)
    gs = run["baselines"]["grid_search"]["best"]
    ff = run["baselines"]["fixed_floor"]["report"]
    agent = best["report"]["cost"]["total_usd_per_yr"] if best else None
    classical = gs["report"]["cost"]["total_usd_per_yr"] if gs else None
    first_pass = next((i["iter"] for i in run["iterations"] if i["report"].get("passed")), None)
    return {
        "id": job_id, "dir": str(d.relative_to(ROOT)), "arm": arm_of(run),
        "scenario": run["config"]["scenario"], "spec": Path(run["config"]["spec_path"]).stem,
        "passed": best is not None, "agent_usd_yr": agent, "classical_usd_yr": classical,
        "floor_passed": bool(ff.get("passed")), "floor_usd_yr": ff.get("cost", {}).get("total_usd_per_yr"),
        "classical_passing": sum(p["passed"] for p in run["baselines"]["grid_search"]["points"]),
        "first_pass_iter": first_pass, "iterations": len(run["iterations"]),
        "api_usd": run["usage"]["usd"], "stop": run["stop_reason"],
        "win": best is not None and (classical is None or agent < classical),
        "ratio": (agent / classical) if (agent and classical) else None,
    }


def main():
    rows = []
    for job in sorted(p for p in BENCH.iterdir() if p.is_dir()) if BENCH.exists() else []:
        for rj in job.glob("*/run.json"):
            run = json.loads(rj.read_text())
            if run.get("live"):
                rows.append(row(job.name, rj.parent, run))
    arms = defaultdict(list)
    for r in rows:
        arms[r["arm"]].append(r)
    summary = []
    for arm, rs in sorted(arms.items()):
        ratios = [r["ratio"] for r in rs if r["ratio"]]
        fp = [r["first_pass_iter"] for r in rs if r["first_pass_iter"]]
        summary.append({
            "arm": arm, "runs": len(rs), "passed": sum(r["passed"] for r in rs),
            "wins": sum(r["win"] for r in rs),
            "median_cost_vs_classical": round(statistics.median(ratios), 3) if ratios else None,
            "median_first_pass_iter": statistics.median(fp) if fp else None,
            "api_usd": round(sum(r["api_usd"] for r in rs), 2),
        })
    out = {"runs": rows, "arms": summary, "total_api_usd": round(sum(r["api_usd"] for r in rows), 2)}
    (BENCH).mkdir(parents=True, exist_ok=True)
    (BENCH / "summary.json").write_text(json.dumps(out, indent=1))
    for a in summary:
        print(a)
    print("total API spend", out["total_api_usd"], "over", len(rows), "runs")


if __name__ == "__main__":
    main()
