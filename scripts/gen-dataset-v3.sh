#!/usr/bin/env bash
# Generate one split of the version 3 dataset in WSL, inside a private network namespace.
# Usage: scripts/gen-dataset-v3.sh SPLIT [generate options]
# The manifest is the current version 3 one: a calibration round (pilot only) or the frozen manifest.
# The generator refuses to run when that manifest or triage/ is not committed.
# On StarkPC run it through the job gate (see README).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
split="${1:?usage: gen-dataset-v3.sh SPLIT [options]}"; shift
exec scripts/netns-run.sh python3 -m triage.generate --manifest v3 --split "$split" \
  --speedup "${SITL_TRIAGE_SPEEDUP:-4}" "$@"
