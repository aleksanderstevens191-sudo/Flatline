# Week 1: the $5 one-GPU test

**Goal:** answer four questions on one rented H100, for about $5, and come home with one plot.

1. How often does each power source *really* update? (Not how often we ask.)
2. Are readings instantaneous or averaged, and over what window?
3. Can we set a power limit on this host?
4. What does power look like during nanoGPT training, with step boundaries marked?

**Rule:** the meter only runs while we measure. All code is written and tested on a laptop first.
If something breaks on the box, save what you have, stop the instance, fix it at home.

---

## Part 0: before renting (weekday evenings, $0)

### 0.1 Answer these before writing the sampler

Write your answers in a few sentences each (paste them in the project thread). These are the
questions an interviewer will ask about this code.

1. **Poll rate vs update rate.** If you call `nvmlDeviceGetPowerUsage` in a tight loop you might get
   10,000 readings a second. How will you find out how often the *value* actually changes?
2. **Clocks.** NVML's sample buffer stamps samples with its own timestamp (microseconds). Your
   training loop logs step times in Python. Which clock will you use for each, and how will you put
   them on one time axis? How will you check the offset?
3. **Async CUDA.** `loss.backward()` returns before the GPU finishes. Where does a step begin and end
   in wall-clock time, and what do you do so your step marker matches GPU activity rather than the
   CPU queuing work?
4. **Instant or averaged?** How would you design a load whose power you *know*, so that you can tell
   a 25 ms average from an instant reading from a 1 s average just by looking at the trace?
   (Hint: a square wave, at several periods.)
5. **Observer effect.** Does a polling thread in the training process slow training or distort the
   timing? Separate process, or thread? Why?

### 0.2 Code

* `flatline/sampler.py` (done, see DECISIONS 2026-11-07; dry run with `--sources fake`): sources, same output format (one row per reading:
  `source, host_time_ns, device_time_us or null, watts`):
  * **A. nvidia-smi:** `nvidia-smi --query-gpu=timestamp,power.draw.instant,power.draw.average
    --format=csv,nounits -lms 10` run as a subprocess, parsed line by line.
    Check field names first with `nvidia-smi --help-query-gpu`; older drivers only have `power.draw`.
  * **B. NVML polling:** `nvmlDeviceGetPowerUsage` (milliwatts) in a loop, plus
    `nvmlDeviceGetFieldValues` with `NVML_FI_DEV_POWER_INSTANT` and `NVML_FI_DEV_POWER_AVERAGE`
    if the driver supports them.
  * **C. NVML sample buffer:** `nvmlDeviceGetSamples(h, NVML_TOTAL_POWER_SAMPLES, last_ts)`
    called every ~100 ms, keeping `last_ts` so you don't re-read samples.
* `scripts/square_load.py`: a matmul load that runs for `on` ms and sleeps for `off` ms, logging
  each edge with `torch.cuda.synchronize()` and a timestamp. Periods to test: 20, 50, 100, 200, 1000 ms.
* A tiny analysis notebook or script: for each source, the histogram of intervals between
  **distinct** values, and the square-wave trace overlaid with the known on/off edges.

### 0.3 Dry run on the laptop

No GPU needed for the plumbing: make the sampler fail gracefully without NVML, feed the analysis a
fake trace, and check the output files and plots. Push to `v1`. On the box you only `git pull`.

### 0.4 Pick the provider (I'll help compare)

Pick the provider you'd rent the **8-GPU node** from in week 2, and a **1x H100 SXM** there.
* A **VM** (root on a virtual machine) is more likely to allow `nvidia-smi -pl`.
* A **container pod** (RunPod, Vast) usually blocks it. *Unmeasured: that's question 3.*
* Note the hourly price in RUNS.md before you start. Prices change; check on the day.

---

## Part 1: on the box (target 90 minutes)

Start a timer. Stop the instance at 2 h no matter what.

| Min | Step | Command |
|---|---|---|
| 0–10 | Clone, install | `git clone -b v1 https://github.com/aleksanderstevens191-sudo/Flatline && cd Flatline && pip install -e ".[dev]" tiktoken` |
| 10–15 | Record the host | `bash scripts/gpu_env.sh` |
| 15–20 | Power limit check | `bash scripts/gpu_env.sh --try-set-limit 500` (restores the old limit after). Note: allowed or "Insufficient permissions". |
| 20–30 | Idle sampling | `python -m flatline.sampler --out traces/idle --duration 120 --cpus 2,3,4,5` (GPU idle) |
| 30–55 | Square waves | Sampler in one terminal (`--out traces/square --cpus 2,3,4,5`), `square_load.py` at each period for 60 s in another. |
| 55–80 | nanoGPT | See below. |
| 80–90 | Save and stop | `tar czf` the `traces/` folder, copy it off (`scp` or upload), **stop the instance**, check it shows as stopped. |

### nanoGPT

```bash
git clone https://github.com/karpathy/nanoGPT && cd nanoGPT
pip install tiktoken
python data/shakespeare_char/prepare.py
# Add your step marker in train.py where each iteration ends (after the optimizer step), with a
# cuda synchronize first. Then run ~2000 iterations with your sampler running in another process:
python train.py config/train_shakespeare_char.py --max_iters=2000 --compile=False
```

`--compile=False` keeps the first minute from being a long compile with odd power. Run once with
compile on later if time allows, and note both in RUNS.md.

---

## Part 2: after (back home, $0)

1. Fill in the RUNS.md row with the real billed cost.
2. Move each claim in RUNS.md's "not measured yet" table to a measured value, or "could not test".
3. The plot: about 3 seconds of nanoGPT power from the best source, with step boundaries as
   vertical lines. That's the milestone X post; I'll draft it from the plot.
4. Add a DECISIONS.md entry: which source the sampler uses from now on, and why.

## What can go wrong

* **Power fields missing:** older drivers lack `power.draw.instant`. Record the driver; fall back to `power.draw`.
* **`nvmlDeviceGetSamples` returns NOT_FOUND:** the buffer is empty right after start; retry after a second.
* **Steps too short to see:** shakespeare_char steps on an H100 may be only tens of ms. If the trace
  looks flat, raise `batch_size` or `block_size` so each step is a few hundred ms. Record what you changed.
* **Forgot to stop the instance:** the only way this test costs $50 instead of $5. Set a calendar alarm.
