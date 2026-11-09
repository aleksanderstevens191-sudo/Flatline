# Reproducible environment for local work and for GPU hosts that let you run Docker (VMs).
# On container-based rentals (RunPod, Vast) you are already inside a container: pick a PyTorch
# image there and run `pip install -e .` instead.
FROM pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime

RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /work/baseload
COPY pyproject.toml README.md ./
COPY baseload ./baseload
RUN pip install --no-cache-dir -e ".[dev]" tiktoken
COPY . .
CMD ["bash"]
