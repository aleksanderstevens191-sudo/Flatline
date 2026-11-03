import json
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from flatline.baselines import FloorController, NoControl
from flatline.plant import ASSUMPTIONS, Design, simulate
from flatline.sandbox import CodeRejected, check_code, run_controller
from flatline.traces import Scenario, load_scenario
from flatline.verifier import Spec, evaluate, metrics

REF = Path(__file__).with_name("reference_controller.py").read_text()


def flat_scn(gpu_w, fs=50.0, events=()):
    return Scenario(name="t", fs=fs, gpu_w=np.asarray(gpu_w, float), n_gpus=1000, gpu_tdp_w=700.0,
                    base_w=1e5, events=list(events))


@pytest.fixture(scope="module")
def nlr():
    return load_scenario("nlr")


# ---------- verifier math ----------
def test_ramp_metric_on_linear_ramp():
    fs = 50.0
    t = np.arange(0, 60, 1 / fs)
    scn = flat_scn(np.full_like(t, 3e5))
    slope = 0.01 * scn.nameplate_w  # 1%/s
    m = metrics(3e5 + slope * t, scn, Spec())
    assert m["ramp_max_frac_per_s"] == pytest.approx(0.01, rel=1e-3)


def test_band_rms_of_in_band_sine():
    fs = 50.0
    t = np.arange(0, 300, 1 / fs)
    scn = flat_scn(np.full_like(t, 3e5))
    amp = 0.02 * scn.nameplate_w
    m = metrics(5e5 + amp * np.sin(2 * math.pi * 1.0 * t), scn, Spec())
    assert m["band_rms_max_frac"] == pytest.approx(0.02 / math.sqrt(2), rel=0.03)


def test_out_of_band_sine_is_ignored():
    fs = 50.0
    t = np.arange(0, 600, 1 / fs)
    scn = flat_scn(np.full_like(t, 3e5))
    amp = 0.02 * scn.nameplate_w
    m = metrics(5e5 + amp * np.sin(2 * math.pi * 0.005 * t), scn, Spec())
    assert m["band_rms_max_frac"] < 0.002


def test_spec_validation_catches_nyquist():
    assert Spec(band_hi_hz=30).validate(50.0)


# ---------- plant ----------
def test_storage_energy_accounting():
    fs = 50.0
    scn = flat_scn(np.full(int(100 * fs), 3e5))

    class Discharge:
        def step(self, obs):
            return {"battery_w": 1e5}

    d = Design(battery_kwh=10.0, battery_kw=200.0)
    sim = simulate(scn, Discharge(), d)
    # 100 kW for 100 s = 2.78 kWh at the terminals; SoC drops by that / sqrt(eta)
    used = sim.battery_soc_kwh[0] - sim.battery_soc_kwh[-1]
    eta = math.sqrt(ASSUMPTIONS["battery_round_trip_eff"])
    assert used == pytest.approx(100 * 100 / 3600 / eta, rel=0.01)
    assert np.allclose(sim.grid_w, scn.facility_w - 1e5)


def test_storage_clips_at_empty():
    scn = flat_scn(np.full(5000, 3e5))

    class Drain:
        def step(self, obs):
            return {"cap_w": 5e6}

    sim = simulate(scn, Drain(), Design(cap_kwh=0.1, cap_kw=180.0))
    assert sim.cap_soc_kwh.min() >= 0
    assert sim.clipped_steps > 0


def test_burner_cannot_exceed_tdp():
    scn = flat_scn(np.full(100, 6e5))

    class Burn:
        def step(self, obs):
            return {"burner_w": 1e9}

    sim = simulate(scn, Burn(), Design())
    assert sim.grid_w.max() == pytest.approx(scn.nameplate_w)


def test_design_c_rate_limits():
    assert Design(cap_kwh=1, cap_kw=5000).problems()
    assert not Design(cap_kwh=1, cap_kw=1800).problems()


# ---------- the real scenario ----------
def test_nlr_scenario_shape(nlr):
    kinds = [e["kind"] for e in nlr.events]
    assert "job_start" in kinds and "job_end" in kinds and kinds.count("pause_start") >= 3
    assert all(e["t_announce"] <= e["t"] for e in nlr.events)


def test_uncontrolled_fails_and_full_floor_is_too_expensive(nlr):
    spec = Spec()
    assert not evaluate(simulate(nlr, NoControl(), Design()), nlr, spec)["passed"]
    rep = evaluate(simulate(nlr, FloorController(1.0), Design()), nlr, spec)
    assert rep["checks"]["ramp"] and rep["checks"]["band_rms"] and not rep["checks"]["overhead"]


def test_default_spec_is_achievable(nlr):
    """A hand-written planner passes, so agent failures are real failures."""
    rep = run_controller(REF.replace('"cap_kwh": 8.0, "cap_kw": 8000.0', '"cap_kwh": 15.0, "cap_kw": 9000.0'),
                         "nlr", Spec().to_dict(), keep_arrays=False)
    assert rep["passed"], rep


# ---------- sandbox ----------
@pytest.mark.parametrize("bad", [
    "import os\nclass Controller:\n    def step(self, o): return {}",
    "class Controller:\n    def step(self, o): return open('x')",
    "class Controller:\n    def step(self, o): return ().__class__.__subclasses__()",
    "from subprocess import run\nclass Controller: pass",
    "x = 1",
])
def test_sandbox_rejects(bad):
    with pytest.raises(CodeRejected):
        check_code(bad)


def test_sandbox_reports_crash():
    rep = run_controller("class Controller:\n    def step(self, obs):\n        return 1/0\n", "nlr", Spec().to_dict())
    assert not rep["passed"] and any("ZeroDivisionError" in p for p in rep["problems"])


# ---------- budget guard ----------
def test_budget_guard(tmp_path, monkeypatch):
    from flatline import llm as L
    monkeypatch.setattr(L, "LEDGER", tmp_path / "ledger.jsonl")
    obj = L.MetaLLM.__new__(L.MetaLLM)
    obj.run_cap, obj.budget, obj.usage = 0.01, 140.0, L.Usage()
    with pytest.raises(L.BudgetExceeded):
        obj._guard("muse-wonder-1.0", 100_000, 16_000)
    (tmp_path / "ledger.jsonl").write_text(json.dumps({"usd": 139.99}) + "\n")
    obj.run_cap = 100.0
    with pytest.raises(L.BudgetExceeded):
        obj._guard("muse-spark-1.3", 10_000, 2_000)


def test_pricing():
    from flatline.llm import price_call
    assert price_call("muse-spark-1.3", 8000, 0, 1000) == pytest.approx(0.01425)
    assert price_call("muse-wonder-1.0", 8000, 6000, 1000) == pytest.approx((2000 * 4 + 6000 * 0.2 + 1000 * 20) / 1e6)


# ---------- the agent loop, offline ----------
def _tool_msg(name, args):
    return SimpleNamespace(content=None, tool_calls=[SimpleNamespace(
        id=f"call_{name}", function=SimpleNamespace(name=name, arguments=json.dumps(args)))])


def test_agent_loop_offline(tmp_path):
    from flatline.agent import Agent, AgentConfig
    from flatline.llm import ScriptedLLM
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
    run = json.loads((Path(res["out"]) / "run.json").read_text())
    assert run["live"] is False
    assert run["best_iter"] == 2
    assert not run["iterations"][0]["report"]["passed"]
    assert (Path(res["out"]) / "report.html").exists()
    assert "Offline test run" in (Path(res["out"]) / "report.html").read_text()


def test_memo_offline(tmp_path):
    from flatline.agent import Agent, AgentConfig
    from flatline.llm import ScriptedLLM
    from flatline.memo import write_memo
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
    assert run["best_iter"] == 2
    path = write_memo(run_dir)   # Agent.run already wrote one; this checks it is a pure function of run.json
    assert path == run_dir / "memo.md"
    assert path.exists()
    text = path.read_text()
    for section in ("## 1. Site", "## 2. Utility requirements", "## 3. Selected mitigation",
                    "## 4. Cost", "## 5. Method and limitations", "## Appendix A",
                    "## Appendix B", "| Check | Limit | Achieved | Margin | Result |"):
        assert section in text
    best = next(i for i in run["iterations"] if i["iter"] == run["best_iter"])
    assert best["code"].rstrip() in text                     # appendix carries the full controller
    assert f"${best['report']['cost']['total_usd_per_yr']:,}/yr" in text
    assert run["scenario"]["source"].split(",")[0] in text


def test_second_workload_loads():
    from flatline.traces import SCENARIOS
    assert "sd" in SCENARIOS
    sd = load_scenario("sd")
    kinds = [e["kind"] for e in sd.events]
    assert kinds[0] == "job_start" and "job_end" in kinds and kinds.count("pause_start") >= 5
    # the default Llama scenario is unchanged by the workload registry
    nlr = load_scenario("nlr")
    assert nlr.n == 93700 and nlr.events[0]["t"] == 89.2
