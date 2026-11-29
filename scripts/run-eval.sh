#!/usr/bin/env bash
# Run a reference tool on one split and score it. Usage: scripts/run-eval.sh SPLIT [baseline|selfreport]
# The tool reads only data/SPLIT/blind. Only the scoring step reads data/SPLIT/labels.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
split="${1:?usage: run-eval.sh SPLIT [baseline|selfreport]}"
tool="${2:-baseline}"
case "$tool" in baseline|selfreport) ;; *) echo "unknown tool: $tool" >&2; exit 2 ;; esac
mkdir -p "reports/$split"
python3 -m "triage.$tool" "data/$split/blind" --out "reports/$split/$tool.jsonl"
python3 -m triage.evaluate --split "$split" --predictions "reports/$split/$tool.jsonl"
