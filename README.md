# Flatline

![Flatline: jagged training power becomes a smooth line on the grid](docs/cover.jpg)

**An agent that writes the controller keeping an AI training cluster's power draw inside the grid's limits.**
Built on Meta's Muse models for the Meta Global AI Developer Hackathon (Push the Frontier track: energy).

![Measured training power, scaled to a 16k-GPU cluster](docs/problem.png)

## The problem

When a large model trains, every GPU computes, then every GPU waits on the network, then every GPU
computes again. They do it in lockstep. The plot above is a real measurement: 64 H100s fine-tuning
Llama-2-70B, sampled five times a second by NREL. The power of all 16 nodes moves together with a
correlation of 1.00. Scale that to 16,384 GPUs and the grid sees a 2.7 MW square wave every ten seconds,
an 8 MW step when the job starts and another when it ends.

Utilities care because swings between roughly 0.1 and 20 Hz can excite the mechanical resonances of
power plants. Microsoft, OpenAI and NVIDIA described the problem in 2025
([arXiv:2508.14318](https://arxiv.org/abs/2508.14318)) and shipped no code. NERC issued a Level 3 alert on
large computational loads in 2026, and FERC has ordered standards for them. Every new AI campus now has to
show its utility a controller that keeps it inside limits like these, and today that is weeks of
specialist work per site.

## What Flatline does

You give it a utility's requirements in plain English and a training workload's power trace. It returns a
working controller (Python), the storage it needs, and a pass/fail compliance report against those
requirements, with the cheapest design it found.

```
utility spec (prose) ──► Muse Spark ──► machine-checkable limits ─┐
                                                                  ▼
measured power trace ──► baselines (no AI) ──► Muse Wonder writes controller code
                                                      ▲                │
                         Muse Spark looks at the      │                ▼
                         plots and diagnoses ◄── sandbox + deterministic verifier
```

* **Muse Spark reads the spec.** Turns "the RMS of demand in the 0.1–20 Hz band shall not exceed 0.5
  percent of nameplate over any 60-second window" into numbers, quoting where each came from.
* **Muse Wonder designs.** Writes a complete controller module and a storage design against the plant
  model: a GPU power floor ("burner"), a facility battery and a supercapacitor bank, each with real limits,
  efficiencies and costs.
* **The verifier judges.** Deterministic code, with no model involved, simulates the controller on the
  measured trace and checks ramp rate, band-limited oscillation and energy overhead. Only it can say "pass".
* **Muse Spark critiques with its eyes.** It is shown the rendered waveform and spectrum as an image and
  writes back what is failing, where and why. The designer rewrites, until the design passes and stops
  getting cheaper.

The model can see scheduler announcements (job start, job end, evaluation pauses, published 90 s ahead),
exactly as a training framework would. It never sees future power demand.

## Baselines it has to beat

Computed without any model on the default spec:

| Approach | Passes? | Cost per year |
|---|---|---|
| Uncontrolled | no: 58%/s ramps, 7.8% band RMS | — |
| Fixed GPU power floor (minimum that meets the grid checks) | no: wastes 14% of all energy | $869k |
| Tuned classical controller: low-pass + battery + supercap, 500-design grid search | yes (136 of 500 designs): best uses a 2,500 kWh battery and a 50% floor | $291k |
| **Flatline (Muse Wonder + Muse Spark), [live run](https://aleksanderstevens191-sudo.github.io/Flatline/runs/20261103-194306-nlr.html)** | **yes, 0.6% wasted energy, 300 kWh battery + 40 kWh supercap** | **$86k** |

The agent's design is 3.4x cheaper than the best classical design, uses a battery one-eighth the size, and
cost $0.91 of API credit to produce (8 design iterations, 17 model calls, about 10 minutes). That is one run; the
benchmark below repeats it 20 times across workloads and specs. Cost is wasted energy at $60/MWh plus storage capital over ten years. All assumptions are in
[`flatline/plant.py`](flatline/plant.py), in one place.

## Run it

```bash
pip install -e ".[dev]"
pytest -q                                   # 20 tests, no API key needed
flatline baselines                          # the no-AI baselines
cp .env.example .env                        # add MODEL_API_KEY from dev.meta.ai
flatline run                                # live agent run, ~$0.50–2, hard cap $4
flatline run --spec specs/illustrative_strict.md --scenario nlr+fast
flatline budget                             # total spend from the ledger
```

Every run writes `runs/<timestamp>/` with `report.html`, `run.json` (every prompt-visible number, every
line of code, every critique), each iteration's controller, and the best controller.

**Autopilot.** Add `MODEL_API_KEY` as a repository secret and run the `autopilot` workflow. It runs the agent
on GitHub's machines, commits the run and publishes the report to GitHub Pages. Spend is written to
`runs/ledger.jsonl`, and no call is sent that could push the total past $140.

## Benchmark: 20 more live runs

Run in parallel on GitHub Actions ([workflow](.github/workflows/benchmark.yml), results in
[`runs/bench/summary.json`](runs/bench/summary.json)): two measured NREL workloads (Llama-2-70B and Stable
Diffusion, each also with synthetic sub-second swings), two utility specs, and three agent setups. A run wins
when its design passes every limit and costs less per year than the best of 500 tuned classical designs.

| Agent setup | Passed | Beat classical | Median cost vs classical | API cost |
|---|---|---|---|---|
| Muse Wonder + vision critic | 9 / 12 | 8 / 12 | 75% | $13.02 |
| Muse Wonder, no critic | 4 / 4 | 3 / 4 | 41% | $3.70 |
| Muse Spark + vision critic | 3 / 4 | 3 / 4 | 57% | $1.63 |

* **Overall:** a passing design in 16 of 20 runs, beating the best classical design in 14. Total cost $18.34.
* **Where classical control fails outright:** on Stable Diffusion under the strict spec (with and without fast
  swings), none of the 500 classical designs and no fixed power floor meets the limits. The agent passed in
  5 of 5 runs, at $124k–$295k a year.
* **The vision critic did not measurably help** in this sample. Wonder alone did as well or better. Four runs
  per arm is too few to call it either way, so it stays on by default and is easy to switch off (`--no-critic`).
* **Muse Spark is a usable cheap designer:** 3 of 4 passed at about $0.41 a run.
* **Run-to-run variance is real.** Two identical Wonder runs on the Llama trace landed at 20% and 59% of the
  classical cost, and both benchmark runs on Llama with synthetic sub-second swings failed, though an earlier
  run on that scenario passed. Running the agent a few times and keeping the cheapest passing design is cheap.

## What the agent actually invented

The winning controller (iteration 8, [code](runs/20261103-194306-nlr/best_controller.py)) was written by Muse
Wonder. Three ideas carry it, and none is in the classical family the grid search explores:

* **It reads the scheduler.** When a job start is announced, it begins raising grid draw early (burning a little
  power on idle GPUs) so the 8 MW step reaches the grid as a slow ramp. Storage no longer has to swallow it.
* **Anti-windup.** Iterations 3 and 4 found that storage pinned at empty or full made the grid snap; the fix was
  to sync the battery's filter state to what it actually delivered and overflow cap to battery to burner.
* **It sized storage from its own telemetry.** It read the state-of-charge swings in the verifier's
  diagnostics and shrank the battery from 900 kWh to 300 kWh, failing once at 200 kWh and backing off.

Limits, stated plainly: it hard-codes an 11 MW pre-ramp level taken from the workload facts it was given, and
on the `nlr+fast` scenario (synthetic sub-second swings it never saw) the same controller misses the ramp limit
(2.6%/s vs 2%/s). Re-running the agent on that scenario is how it is meant to be used, and it works:
[the `nlr+fast` run](https://aleksanderstevens191-sudo.github.io/Flatline/runs/20261103-195550-nlr_fast.html)
produced a different design, supercapacitor only with no battery, that passes at $53k/yr against $301k/yr for the
best classical design and $1.44M/yr for the power floor ($0.80 of API credit).

Change the requirements and it redesigns. On the stricter
[weak-grid spec](specs/illustrative_strict.md) (half the ramp limit, half the oscillation limit, an 8% swing cap
and a 6% energy cap), the fixed power floor fails outright and only 45 of 500 classical designs pass, the best
needing a 4,500 kWh battery at $301k/yr. The agent's eighth design passes at $178k/yr with a 700 kWh battery
([run](https://aleksanderstevens191-sudo.github.io/Flatline/runs/20261103-201427-nlr.html), $0.92 of API credit).

Every run also has an animated replay of all eight attempts (the "Replay" column on the
[runs index](https://aleksanderstevens191-sudo.github.io/Flatline/)). The traces for these three runs were rebuilt
after the fact by re-simulating each controller the designer wrote (`scripts/backfill_traces.py`, no model
calls); all 24 reproduced their original pass/fail result.

## What is measured and what is assumed

* **Measured:** the power trace (NREL/NLR, CC BY 4.0, see [`data/`](data/README.md)).
* **Assumed:** that the whole cluster swings in lockstep (the worst case, and what the 16 measured nodes do),
  a constant non-GPU load of 20% of GPU nameplate, storage costs and efficiencies.
* **Limited:** the measurement is 5 Hz, so it holds no real content above 2.5 Hz. The `nlr+fast` scenario adds
  a labelled synthetic sub-second compute/communicate wave to exercise the rest of the band.
* **Illustrative:** both specs in [`specs/`](specs/) were written for this project in the shape of a real
  utility requirement. They are not a real tariff.
* **Sandbox:** model code is AST-checked against an import allow-list and run in an isolated child process
  with CPU and memory limits. That is defence in depth for a research tool, not a security boundary.

## Built during the hackathon

Every line of code, spec, test and document in this repository was written during the Meta Global AI
Developer Hackathon building period (Oct 27 – Nov 4, 2026); the commit history starts on Nov 3, 2026. That
includes the trace pipeline, plant model, verifier, baselines, sandbox, the Muse agent loop (spec reader,
designer, vision critic), budget ledger, report, tests and the autopilot workflow. Development used an AI
coding assistant (Claude); the controllers in `runs/` were written by Meta's Muse models at run time.
Three features were built with Muse Code, Meta's coding agent: the animated run replay
(`flatline/replay.py`), the physics and verifier review ([docs/REVIEW.md](docs/REVIEW.md)), which found and
fixed four bugs, and the interconnection memo export (`flatline/memo.py`, `flatline memo <run_dir>`).
The 3D landing page polish (glass data hall, lattice towers, glowing grid floor) was built with Muse Code.
The cover image was generated with Muse Image.

Not ours, used under their licences: the measured power trace (NREL/NLR, CC BY 4.0, see
[`data/`](data/README.md)) and open-source libraries (NumPy, SciPy, Matplotlib, the OpenAI Python SDK, Plotly).

## Where this goes

This repository is version zero of an open-source power smoother for training runs. Next: a closed-loop
mode that runs the controller against live GPU telemetry, real utility tariffs as input, and price-aware
storage dispatch on ERCOT and PJM data.

MIT licensed.
