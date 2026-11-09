# Decisions

One entry per choice: what, why, and what would make us revisit it. Newest at the bottom.

## 2026-11-05: v1 lives on a `v1` branch; the hackathon prototype is frozen
* **Chose:** keep the repo and name. Tag the hackathon state `v0-hackathon`, build v1 on the `v1`
  branch, and merge into `main` once hackathon judging is over.
* **Why:** v0 was an LLM agent writing controllers; v1's core is hand-written and measured on real
  GPUs. Mixing them makes the deep-dive story muddy, and changing `main` during judging could hurt
  the submission.
* **Kept from v0:** `data/nlr_*.csv`, NREL 5 Hz H100 traces (CC BY 4.0), for building the spectral
  analysis offline before any rental. At 5 Hz they hold nothing above 2.5 Hz.
* **Revisit if:** Alek prefers a separate repo.

## 2026-11-05: torch is an optional extra
* **Chose:** `pip install -e ".[train]"` pulls torch; the base install does not.
* **Why:** GPU images ship their own CUDA-matched torch, and a second install can break it. CI stays fast.

## 2026-11-05: test on the same GPU model and provider planned for week 2
* **Chose:** one H100 SXM, on the provider we plan to rent the 8-GPU node from. (Pending: Alek picks.)
* **Why:** sample rates, averaging windows and power-limit permissions depend on GPU model, driver
  and whether we get a VM or a container. A test on a different setup answers the wrong question.

## 2026-11-06: step boundaries come from CUDA events, not `synchronize()`
* **Chose:** record a `torch.cuda.Event(enable_timing=True)` at each step boundary. At the start of
  training, `synchronize()` once, read `time.monotonic_ns()`, and record an anchor event right away.
  Each step's host time is `anchor_ns + anchor.elapsed_time(step_event) * 1e6`. Events are read
  later (non-blocking `query()`, or at the end), never by stalling the loop.
* **Why:** `synchronize()` every step stops the CPU from queuing the next step's kernels, which can
  leave the GPU idle for a moment. Idle moments are power dips, so the marker would distort the very
  signal we measure. Measuring that cost would only size the distortion; events avoid it.
* **Not free, to be measured (run 1):** step time with events on vs off; drift between the GPU's
  event clock and host `monotonic_ns` over a long run (re-anchor every few hundred steps with one
  sync and compare); nanoGPT's own `loss.item()` at each log interval already syncs.
* **Week 2 note:** with DDP, gradient all-reduce runs on NCCL's stream. Record the step-end event on
  the main stream after `optimizer.step()`; DDP should make that stream wait for the all-reduce
  (check in week 2).

## 2026-11-06: the sampler runs in its own process, pinned to one core, on `monotonic_ns`
* **Chose:** a separate process (not a thread in the training process), pinned with
  `os.sched_setaffinity`, timestamping every reading with `time.monotonic_ns()`.
* **Why:** a thread would share the GIL and CPU time with the training loop, adding jitter to both.
  `monotonic_ns` never jumps (unlike `time.time_ns()` under NTP) and on Linux is one clock shared by
  all processes, so sampler and training timestamps sit on the same axis.
* **To be measured (run 1):** step time with the sampler on vs off; whether NVML's sample-buffer
  timestamps are Unix-epoch microseconds, and their offset from `monotonic_ns`.

## 2026-11-07: Claude wrote the first sampler, to Alek's design
* **Chose:** at Alek's request, Claude wrote `flatline/sampler.py` and `flatline/steps.py` from the
  design in the two 2026-11-06 entries. Alek reviews them and should be able to explain every line
  before run 1.
* **Why:** it saves a weekday evening, and the design decisions (sources, clocks, events, process
  isolation) were Alek's.
* **Unchanged:** the plan that Alek writes the spectral analysis, the smoother and the battery sizing.

## 2026-11-09: Claude wrote the square-wave load and the nanoGPT patch
* **Chose:** at Alek's request, Claude wrote `scripts/square_load.py` and `scripts/patch_nanogpt.py`.
  The square-wave design (periods, known edges, the 25 ms null) is from Alek's answers on 2026-11-06.
* **How edges are timed:** a CUDA event before the first and after the last matmul of each on-phase,
  mapped onto `monotonic_ns` from one anchor per block, the same method as `steps.py`. Calibration of
  one matmul only sets how many to queue; the recorded edges are what the GPU actually did.
* **Unchanged:** Alek writes the analysis and the other core pieces.

## 2026-11-09: renamed to Baseload, in its own repo
* **Chose:** the 8-week build is now **Baseload**, in its own public repo. Its history is the old
  `v1` branch of Flatline, which becomes `main` here. The Python package is `baseload`, so paths
  like `flatline/sampler.py` in the entries above are now `baseload/sampler.py`. This replaces the
  2026-11-05 plan to merge `v1` into Flatline's `main` after judging.
* **Why:** Alek already has a public repo called Flatline (the hackathon entry), and two projects
  with one name would confuse anyone reading either. "Baseload" is the grid term for steady,
  constant demand, which is what this project makes a training run look like.
