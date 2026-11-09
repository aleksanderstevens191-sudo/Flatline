"""square_load.py helpers. The load itself needs a CUDA GPU and runs on the rented box."""

import importlib.util
from pathlib import Path

import pytest

_path = Path(__file__).resolve().parents[1] / "scripts" / "square_load.py"
_spec = importlib.util.spec_from_file_location("square_load", _path)
square_load = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(square_load)


def test_parse_periods():
    assert square_load.parse_periods("20, 25,1000") == [20.0, 25.0, 1000.0]
    with pytest.raises(ValueError):
        square_load.parse_periods("20,-5")
    with pytest.raises(ValueError):
        square_load.parse_periods("")


def test_matmuls_for():
    assert square_load.matmuls_for(10, 1.8) == 6     # 10 ms on-phase, 1.8 ms per matmul
    assert square_load.matmuls_for(0.5, 1.8) == 1    # never an empty on-phase
    assert square_load.matmuls_for(500, 2.0) == 250


def test_default_periods_include_the_boxcar_null():
    assert 25 in square_load.DEFAULT_PERIODS_MS


def test_no_gpu_exits_cleanly(tmp_path):
    assert square_load.main(["--out", str(tmp_path / "sq"), "--seconds", "0.1"]) == 2
