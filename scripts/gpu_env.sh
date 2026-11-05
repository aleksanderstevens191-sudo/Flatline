#!/usr/bin/env bash
# Records what this GPU host is and what it lets us do. Setup tooling, not core logic.
# Usage: bash scripts/gpu_env.sh [--try-set-limit WATTS]   (writes traces/<host>-<time>/env.txt)
set -u
out="traces/$(hostname)-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$out"
log="$out/env.txt"
run() { echo "\$ $*" | tee -a "$log"; "$@" 2>&1 | tee -a "$log"; echo | tee -a "$log"; }

run date -u
run uname -a
run nvidia-smi
run nvidia-smi --query-gpu=name,pci.bus_id,driver_version,vbios_version,power.limit,power.default_limit,power.min_limit,power.max_limit,persistence_mode --format=csv
run nvidia-smi -q -d POWER
# Which power fields this driver exposes (power.draw.instant / power.draw.average appear on newer drivers)
nvidia-smi --help-query-gpu | grep -i -A1 "power.draw" | tee -a "$log"
run python -c "import pynvml as n; n.nvmlInit(); print('NVML', n.nvmlSystemGetNVMLVersion(), 'driver', n.nvmlSystemGetDriverVersion())"
run python -c "import torch; print('torch', torch.__version__, 'cuda', torch.version.cuda, torch.cuda.get_device_name(0))"
run id
# Are we in a container? (power-limit changes usually need the host)
run bash -c 'cat /proc/1/cgroup | head -5; ls /.dockerenv 2>/dev/null && echo "in docker"'

if [[ "${1:-}" == "--try-set-limit" && -n "${2:-}" ]]; then
  old=$(nvidia-smi --query-gpu=power.limit --format=csv,noheader,nounits -i 0 | tr -d ' ')
  echo "Trying power limit ${2} W on GPU 0 (was ${old} W)" | tee -a "$log"
  run nvidia-smi -i 0 -pl "$2"
  run nvidia-smi --query-gpu=power.limit --format=csv -i 0
  echo "Restoring ${old} W" | tee -a "$log"
  run nvidia-smi -i 0 -pl "$old"
fi
echo "Wrote $log"
