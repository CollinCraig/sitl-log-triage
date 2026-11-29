#!/usr/bin/env bash
# Run a reference tool on one split and score it.
# Usage: scripts/run-eval.sh SPLIT [baseline|selfreport] [TAG]
# TAG names a version 3 data root (v3-cal1, v3, ...): logs in data/TAG/SPLIT, reports in reports/TAG/SPLIT.
# Without TAG the version 2 data in data/SPLIT is used.
# The tool reads only the blind directory. Only the scoring step reads the labels.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
split="${1:?usage: run-eval.sh SPLIT [baseline|selfreport] [TAG]}"
tool="${2:-baseline}"
tag="${3:-}"
case "$tool" in baseline|selfreport) ;; *) echo "unknown tool: $tool" >&2; exit 2 ;; esac
data="data${tag:+/$tag}"
out="reports${tag:+/$tag}/$split"
mkdir -p "$out"
python3 -m "triage.$tool" "$data/$split/blind" --out "$out/$tool.jsonl"
python3 -m triage.evaluate --split "$split" --data "$data" --predictions "$out/$tool.jsonl"
