# Data

`nlr_llama2_70b_lora_16node_5hz.csv` is derived from:

> Vercellino, R., Willard, J., Campos, G., da Silva Pereira, W., Hull, O., Selensky, M., & Mueller, J. (2026).
> *Dataset of Generative AI Workload Power Profiles* [Data set]. National Laboratory of the Rockies (formerly NREL).
> https://data.nlr.gov/submissions/312 — licensed CC BY 4.0.
> Associated paper: Vercellino et al., "Measurement of Generative AI Workload Power Profiles for Whole-Facility
> Data Center Infrastructure Planning," arXiv:2604.07345 (2026).

Derivation: raw NVML power logs for slurm job 10742842 (Llama-2-70B LoRA fine-tune, 16 nodes x 4 H100) were
interpolated onto a common 5 Hz grid; gpu-0..3 power was summed across all 16 nodes and divided by 64 to give
mean per-GPU power. Per-node series had a mean pairwise correlation of 1.00 during training.
