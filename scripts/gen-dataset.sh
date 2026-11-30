#!/usr/bin/env bash
# Generate one split of the dataset in WSL. Usage: scripts/gen-dataset.sh SPLIT [generate options]
# See README.md for the full reproduction steps.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
split="${1:?usage: gen-dataset.sh SPLIT [options]}"; shift
exec python3 -m triage.generate --split "$split" --speedup "${SITL_TRIAGE_SPEEDUP:-4}" "$@"
