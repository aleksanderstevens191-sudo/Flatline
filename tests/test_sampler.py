"""Sampler tests that need no GPU. The real NVML sources are exercised on the rented box."""

import json

import numpy as np

from baseload.sampler import ChunkWriter, load_trace, main, parse_smi_line
from baseload.steps import event_to_host_ns


def test_parse_smi_line_instant_and_average():
    parsed = parse_smi_line("2026/11/07 05:24:30.123, 412.35, 398.10\n",
                            ["power.draw.instant", "power.draw.average"])
    assert parsed is not None
    src_us, values = parsed
    assert values == {"power.draw.instant": 412.35, "power.draw.average": 398.10}
    assert src_us % 1000 == 0  # nvidia-smi prints milliseconds, so microseconds end in 000


def test_parse_smi_line_skips_na_and_garbage():
    _, values = parse_smi_line("2026/11/07 05:24:30.123, [N/A], 398.1", ["a", "b"])
    assert values == {"b": 398.1}
    assert parse_smi_line("Failed to initialize NVML", ["a"]) is None
    assert parse_smi_line("2026/11/07 05:24:30.123, 1, 2, 3", ["a"]) is None


def test_chunks_round_trip(tmp_path):
    (tmp_path / "meta.json").write_text(json.dumps({"k": 1}))
    (tmp_path / "steps.parquet").write_bytes(b"not a power chunk")  # must be ignored
    w = ChunkWriter(tmp_path, "usage", flush_s=1e9)
    for i in range(5):
        w.add("nvml.usage", 100 - i, -1, 300.0 + i, 50)
    w.flush()
    w.add("nvml.usage", 1, -1, 1.0)
    w.flush()
    df, meta = load_trace(tmp_path)
    assert meta == {"k": 1}
    assert len(df) == 6 and w.n_chunks == 2
    assert df["host_ns"].is_monotonic_increasing


def test_no_nvml_fails_cleanly(tmp_path):
    # this machine has no GPU driver, so an NVML source must exit with a clear error, not a traceback
    assert main(["--out", str(tmp_path / "x"), "--sources", "usage", "--duration", "0.1"]) == 2


def test_fake_gpu_end_to_end(tmp_path):
    """The fake sensor updates every 20 ms. Intervals between *changes* in its value must be whole
    multiples of 20 ms: on the flat parts of the square wave consecutive updates repeat the same
    value, which is exactly why dropping repeats alone overstates the update period."""
    out = tmp_path / "fake"
    assert main(["--out", str(out), "--sources", "fake", "--duration", "1.5", "--poll-hz", "1000"]) == 0
    df, meta = load_trace(out)
    assert "clock_start" in meta and "clock_end" in meta
    assert meta["exit_codes"] == {"sampler-fake": 0}
    assert len(df) > 500

    w = df["watts"].to_numpy()
    t_ms = df["host_ns"].to_numpy() / 1e6
    changes = t_ms[1:][np.diff(w) != 0]
    gaps = np.diff(changes)
    assert len(gaps) > 5
    multiples = gaps / 20.0
    assert np.all(np.abs(multiples - np.round(multiples)) < 0.25)  # 1 ms poll jitter on a 20 ms grid
    assert np.round(multiples).max() >= 2  # repeats really do hide some updates


def test_event_to_host_ns():
    assert event_to_host_ns(1_000_000_000, 2.5) == 1_002_500_000
