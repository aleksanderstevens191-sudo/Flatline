import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from flatline.verifier import Spec

REF = Path(__file__).with_name("reference_controller.py").read_text()


def _tool_msg(name, args):
    return SimpleNamespace(content=None, tool_calls=[SimpleNamespace(
        id=f"call_{name}", function=SimpleNamespace(name=name, arguments=json.dumps(args)))])


def test_replay_from_offline_run(tmp_path):
    from flatline.agent import Agent, AgentConfig
    from flatline.llm import ScriptedLLM
    from flatline.replay import write_replay

    spec_args = {k: v for k, v in Spec().to_dict().items()}
    spec_args["source_excerpt"] = "scripted"
    code = REF.replace('"cap_kwh": 8.0, "cap_kw": 8000.0', '"cap_kwh": 15.0, "cap_kw": 9000.0')
    script = [
        SimpleNamespace(content="thinking out loud, no tool call", tool_calls=None),
        _tool_msg("set_constraints", spec_args),
        _tool_msg("propose_controller", {"rationale": "scripted no-op", "code": "class Controller:\n    def step(self, obs):\n        return {}\n"}),
        SimpleNamespace(content="scripted critique", tool_calls=None),
        _tool_msg("propose_controller", {"rationale": "scripted reference", "code": code}),
        SimpleNamespace(content="scripted critique", tool_calls=None),
    ]
    cfg = AgentConfig(max_iters=2, quick_baselines=True, out_dir=str(tmp_path))
    res = Agent(ScriptedLLM(script), cfg, log=lambda *_: None).run()
    run_dir = Path(res["out"])
    run = json.loads((run_dir / "run.json").read_text())

    path = write_replay(run_dir)
    assert path == run_dir / "replay.html"
    assert path.exists()
    text = path.read_text()
    for rec in run["iterations"]:
        assert f'"iter": {rec["iter"]}' in text
        trace = run_dir / f"iter{rec['iter']:02d}_grid.npy"
        assert trace.exists()
        assert np.load(trace).dtype == np.float32
