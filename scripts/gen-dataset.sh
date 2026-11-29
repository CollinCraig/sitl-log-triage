#!/usr/bin/env bash
# Generate one split of the dataset in WSL. Usage: scripts/gen-dataset.sh SPLIT [generate options]
# On StarkPC run it through the job gate (see README).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
split="${1:?usage: gen-dataset.sh SPLIT [options]}"; shift
exec python3 -m triage.generate --split "$split" --speedup "${SITL_TRIAGE_SPEEDUP:-4}" "$@"
