"""Regression tests from the physics/verifier/sandbox review (docs/REVIEW.md).

Each test demonstrates a confirmed bug on the pre-fix code: the verifier
exempting the first/last 5 s from the band check, the ramp metric dividing by
the requested window instead of the sampled window, overhead ignoring the
plant's initial state of charge, and sandbox checks that could be walked
around with getattr/__builtins__/numpy file functions.
"""

import math

import numpy as np
import pytest

from flatline.plant import ASSUMPTIONS, Design, SimResult, _Store
from flatline.sandbox import CodeRejected, check_code
from flatline.traces import Scenario
from flatline.verifier import Spec, evaluate, metrics


def flat_scn(gpu_w, fs=50.0):
    return Scenario(name="t", fs=fs, gpu_w=np.asarray(gpu_w, float), n_gpus=1000,
                    gpu_tdp_w=700.0, base_w=1e5, events=[])


# ---------- plant: checked, and correct (guard against regressions) ----------
def test_storage_round_trip_efficiency():
    eta = math.sqrt(ASSUMPTIONS["battery_round_trip_eff"])
    s = _Store(1000.0, 2000.0, ASSUMPTIONS["battery_round_trip_eff"])
    s.apply(-100e3, 3600.0)                     # draw 100 kWh from the grid
    assert s.soc == pytest.approx(500.0 + 100.0 * eta)
    s.apply(100e3, 3600.0)                      # deliver 100 kWh to the site
    assert s.soc == pytest.approx(500.0 + 100.0 * eta - 100.0 / eta)


# ---------- verifier: band check must cover the trace edges ----------
def test_band_rms_counts_burst_at_trace_start():
    fs = 50.0
    t = np.arange(0, 180, 1 / fs)
    scn = flat_scn(np.full_like(t, 3e5))
    amp = 0.02 * scn.nameplate_w
    grid = 5e5 + np.where(t < 4.0, amp * np.sin(2 * math.pi * t), 0.0)
    m = metrics(grid, scn, Spec(band_window_s=10.0))
    # The same burst mid-trace measures ~0.89%; at the edge it must not vanish.
    assert m["band_rms_max_frac"] > Spec().band_rms_max_frac


# ---------- verifier: ramp must use the actual sampled window ----------
def test_ramp_with_non_divisible_window():
    fs = 50.0
    t = np.arange(0, 60, 1 / fs)
    scn = flat_scn(np.full_like(t, 3e5))
    slope = 0.01 * scn.nameplate_w              # exactly 1%/s
    m = metrics(3e5 + slope * t, scn, Spec(ramp_window_s=0.03))
    assert m["ramp_max_frac_per_s"] == pytest.approx(0.01, rel=0.01)


# ---------- verifier: overhead must start from the plant's initial SoC ----------
def _sim_with_battery_soc(soc_kwh, n=1000):
    scn = flat_scn(np.full(n, 3e5))
    sim = SimResult(grid_w=scn.facility_w.copy(), burner_w=np.zeros(n),
                    battery_w=np.zeros(n), cap_w=np.zeros(n),
                    battery_soc_kwh=np.full(n, soc_kwh), cap_soc_kwh=np.zeros(n),
                    design=Design(battery_kwh=100.0, battery_kw=200.0), clipped_steps=0)
    return sim, scn


def test_overhead_charges_net_soc_drawdown_from_initial():
    sim, scn = _sim_with_battery_soc(40.0)      # plant starts stores at 50% of 100 kWh
    rep = evaluate(sim, scn, Spec())
    e_fac = float(scn.facility_w.sum() * scn.dt / 3.6e6)   # kWh
    assert rep["metrics"]["overhead_frac"] == pytest.approx(10.0 / e_fac, rel=0.01)


def test_overhead_credits_net_soc_increase_from_initial():
    sim, scn = _sim_with_battery_soc(60.0)
    rep = evaluate(sim, scn, Spec())
    e_fac = float(scn.facility_w.sum() * scn.dt / 3.6e6)
    assert rep["metrics"]["overhead_frac"] == pytest.approx(-10.0 / e_fac, rel=0.01)


# ---------- sandbox: the allow-list must not be walk-around-able ----------
@pytest.mark.parametrize("code", [
    # getattr with a dunder name does exactly what the Attribute check bans
    "class Controller:\n    def step(self, obs):\n        return getattr((), '__class__')\n",
    "class Controller:\n    def step(self, obs):\n        return getattr((), '__cl' + 'ass__')\n",
    "class Controller:\n    def step(self, obs):\n        return hasattr((), '__subclasses__')\n",
    # the builtins dict hands back every banned name as a string lookup
    "class Controller:\n    def step(self, obs):\n        return __builtins__['eval']('1')\n",
    # numpy is allowed, but its file/ctypes surface is not "no file access"
    "import numpy as np\nclass Controller:\n    def step(self, obs):\n        return np.savetxt('/tmp/x', [1])\n",
    "import numpy as np\nclass Controller:\n    def step(self, obs):\n        return np.load('/tmp/x.npy')\n",
    "import numpy as np\nclass Controller:\n    def step(self, obs):\n        return np.ctypeslib.load_library('x', '.')\n",
    "from numpy import savetxt\nclass Controller:\n    def step(self, obs):\n        return savetxt('/tmp/x', [1])\n",
    "import numpy.ctypeslib\nclass Controller:\n    def step(self, obs):\n        return {}\n",
    "from numpy import *\nclass Controller:\n    def step(self, obs):\n        return {}\n",
])
def test_sandbox_rejects_allowlist_escapes(code):
    with pytest.raises(CodeRejected):
        check_code(code)


def test_sandbox_still_allows_plain_getattr():
    # The hand-written reference controller uses getattr(self, 't_train', ...);
    # only dunder access is an escape.
    check_code("class Controller:\n    def step(self, obs):\n        return getattr(self, 't_train', 0)\n")
