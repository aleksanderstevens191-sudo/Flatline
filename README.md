# Baseload

Open-source power smoothing for AI training runs.

When a model trains on many GPUs, they all compute at once and then all wait on the network or a
checkpoint at once, so the facility's power swings several times a second. Baseload measures those
swings on real multi-GPU training, scores them against a utility-style spec (spectral energy in the
0.1–20 Hz band and ramp rates), smooths them with filler work during low-power phases, and sizes the
smallest battery that keeps grid-side power within the spec. Every trace is published.

**Status:** week 1 of 8. Nothing below is measured yet; see [RUNS.md](RUNS.md).

| Piece | Where | Status |
|---|---|---|
| Power sampler aligned to training steps | `baseload/sampler.py`, `baseload/steps.py` | first version, not yet run on a GPU |
| Spectral analysis and spec scoring | `baseload/spectrum.py` | not started |
| Filler-work smoother | `baseload/smoother.py` | not started |
| Battery sizing | `baseload/battery.py` | not started |

* [DECISIONS.md](DECISIONS.md): what was chosen and why.
* [RUNS.md](RUNS.md): every GPU run with its config, cost and result.
* [docs/runbooks/](docs/runbooks/): step-by-step plans for each GPU session.

```bash
pip install -e ".[dev]"
pytest -q
```

Baseload grew out of [Flatline](https://github.com/aleksanderstevens191-sudo/Flatline), a different
prototype built for the Meta AI hackathon (an LLM agent that designs controllers on NREL traces).
`data/` keeps its NREL traces for offline work.

MIT licensed.
