# Submission answers (draft)

Track: **Indie developer**. Problem statement: **Push the Frontier** (energy; understand and control a physical system).
Bonus categories to flag: **Best Agentic Use-Case**, **Most Viral Project** (submit the X post link).

**What was built during the hackathon:** everything in the repository. The code, specs, tests and docs were written
Nov 3–4, 2026, and the commit history shows it. Pre-existing and not ours: the NREL measured power trace (CC BY 4.0)
and open-source libraries. Development used an AI coding assistant (Claude). The controllers shown in the
demo were written live by Muse Wonder.

**Project name:** Flatline

**One-liner:** An agent that writes the controller keeping an AI training cluster's power draw inside the
grid's limits.

**What it does**
AI training makes every GPU in a cluster speed up and slow down together. Measured on 64 H100s training
Llama-2-70B and scaled to a 16,000-GPU site, that is a 2.7 MW square wave every ten seconds and 8 MW steps at
job start and end, right in the frequency band where it can shake power plants. Utilities are starting to
require large AI loads to prove they can control this. Flatline takes the utility's requirements in plain
English and a measured power trace, and returns a working controller, the storage it needs, and a
compliance report. Muse Spark turns the requirements into exact limits. Muse Wonder writes the controller
as code. A deterministic simulator and verifier score it on the real trace. Muse Spark then looks at the
resulting plots and explains what failed, and Wonder rewrites until the design passes and stops getting
cheaper.

**How it uses Meta's models**
* Muse Spark 1.3 reads a utility spec and extracts machine-checkable limits with structured tool calls,
  quoting its sources.
* Muse Wonder 1.0 writes complete controller modules (not parameter tweaks) in a tool-calling loop over its
  long context, carrying every previous attempt and verifier report forward.
* Muse Spark 1.3 uses image understanding: it reads the rendered waveform and power spectrum of each attempt
  and diagnoses the physics, which goes back to Wonder as feedback.
* Muse Code (Meta's coding agent) built three features during the hackathon: the animated replay, an
  independent physics and verifier review that found and fixed four real bugs (including a sandbox escape),
  and the interconnection memo export. Muse Image made the cover image.
* Each role uses the cheapest model that can do it. A full design run costs well under a dollar.

**What's technically interesting**
* Real data: NREL's measured 5 Hz GPU power trace (CC BY 4.0), with a plant model covering GPU power floors,
  a battery and a supercapacitor bank, including C-rate limits, round-trip losses and capital cost.
* An honest judge: the LLM never grades itself. A deterministic verifier checks ramp rate, band-limited RMS
  oscillation (Butterworth band-pass, sliding windows) and energy overhead including storage losses.
* Hard baselines: a fixed power floor and a 500-design grid search over a tuned classical controller. The agent
  has to beat both.
* Causality is enforced: the controller sees only what a real facility controller would see, including
  scheduler announcements, never future demand.
* Model-written code is AST-checked and run in an isolated, resource-limited process. Budget is enforced
  before every call against a committed spend ledger.
* 21 tests, including the full agent loop against a fake OpenAI-compatible server.

**Result (live run, real data)**
On a measured Llama-2-70B training trace scaled to 16,384 H100s, Muse Wonder's eighth design passed every limit
at $86k per year with 0.6% wasted energy. The cheapest fixed GPU power floor that meets the grid checks wastes 14%
($869k/yr), and the best of 500 tuned classical designs needs a battery eight times larger ($291k/yr). The run
took 17 model calls, about ten minutes and $0.91 of API credit. On a harder scenario with sub-second swings added,
the agent redesigned from scratch: a supercapacitor-only system at $53k per year against $301k for the best
classical design.

**Benchmark (20 more live runs, $18.34)**
Across two measured workloads (Llama-2-70B and Stable Diffusion), two utility specs and three agent setups, the agent
produced a passing design in 16 of 20 runs and beat the best of 500 tuned classical designs in 14. On Stable Diffusion
under the strict spec, where no classical design and no power floor can meet the limits, it passed in 5 of 5 runs. We
report what did not work too: the vision critic showed no measurable benefit in this sample, and repeat runs vary.

**Impact**
FERC has ordered reliability standards for large computational loads by the end of 2026, and NERC has issued
a Level 3 alert. Every new AI campus needs a smoothing strategy its utility will accept, and the
choice is worth hundreds of thousands of dollars a year per site. Flatline turns that from weeks of
specialist work into a run that takes minutes and an auditable report.

**What's next**
Closed-loop operation on live GPU telemetry, real utility tariffs as input, and price-aware storage dispatch
on ERCOT and PJM market data. This is version zero of an open-source power smoother for training runs.

**Links:** GitHub: <repo URL> · Live report: <GitHub Pages URL> · Video: <URL>
