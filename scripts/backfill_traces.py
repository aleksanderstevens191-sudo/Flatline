"""Rebuild per-iteration grid traces for runs saved before the replay existed.

Re-simulates each iterNN_controller.py (code the designer model already wrote) with the
same scenario and spec. No model calls are made; results are deterministic.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from flatline.replay import write_replay  # noqa: E402
from flatline.sandbox import run_controller  # noqa: E402
from flatline.traces import load_scenario  # noqa: E402

for run_dir in map(Path, sys.argv[1:]):
    run = json.loads((run_dir / "run.json").read_text())
    scn = load_scenario(run["config"]["scenario"])
    k = max(1, int(round(scn.fs / 5.0)))
    for it in run["iterations"]:
        out = run_dir / f"iter{it['iter']:02d}_grid.npy"
        if out.exists():
            continue
        rep = run_controller(it["code"], run["config"]["scenario"], run["spec"])
        same = bool(rep.get("passed")) == bool(it["report"].get("passed"))
        print(run_dir.name, it["iter"], "passed" if rep.get("passed") else "failed", "matches" if same else "MISMATCH")
        g = rep.get("_arrays", {}).get("grid_w")
        if g is not None:
            n = len(g) // k * k
            np.save(out, np.asarray(g[:n], float).reshape(-1, k).mean(axis=1).astype(np.float32))
    print(write_replay(run_dir))
