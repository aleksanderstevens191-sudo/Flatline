"""Command line: `flatline run | baselines | verify | report | memo | budget`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _load_dotenv():
    p = Path(".env")
    if not p.exists():
        return
    import os
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def cmd_run(a):
    from .agent import Agent, AgentConfig
    from .llm import MetaLLM
    cfg = AgentConfig(scenario=a.scenario, spec_path=a.spec, designer_model=a.designer,
                      fast_model=a.fast, max_iters=a.iters, use_critic=not a.no_critic,
                      reasoning_effort=a.effort or None, quick_baselines=a.quick, out_dir=a.out)
    llm = MetaLLM(run_cap_usd=a.run_cap)
    res = Agent(llm, cfg).run()
    print(json.dumps(res, indent=1))
    return 0 if res["best_iter"] else 2


def cmd_baselines(a):
    from .baselines import run_baselines
    from .traces import load_scenario
    from .verifier import Spec
    scn = load_scenario(a.scenario)
    spec = Spec.from_dict(json.loads(Path(a.spec_json).read_text())) if a.spec_json else Spec()

    def prog(i, n):
        if i % 25 == 0 or i == n:
            print(f"  grid search {i}/{n}", file=sys.stderr)

    b = run_baselines(scn, spec, quick=a.quick, progress=prog)
    gs = b["grid_search"]["best"]
    print(json.dumps({
        "no_control": b["no_control"]["metrics"],
        "fixed_floor": {"floor_frac": b["fixed_floor"]["floor_frac"], "passed": b["fixed_floor"]["report"]["passed"],
                        "cost": b["fixed_floor"]["report"]["cost"], "overhead": b["fixed_floor"]["report"]["metrics"]["overhead_frac"]},
        "grid_search_best": gs and {"params": gs["params"], "design": gs["report"]["design"], "cost": gs["report"]["cost"]},
        "grid_search_passing": sum(p["passed"] for p in b["grid_search"]["points"]),
        "grid_search_tried": b["grid_search"]["n_evaluated"],
    }, indent=1, default=float))


def cmd_verify(a):
    from .sandbox import run_controller
    from .verifier import Spec
    spec = Spec.from_dict(json.loads(Path(a.spec_json).read_text())) if a.spec_json else Spec()
    rep = run_controller(Path(a.controller).read_text(), a.scenario, spec.to_dict(), keep_arrays=False)
    print(json.dumps(rep, indent=1, default=float))
    return 0 if rep.get("passed") else 1


def cmd_report(a):
    from .report import write_report
    print(write_report(a.run_dir))


def cmd_memo(a):
    from .memo import write_memo
    print(write_memo(a.run_dir))


def cmd_budget(a):
    from .llm import LEDGER, spent_usd
    print(json.dumps({"ledger": str(LEDGER), "spent_usd": round(spent_usd(), 4)}, indent=1))


def main(argv=None):
    _load_dotenv()
    p = argparse.ArgumentParser(prog="flatline", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="live agent run against the Meta Model API")
    r.add_argument("--scenario", default="nlr", choices=["nlr", "nlr+fast", "sd", "sd+fast"])
    r.add_argument("--spec", default="specs/illustrative_large_load.md")
    r.add_argument("--designer", default="muse-wonder-1.0")
    r.add_argument("--fast", default="muse-spark-1.3")
    r.add_argument("--iters", type=int, default=8)
    r.add_argument("--effort", default="medium", help="reasoning_effort for the designer ('' to omit)")
    r.add_argument("--run-cap", type=float, default=6.0, help="hard USD cap for this run")
    r.add_argument("--no-critic", action="store_true")
    r.add_argument("--quick", action="store_true", help="smaller baseline grid search")
    r.add_argument("--out", default="runs")
    r.set_defaults(fn=cmd_run)
    b = sub.add_parser("baselines", help="run the non-LLM baselines")
    b.add_argument("--scenario", default="nlr", choices=["nlr", "nlr+fast", "sd", "sd+fast"])
    b.add_argument("--spec-json")
    b.add_argument("--quick", action="store_true")
    b.set_defaults(fn=cmd_baselines)
    v = sub.add_parser("verify", help="verify a controller file")
    v.add_argument("controller")
    v.add_argument("--scenario", default="nlr", choices=["nlr", "nlr+fast", "sd", "sd+fast"])
    v.add_argument("--spec-json")
    v.set_defaults(fn=cmd_verify)
    rp = sub.add_parser("report", help="rebuild report.html for a run directory")
    rp.add_argument("run_dir")
    rp.set_defaults(fn=cmd_report)
    mm = sub.add_parser("memo", help="write memo.md for a run directory")
    mm.add_argument("run_dir")
    mm.set_defaults(fn=cmd_memo)
    bg = sub.add_parser("budget", help="show total Meta API spend recorded in the ledger")
    bg.set_defaults(fn=cmd_budget)
    a = p.parse_args(argv)
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
