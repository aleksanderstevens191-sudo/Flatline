"""Child process: load a controller file, simulate it, verify it, write report.json.

Invoked as: python -I sandbox_runner.py <workdir> <scenario> <repo_root>
"""

import json
import sys

try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (240, 240))
    resource.setrlimit(resource.RLIMIT_AS, (3 * 1024 ** 3, 3 * 1024 ** 3))
except Exception:  # pragma: no cover - non-POSIX
    pass


def main():
    workdir, scenario, repo = sys.argv[1], sys.argv[2], sys.argv[3]
    sys.path.insert(0, repo)
    import numpy as np
    from flatline.plant import Design, simulate
    from flatline.traces import load_scenario
    from flatline.verifier import Spec, evaluate

    spec = Spec.from_dict(json.load(open(f"{workdir}/spec.json")))
    scn = load_scenario(scenario)
    ns: dict = {"__name__": "controller"}
    code = open(f"{workdir}/controller.py").read()
    exec(compile(code, "controller.py", "exec"), ns)  # noqa: S102 - code was AST-checked by the parent
    design = Design.from_dict(ns.get("DESIGN"))
    ctrl = ns["Controller"]()
    sim = simulate(scn, ctrl, design)
    rep = evaluate(sim, scn, spec)
    with open(f"{workdir}/report.json", "w") as f:
        json.dump(rep, f, default=lambda o: bool(o) if isinstance(o, np.bool_) else float(o))
    np.savez_compressed(f"{workdir}/arrays.npz", grid_w=sim.grid_w.astype(np.float32),
                        burner_w=sim.burner_w.astype(np.float32), battery_w=sim.battery_w.astype(np.float32),
                        cap_w=sim.cap_w.astype(np.float32), battery_soc_kwh=sim.battery_soc_kwh.astype(np.float32),
                        cap_soc_kwh=sim.cap_soc_kwh.astype(np.float32))


if __name__ == "__main__":
    main()
