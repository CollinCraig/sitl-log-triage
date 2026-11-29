#!/usr/bin/env bash
# Run the rule-based baseline on one split and score it. Usage: scripts/run-eval.sh SPLIT
# The baseline reads only data/SPLIT/blind. Only the scoring step reads data/SPLIT/labels.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
split="${1:?usage: run-eval.sh SPLIT}"
mkdir -p "reports/$split"
python3 -m triage.baseline "data/$split/blind" --out "reports/$split/baseline.jsonl"
python3 -m triage.evaluate --split "$split" --predictions "reports/$split/baseline.jsonl"
