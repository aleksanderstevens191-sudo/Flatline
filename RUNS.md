# Runs

Every GPU session, including failed ones. Cost is what the provider billed, not an estimate.

| # | Date | Provider / GPU | Driver | Hours | Cost | What ran | Result | Data |
|---|---|---|---|---|---|---|---|---|
| — | | | | | | | | |

Running total: **$0 of ~$300.**

## Claims we have not measured yet

Each one moves to a run above once we test it, with the number we actually got.

| Claim | Source | Status | Tested in |
|---|---|---|---|
| nvidia-smi refreshes power about every 100 ms | commonly repeated, no primary source yet | unmeasured | run 1 |
| H100 power readings are averaged over 25 ms windows | commonly repeated, no primary source yet | unmeasured | run 1 |
| NVML's sample buffer gives finer spacing than polling | NVML docs (`nvmlDeviceGetSamples`) | unmeasured | run 1 |
| We can set power limits on a rented GPU | depends on provider; likely no in containers | unmeasured | run 1 |
| Training power can drop 70% for 100 ms | Musk on a Tesla earnings call, Aug 2026 (need the transcript and timestamp) | unverified quote | week 2 |
| Most swing energy is at 0.2–3 Hz | arXiv 2508.14318 | published, not reproduced | week 2 |
| CUDA-event step markers don't change step time or power | our assumption (DECISIONS 2026-11-06) | unmeasured | run 1 |
| The sampler process doesn't slow training | our assumption (DECISIONS 2026-11-06) | unmeasured | run 1 |
| A filler-work smoother costs under 3% slowdown | arXiv 2605.24461 (Meta) | published, not reproduced | week 3+ |
