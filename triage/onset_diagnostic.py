"""Does the onset requirement decide anything on a split? A diagnostic beside the frozen scorer.

Usage: python3 -m triage.onset_diagnostic [--split published/v4/holdout] [--strict-post 2.0] [--json]

The frozen rule (evaluate.py) accepts a predicted onset from PRE_S before the true onset to POST_S
after the true end. When every fault of a split starts in a narrow band after arming, one constant
"arm time plus c seconds" can fall inside every one of those windows. A hit then shows the right
class for the flight. It does not show that the event was located in time.

This module measures that. It changes no published score and no frozen file. It reports:

1. Constant onset. The single offset after arming that falls inside the most scoring windows,
   and what it scores when it is given the true class (right class, no timing skill at all).
2. Strict window. Every system scored again with a window that closes STRICT_POST_S after the
   true onset, not POST_S after the true end, next to the same constant baseline.

Reading the result: if the constant covers every fault under the frozen window, that window
cannot tell a system that finds the onset from one that only names the class. If the systems
keep their hits under the strict window and the constant does not, the systems did locate the
events, and the strict window is the evidence for it.

The strict window keeps the frozen PRE_S. Only the far edge moves. The scoring itself is
evaluate.evaluate, unchanged, run on copies of the labels whose window closes earlier.
"""
import argparse
import copy
import json
import math
import sys
from pathlib import Path

from . import evaluate, schema

REPO = Path(__file__).resolve().parent.parent
STRICT_POST_S = 2.0  # the strict window closes this long after the true onset
TOOL = "constant-onset-oracle"


def _validate_post(seconds):
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("seconds after onset must be finite and non-negative")


def strict_labels(labels, post_onset_s=STRICT_POST_S):
    """Copies of the labels whose scoring window is [onset - PRE_S, onset + post_onset_s].

    evaluate.window() ends POST_S after end_s, so end_s is moved to onset + post_onset_s - POST_S.
    The originals are not changed.
    """
    _validate_post(post_onset_s)
    strict = copy.deepcopy(labels)
    for label in strict.values():
        for fault in label["faults"]:
            fault["end_s"] = fault["onset_s"] + post_onset_s - evaluate.POST_S
    return strict


def windows_after_arm(labels):
    """The scoring window of every fault as (low, high) in seconds after its own flight armed."""
    spans = []
    for log_id, label in sorted(labels.items()):
        flight = label.get("flight", {})
        if label["faults"] and not isinstance(flight.get("t_arm_s"), (int, float)):
            raise schema.SchemaError(f"label {log_id} has no flight.t_arm_s")
        for fault in label["faults"]:
            low, high = evaluate.window(fault, flight.get("t_end_s", float("inf")))
            spans.append((low - flight["t_arm_s"], high - flight["t_arm_s"]))
    return spans


def best_constant(labels):
    """The offset after arming that lies inside the most scoring windows.

    Returns {"faults", "covered", "low_s", "high_s", "offset_s"}. low_s to high_s is the earliest
    range of offsets with that coverage and offset_s is its middle. With no faults, covered is 0
    and the three offsets are None.
    """
    spans = windows_after_arm(labels)
    # Windows are closed at both ends, so at equal times an opening edge counts before a closing one.
    edges = sorted([(low, 0) for low, _ in spans] + [(high, 1) for _, high in spans])
    open_now = covered = 0
    low_s = high_s = None
    for index, (time_s, closes) in enumerate(edges):
        if closes:
            open_now -= 1
            continue
        open_now += 1
        if open_now > covered:
            covered, low_s, high_s = open_now, time_s, edges[index + 1][0]
    offset = None if low_s is None else (low_s + high_s) / 2
    return {"faults": len(spans), "covered": covered, "low_s": low_s, "high_s": high_s, "offset_s": offset}


def constant_predictions(labels, offset_s):
    """Prediction records for a tool that knows every true class and always answers arm time + offset_s."""
    records = {}
    for log_id, label in labels.items():
        arm = label.get("flight", {}).get("t_arm_s")
        predictions = [{"fault_class": fault["fault_class"], "onset_s": arm + offset_s} for fault in label["faults"]]
        records[log_id] = schema.validate({
            "schema": schema.PREDICTION_SCHEMA, "log_id": log_id, "tool": TOOL, "predictions": predictions,
            "cost": {"wall_s": 0.0, "llm_input_tokens": None, "llm_output_tokens": None, "llm_usd": None}})
    return records


def _score(labels, predictions):
    overall = evaluate.evaluate(labels, predictions)[0]["overall"]
    return {"hits": overall["tp"], "misses": overall["fn"], "false_reports": overall["fp"],
            "macro_f1": overall["macro_f1"]}


def _constant(labels):
    best = best_constant(labels)
    if best["offset_s"] is not None:
        best.update(_score(labels, constant_predictions(labels, best["offset_s"])))
    return best


def diagnose(labels, systems, strict_post_s=STRICT_POST_S):
    """labels: {log_id: label}. systems: {name: {log_id: prediction record}}. Returns the diagnostic as a dict."""
    strict = strict_labels(labels, strict_post_s)
    result = {
        "frozen_window": {"pre_s": evaluate.PRE_S, "post_end_s": evaluate.POST_S},
        "strict_window": {"pre_s": evaluate.PRE_S, "post_onset_s": strict_post_s},
        "faults": sum(len(label["faults"]) for label in labels.values()),
        "constant_onset": {"frozen": _constant(labels), "strict": _constant(strict)},
        "systems": {},
    }
    for name, predictions in systems.items():
        frozen = evaluate.evaluate(labels, predictions)[0]["overall"]
        errors = frozen["onset_error"]
        result["systems"][name] = {
            "frozen": _score(labels, predictions), "strict": _score(strict, predictions),
            "median_abs_onset_error_s": errors and errors["median_abs_s"],
            "max_abs_onset_error_s": errors and errors["max_abs_s"]}
    frozen_constant = result["constant_onset"]["frozen"]
    result["frozen_window_requires_timing"] = frozen_constant["covered"] < frozen_constant["faults"]
    return result


def load(split):
    """Labels and every predictions file of one published split directory."""
    split = Path(split)
    labels = evaluate.load_labels(split / "labels")
    systems = {path.stem: schema.read_predictions(path) for path in sorted((split / "predictions").glob("*.jsonl"))}
    return labels, systems


def _f1(value):
    return "n/a" if value is None else f"{value:.3f}"


def markdown(result, title):
    frozen, strict = result["frozen_window"], result["strict_window"]
    n = result["faults"]
    lines = [f"# {title}", "",
             f"{n} faults. Frozen window: {frozen['pre_s']:g} s before the true onset to {frozen['post_end_s']:g} s "
             f"after the true end. Strict window: {strict['pre_s']:g} s before the true onset to "
             f"{strict['post_onset_s']:g} s after it. This is a diagnostic. It replaces no published score.", "",
             "| System | Hits, frozen window | Macro F1, frozen | Hits, strict window | Macro F1, strict | "
             "Median onset error (s) | Largest onset error (s) |", "|---|---:|---:|---:|---:|---:|---:|"]
    for name, row in result["systems"].items():
        lines.append(f"| {name} | {row['frozen']['hits']} | {_f1(row['frozen']['macro_f1'])} | {row['strict']['hits']} | "
                     f"{_f1(row['strict']['macro_f1'])} | {evaluate.fmt(row['median_abs_onset_error_s'])} | "
                     f"{evaluate.fmt(row['max_abs_onset_error_s'])} |")
    constant = result["constant_onset"]
    if constant["frozen"]["offset_s"] is not None:
        lines.append(f"| true class at one constant onset | {constant['frozen']['hits']} | "
                     f"{_f1(constant['frozen']['macro_f1'])} | {constant['strict']['hits']} | "
                     f"{_f1(constant['strict']['macro_f1'])} | n/a | n/a |")
        lines.append("")
        for name, row in (("frozen", constant["frozen"]), ("strict", constant["strict"])):
            lines.append(f"- Best constant under the {name} window: arm time + {row['offset_s']:.3f} s (any value from "
                         f"{row['low_s']:.3f} to {row['high_s']:.3f} s) falls inside {row['covered']} of {row['faults']} "
                         "windows.")
        verdict = ("One constant does not reach every frozen window, so a hit under the frozen window needs some timing."
                   if result["frozen_window_requires_timing"] else
                   "One constant reaches every frozen window. On this split a hit under the frozen window shows the "
                   "right class for the flight, not a located onset. The strict columns are the timing evidence.")
        lines.append(f"- {verdict}")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", type=Path, default=REPO / "published/v4/holdout",
                        help="a split directory with labels/ and predictions/ (default: the release 2 holdout)")
    parser.add_argument("--strict-post", type=float, default=STRICT_POST_S,
                        help="seconds after the true onset at which the strict window closes")
    parser.add_argument("--json", action="store_true", help="print the diagnostic as one JSON object")
    args = parser.parse_args(argv)
    try:
        _validate_post(args.strict_post)
    except ValueError as exc:
        parser.error(f"--strict-post: {exc}")
    labels, systems = load(args.split)
    if not labels:
        print(f"no labels in {args.split}", file=sys.stderr)
        return 2
    result = diagnose(labels, systems, args.strict_post)
    if args.json:
        print(json.dumps(result, indent=1))
    else:
        print(markdown(result, f"Onset diagnostic for {args.split.name} ({len(labels)} logs)"), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
