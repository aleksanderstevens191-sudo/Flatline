# Prompts for Muse (Meta's tools)

Use these with **Muse Code** (Meta's coding agent) pointed at
`github.com/aleksanderstevens191-sudo/Flatline`. Do them in order; each is independent.

**Ground rules for every Muse Code task**
* Have it work on a **new branch** named in the prompt and open a pull request. Do not let it push to `main`;
  the autopilot workflow commits there.
* Budget: keep Muse Code spend under about **$60** total so at least $70 stays free for live agent runs
  (each live run is capped at $6). Check spend on the dev.meta.ai Billing page.
* Every PR must keep `pytest -q` passing.
* Note each merged feature in the README's "Built during the hackathon" section as built with Muse Code. That
  is honest and it is exactly what the "Use of Meta AI Tooling" score rewards.

---

## 1. Muse Code: animated replay of the agent's iterations (best for the demo video)

```
Repository: Flatline (Python). Read README.md, flatline/report.py and scripts/build_site.py first.

Goal: a new page that replays one agent run as an animation, for a demo video.

Each run directory runs/<stamp>/ contains run.json (see flatline/agent.py, Agent.run, for its schema:
"iterations" is a list with "iter", "rationale", "critique", "report" with "passed", "metrics", "cost").
Per-iteration grid traces are NOT saved yet; only best_arrays.npz is.

Do this on a new branch `muse/replay`:
1. In flatline/agent.py, inside the iteration loop right after `rep = run_controller(...)`, save that
   iteration's grid trace downsampled to 5 Hz as float32 to runs/<stamp>/iterNN_grid.npy. Change nothing
   else in agent.py.
2. Create flatline/replay.py with write_replay(run_dir) that writes runs/<stamp>/replay.html: one
   self-contained HTML file (Plotly from https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.2/plotly.min.js,
   everything else inline). It shows the uncontrolled demand in grey and animates the grid trace iteration by
   iteration (1.5 s per step, play/pause button, slider). Beside the chart show, for the current iteration:
   PASS/FAIL per check (ramp, band_rms, overhead) as coloured pills, cost per year, the designer's rationale and
   the critic's note. Final frame holds on the best iteration with a large "PASS · $X/yr" label.
   Support light and dark mode with CSS variables and prefers-color-scheme. Must work on a 375 px wide phone.
3. Call write_replay at the end of Agent.run (after write_report) and copy replay.html into docs/runs/ in
   scripts/build_site.py next to the report, with a "Replay" link in the index table.
4. Add a test in tests/ that builds a replay from the offline scripted run used in tests/test_core.py
   (test_agent_loop_offline) and checks the file exists and contains every iteration number.
5. Run pytest -q, then open a pull request titled "Animated replay of agent iterations (built with Muse Code)".
```

## 2. Muse Code: independent review of the physics and verifier

```
Repository: Flatline. Act as a careful reviewer, not an author. Read flatline/plant.py, flatline/verifier.py,
flatline/baselines.py and flatline/traces.py.

Look for real bugs, especially:
- energy accounting errors in _Store.apply (efficiency applied in the wrong direction, SoC clipping),
- the overhead formula in verifier.evaluate (does it double count storage losses or the SoC change?),
- off-by-one or unit errors in metrics(): ramp window, band-pass trimming, sliding windows,
- ways a controller could pass the verifier without really meeting the spec (e.g. exploiting clipping,
  NaNs, or the 5 s edge trim),
- anything in sandbox.py that lets model-written code escape the import allow-list.

For each confirmed bug: write a failing test in tests/test_review.py that demonstrates it, then fix it.
For suspicions you cannot confirm, list them in docs/REVIEW.md with file:line and reasoning.
Branch `muse/review`. Run pytest -q. Open a PR titled "Physics and verifier review (Muse Code)".
Do not change default numbers in ASSUMPTIONS or Spec.
```

## 3. Muse Code: interconnection memo export

```
Repository: Flatline. Add `flatline memo <run_dir>` that turns a finished run into the document a data-centre
team would actually send its utility.

Create flatline/memo.py with write_memo(run_dir) -> Path that writes runs/<stamp>/memo.md:
- Title, site summary (from run.json "scenario"), the utility requirements as read (spec + source excerpts).
- A compliance table: each check, limit, achieved value, margin, PASS/FAIL (from the best iteration report).
- The selected mitigation in plain English: storage sizes, power floor use, and how the controller behaves
  around job start, job end and pauses (summarise the best iteration's rationale; do not invent behaviour).
- Cost: wasted energy, capex, $/yr, compared against the fixed-floor and grid-search baselines.
- Method and limitations: copy the honesty notes from the README ("What is measured and what is assumed").
- Appendix: the full best controller code.
Wire it into flatline/cli.py as a `memo` subcommand and call it at the end of Agent.run.
Add a test using the offline scripted run in tests/test_core.py. Branch `muse/memo`. Run pytest -q.
Open a PR titled "Interconnection memo export (built with Muse Code)".
```

---

## 4. Muse Image: cover image for the X post and the video title card

Generate 3 to 4 images at about $0.01 each and pick one.

```
A wide cinematic illustration, 16:9. On the left, a vast dark hall of AI server racks glowing amber, and above
them a jagged, violently oscillating power waveform drawn in bright orange light. The waveform travels right,
passes through a thin vertical band of calm blue light, and comes out the other side as a smooth, nearly flat
line that continues across a night landscape of high-voltage transmission towers. Minimal, precise, editorial
technology illustration, deep navy and charcoal background, orange and electric blue accents, no text, no logos.
```

## 5. Muse Voice Transcribe: captions for the demo video (optional)

After recording, upload the audio to Muse Voice Transcribe (about $0.01 for a 3-minute clip), save the result as
captions, and burn them into the video or upload them with it. Videos on X are mostly watched muted, which
matters for the Most Viral prize.
