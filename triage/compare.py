"""Compare two tools on the same split with a paired bootstrap over logs.

Usage: python3 -m triage.compare --split test --baseline A.jsonl --candidate B.jsonl [--data data]

Prints the macro F1 of each tool, the difference (candidate minus baseline) and its 95 % interval,
then the four conditions of EVAL-PLAN.md.
"""
import argparse
import json
import random
import sys
from pathlib import Path

from . import evaluate, schema

REPO = Path(__file__).resolve().parent.parent
ROUNDING = 1e-9  # a difference that equals a registered limit must not fail it by float rounding (0.9 - 0.8 < 0.1)


def macro_f1(labels, predictions, log_ids):
    """Macro F1 over a list of log ids (with repeats, as a bootstrap sample has)."""
    sample_labels, sample_predictions = {}, {}
    for index, log_id in enumerate(log_ids):
        key = f"{index}:{log_id}"
        sample_labels[key] = {**labels[log_id], "log_id": key}
        sample_predictions[key] = predictions[log_id]
    metrics, _ = evaluate.evaluate(sample_labels, sample_predictions)
    return metrics["overall"]["macro_f1"] or 0.0, metrics


def compare(labels, baseline, candidate, resamples=10_000, seed=1):
    for predictions in (baseline, candidate):
        evaluate.evaluate(labels, predictions)  # refuses missing and unknown log ids, which the samples below hide
    ids = sorted(labels)
    base_f1, base = macro_f1(labels, baseline, ids)
    cand_f1, cand = macro_f1(labels, candidate, ids)
    rng = random.Random(seed)
    differences = []
    for _ in range(resamples):
        sample = [rng.choice(ids) for _ in ids]
        differences.append(macro_f1(labels, candidate, sample)[0] - macro_f1(labels, baseline, sample)[0])
    differences.sort()
    low, high = differences[int(0.025 * resamples)], differences[min(resamples - 1, int(0.975 * resamples))]

    def onset(metrics):
        stats = metrics["overall"]["onset_error"]
        return None if stats is None else stats["median_abs_s"]

    base_clean = base["clean_runs"]["logs_with_any_prediction"]
    cand_clean = cand["clean_runs"]["logs_with_any_prediction"]
    conditions = {
        "macro_f1_higher_by_0.10_and_interval_excludes_zero": cand_f1 - base_f1 >= 0.10 - ROUNDING and low > 0,
        "clean_runs_flagged_not_higher": cand_clean <= base_clean,
        "median_onset_error_at_most_2s_worse": (
            onset(cand) is not None and (onset(base) is None or onset(cand) <= onset(base) + 2.0 + ROUNDING)),
    }
    return {
        "logs": len(ids), "resamples": resamples,
        "baseline": {"macro_f1": base_f1, "clean_runs_flagged": base_clean, "median_abs_onset_error_s": onset(base),
                     "cost": base["cost"]},
        "candidate": {"macro_f1": cand_f1, "clean_runs_flagged": cand_clean, "median_abs_onset_error_s": onset(cand),
                      "cost": cand["cost"]},
        "macro_f1_difference": cand_f1 - base_f1, "difference_ci95": [low, high],
        "conditions": conditions, "candidate_beats_baseline": all(conditions.values()),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", required=True, help="one split, or several joined by commas")
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--data", type=Path, default=REPO / "data")
    parser.add_argument("--resamples", type=int, default=10_000)
    args = parser.parse_args(argv)
    labels, _ = evaluate.load_splits(args.data, args.split)
    result = compare(labels, schema.read_predictions(args.baseline), schema.read_predictions(args.candidate),
                     resamples=args.resamples)
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
