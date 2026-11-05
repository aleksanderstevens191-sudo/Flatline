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
