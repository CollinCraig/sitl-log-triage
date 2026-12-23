"""Score a predictions file against the labels of one split.

Usage: python3 -m triage.evaluate --split pilot --predictions reports/pilot/baseline.jsonl
                                  [--data data] [--out reports/pilot/baseline]

Writes <out>.metrics.json, <out>.metrics.md and <out>.failures.md, and prints the table.

Matching rule (fixed in EVAL-PLAN.md): a prediction is a hit for a true fault when the class
is the same and the predicted onset lies between PRE_S before the true onset and POST_S after
the true end. Each true fault takes at most one prediction (the one with the smallest onset
error); each prediction serves at most one fault. Every other prediction is a false alarm.
"""
import argparse
import json
import math
import statistics
import sys
from pathlib import Path

from . import schema
from .faults import CLASSES

REPO = Path(__file__).resolve().parent.parent
PRE_S = 2.0
POST_S = 5.0


def load_labels(labels_dir):
    labels = {}
    for path in sorted(Path(labels_dir).glob("*.json")):
        label = json.loads(path.read_text(encoding="utf-8"))
        labels[label["log_id"]] = label
    return labels


def load_splits(data, splits):
    """Labels of one split, or of several joined by commas ("test,test_ext" is the doubled test split).
    Returns (labels, [blind directories])."""
    labels, blind_dirs = {}, []
    for split in splits.split(","):
        part = load_labels(Path(data) / split / "labels")
        if not part and "," in splits:  # a score of the other parts must not pass for one of the joined split
            raise schema.SchemaError(f"no labels for {split!r}, one of the splits {splits!r}")
        if set(part) & set(labels):
            raise schema.SchemaError(f"log ids repeat across the splits {splits}")
        labels.update(part)
        blind_dirs.append(Path(data) / split / "blind")
    return labels, blind_dirs


def window(fault, log_end):
    end = fault["end_s"] if fault.get("end_s") is not None else log_end
    return fault["onset_s"] - PRE_S, end + POST_S


def match_log(faults, predictions, log_end=math.inf):
    """Return (hits, misses, false_alarms). hits: [(fault, prediction)]; misses: [(fault, other-class predictions
    inside its window)]; false_alarms: [prediction]."""
    free = list(predictions)
    hits, misses = [], []
    for fault in sorted(faults, key=lambda f: f["onset_s"]):
        low, high = window(fault, log_end)
        inside = [p for p in free if low <= p["onset_s"] <= high]
        same = [p for p in inside if p["fault_class"] == fault["fault_class"]]
        if same:
            best = min(same, key=lambda p: abs(p["onset_s"] - fault["onset_s"]))
            free.remove(best)
            hits.append((fault, best))
        else:
            misses.append((fault, inside))
    return hits, misses, free


def wilson(successes, total, z=1.96):
    """95 % Wilson score interval for a proportion. Returns (low, high) or (None, None)."""
    if total == 0:
        return None, None
    p = successes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return max(0.0, centre - half), min(1.0, centre + half)


def ratio(a, b):
    return None if b == 0 else a / b


def prf(tp, fp, fn):
    precision, recall = ratio(tp, tp + fp), ratio(tp, tp + fn)
    # F1 = 2TP / (2TP + FP + FN). It is 0 for a class with faults and no hit, and undefined only
    # for a class with no fault and no prediction.
    f1 = ratio(2 * tp, 2 * tp + fp + fn)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1,
            "recall_ci95": wilson(tp, tp + fn)}


def evaluate(labels, predictions):
    """labels: {log_id: label}. predictions: {log_id: prediction record}. Returns (metrics, cases)."""
    missing = sorted(set(labels) - set(predictions))
    unknown = sorted(set(predictions) - set(labels))
    if missing or unknown:
        raise schema.SchemaError(f"predictions do not cover the split: missing {missing}, unknown {unknown}")
    counts = {c: {"tp": 0, "fp": 0, "fn": 0} for c in CLASSES}
    confusion = {c: {} for c in CLASSES}
    onset_errors = {c: [] for c in CLASSES}
    cases = {"misses": [], "false_alarms": []}
    clean_logs = clean_flagged = faulted_logs = faulted_flagged = detected_any_class = 0
    clean_false_alarms = 0
    clean_flight_s = 0.0
    wall, tokens_in, tokens_out, usd = [], [], [], []
    for log_id, label in sorted(labels.items()):
        record = predictions[log_id]
        preds, faults = record["predictions"], label["faults"]
        flight = label.get("flight", {})
        log_end = flight.get("t_end_s", math.inf)
        hits, misses, false_alarms = match_log(faults, preds, log_end)
        for fault, pred in hits:
            counts[fault["fault_class"]]["tp"] += 1
            onset_errors[fault["fault_class"]].append(pred["onset_s"] - fault["onset_s"])
            confusion[fault["fault_class"]][fault["fault_class"]] = confusion[fault["fault_class"]].get(
                fault["fault_class"], 0) + 1
        for fault, inside in misses:
            counts[fault["fault_class"]]["fn"] += 1
            called = inside[0]["fault_class"] if inside else "nothing"
            confusion[fault["fault_class"]][called] = confusion[fault["fault_class"]].get(called, 0) + 1
            detected_any_class += bool(inside)
            cases["misses"].append({"log_id": log_id, "run_id": label["run_id"], "fault": fault,
                                    "predicted_in_window": inside})
        for pred in false_alarms:
            counts[pred["fault_class"]]["fp"] += 1
            cases["false_alarms"].append({"log_id": log_id, "run_id": label["run_id"], "prediction": pred,
                                          "log_is_clean": not faults, "true_faults": faults})
        if faults:
            faulted_logs += 1
            faulted_flagged += bool(preds)
        else:
            clean_logs += 1
            clean_flagged += bool(preds)
            clean_false_alarms += len(preds)
            clean_flight_s += max(0.0, flight.get("t_end_s", 0.0) - flight.get("t_arm_s", 0.0))
        cost = record["cost"]
        wall.append(cost["wall_s"])
        for bucket, key in ((tokens_in, "llm_input_tokens"), (tokens_out, "llm_output_tokens"), (usd, "llm_usd")):
            if cost.get(key) is not None:
                bucket.append(cost[key])

    per_class = {c: prf(**counts[c]) for c in CLASSES}
    total = {k: sum(counts[c][k] for c in CLASSES) for k in ("tp", "fp", "fn")}
    f1s = [m["f1"] for m in per_class.values() if m["f1"] is not None]
    all_errors = [e for errors in onset_errors.values() for e in errors]

    def onset_stats(errors):
        if not errors:
            return None
        return {"n": len(errors), "mean_signed_s": statistics.fmean(errors),
                "median_abs_s": statistics.median(abs(e) for e in errors), "max_abs_s": max(abs(e) for e in errors)}

    for c in CLASSES:
        per_class[c]["onset_error"] = onset_stats(onset_errors[c])
    n_faults = total["tp"] + total["fn"]
    metrics = {
        "matching": {"pre_s": PRE_S, "post_s": POST_S},
        "logs": {"total": len(labels), "clean": clean_logs, "faulted": faulted_logs},
        "per_class": per_class,
        "overall": {**prf(**total), "macro_f1": statistics.fmean(f1s) if f1s else None,
                    "onset_error": onset_stats(all_errors)},
        "detection_any_class": {
            "what": "true faults with any prediction inside their window, right class or not",
            "detected": total["tp"] + detected_any_class, "faults": n_faults,
            "rate": ratio(total["tp"] + detected_any_class, n_faults)},
        "clean_runs": {
            "logs": clean_logs, "logs_with_any_prediction": clean_flagged,
            "false_alarm_log_rate": ratio(clean_flagged, clean_logs),
            "false_alarm_log_rate_ci95": wilson(clean_flagged, clean_logs),
            "false_alarms": clean_false_alarms,
            "false_alarms_per_flight_minute": ratio(clean_false_alarms * 60.0, clean_flight_s)},
        "faulted_runs": {"logs": faulted_logs, "logs_with_any_prediction": faulted_flagged},
        "confusion": confusion,
        "cost": {
            "wall_s_per_log_mean": statistics.fmean(wall) if wall else None,
            "wall_s_per_log_max": max(wall) if wall else None,
            "llm_input_tokens_total": sum(tokens_in) if tokens_in else None,
            "llm_output_tokens_total": sum(tokens_out) if tokens_out else None,
            "llm_usd_total": sum(usd) if usd else None,
            "llm_usd_per_log": sum(usd) / len(labels) if usd else None},
    }
    return metrics, cases


def fmt(value, digits=2):
    if value is None:
        return "n/a"
    if isinstance(value, (tuple, list)):
        return "n/a" if value[0] is None else f"{value[0]:.2f}-{value[1]:.2f}"
    return f"{value:.{digits}f}"


def metrics_markdown(metrics, title):
    lines = [f"# {title}", "",
             f"Logs: {metrics['logs']['total']} ({metrics['logs']['clean']} clean, {metrics['logs']['faulted']} with "
             f"one fault). A hit needs the right class and an onset from {PRE_S:g} s before the true onset to "
             f"{POST_S:g} s after the true end.", "",
             "| Fault class | Faults | Hits | Misses | False alarms | Precision | Recall | Recall 95 % CI | F1 | "
             "Median onset error (s) |", "|---|---|---|---|---|---|---|---|---|---|"]
    rows = list(metrics["per_class"].items()) + [("**all classes**", metrics["overall"])]
    for name, m in rows:
        onset = m.get("onset_error")
        lines.append(f"| {name} | {m['tp'] + m['fn']} | {m['tp']} | {m['fn']} | {m['fp']} | {fmt(m['precision'])} | "
                     f"{fmt(m['recall'])} | {fmt(m['recall_ci95'])} | {fmt(m['f1'])} | "
                     f"{fmt(onset and onset['median_abs_s'])} |")
    clean, cost, det = metrics["clean_runs"], metrics["cost"], metrics["detection_any_class"]
    lines += ["",
              f"- Macro F1 (mean of the per-class F1 values): {fmt(metrics['overall']['macro_f1'])}",
              f"- Faults flagged inside their window with any class: {det['detected']} of {det['faults']}",
              f"- Clean runs with at least one prediction: {clean['logs_with_any_prediction']} of {clean['logs']} "
              f"({clean['false_alarms']} false alarms, {fmt(clean['false_alarms_per_flight_minute'])} per flight minute)",
              f"- Cost per log: {fmt(cost['wall_s_per_log_mean'])} s wall time (max {fmt(cost['wall_s_per_log_max'])} s); "
              f"LLM cost: {fmt(cost['llm_usd_per_log'], 4)} USD per log, "
              f"{cost['llm_input_tokens_total'] if cost['llm_input_tokens_total'] is not None else 'n/a'} input and "
              f"{cost['llm_output_tokens_total'] if cost['llm_output_tokens_total'] is not None else 'n/a'} output tokens",
              "", "Confusion (true class: what was predicted inside the fault window):", ""]
    for name, row in metrics["confusion"].items():
        if row:
            lines.append(f"- {name}: " + ", ".join(f"{k} x{v}" for k, v in sorted(row.items())))
    return "\n".join(lines) + "\n"


def failures_markdown(cases, blind_dir, title, limit=12):
    """Worst misses (most severe first) and false alarms (clean runs first), each with a log excerpt."""
    from . import logread  # imported here so the scoring maths has no pymavlink dependency
    logs = {}

    blind_dirs = blind_dir if isinstance(blind_dir, (list, tuple)) else [blind_dir]

    def excerpt(log_id, start, end):
        paths = [Path(d) / f"{log_id}.BIN" for d in blind_dirs if (Path(d) / f"{log_id}.BIN").exists()]
        if not paths:
            return "(log file not found)"
        path = paths[0]
        if log_id not in logs:
            logs[log_id] = logread.load(path)
        last = logs[log_id].span()[1]
        if start > last:  # nothing to show, and beyond 2**53 s a row for each second would never end
            return f"(the log ends at {last:.1f} s)"
        return logread.excerpt(logs[log_id], math.floor(start), math.ceil(end))

    misses = sorted(cases["misses"], key=lambda c: (-c["fault"]["severity"], c["log_id"]))
    alarms = sorted(cases["false_alarms"], key=lambda c: (not c["log_is_clean"], c["log_id"], c["prediction"]["onset_s"]))
    lines = [f"# {title}", "", f"{len(misses)} missed faults, {len(alarms)} false alarms. "
             f"This report shows at most {limit} of each. It contains ground truth: do not show it to a triage tool.", "",
             "## Missed faults (most severe first)", ""]
    for case in misses[:limit]:
        fault = case["fault"]
        end = fault["end_s"] if fault["end_s"] is not None else fault["onset_s"] + 10
        called = ", ".join(f"{p['fault_class']} at {p['onset_s']:.1f} s" for p in case["predicted_in_window"]) or "nothing"
        lines += [f"### {case['log_id']} ({case['run_id']}): missed {fault['fault_class']}/{fault['variant']} "
                  f"severity {fault['severity']}", "",
                  f"True fault from {fault['onset_s']:.1f} s to {end:.1f} s. Parameters: `{json.dumps(fault['params'])}`. "
                  f"The tool said in this window: {called}.", "", "```",
                  excerpt(case["log_id"], fault["onset_s"] - 4, min(end, fault["onset_s"] + 12) + 3), "```", ""]
    lines += ["## False alarms (clean runs first)", ""]
    for case in alarms[:limit]:
        pred = case["prediction"]
        truth = "; ".join(f"{f['fault_class']} from {f['onset_s']:.1f} s to {f['end_s'] or float('nan'):.1f} s"
                          for f in case["true_faults"]) or "none (clean run)"
        lines += [f"### {case['log_id']} ({case['run_id']}): false {pred['fault_class']} at {pred['onset_s']:.1f} s", "",
                  f"True faults in this log: {truth}. Tool evidence: {pred.get('evidence') or 'none given'}.", "", "```",
                  excerpt(case["log_id"], pred["onset_s"] - 4, pred["onset_s"] + 6), "```", ""]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", required=True, help="one split, or several joined by commas")
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--data", type=Path, default=REPO / "data")
    parser.add_argument("--out", type=Path, help="output path prefix (default: the predictions path without suffix)")
    args = parser.parse_args(argv)
    labels, blind_dirs = load_splits(args.data, args.split)
    if not labels:
        print(f"no labels for {args.split} in {args.data}", file=sys.stderr)
        return 2
    predictions = schema.read_predictions(args.predictions)
    metrics, cases = evaluate(labels, predictions)
    tool = next(iter(predictions.values()))["tool"]
    out = args.out or args.predictions.with_suffix("")
    table = metrics_markdown(metrics, f"{tool} on the {args.split} split ({len(labels)} logs)")
    Path(f"{out}.metrics.json").write_text(json.dumps({"metrics": metrics, "cases": cases}, indent=1) + "\n",
                                           encoding="utf-8")
    Path(f"{out}.metrics.md").write_text(table, encoding="utf-8")
    Path(f"{out}.failures.md").write_text(
        failures_markdown(cases, blind_dirs, f"Failure cases: {tool} on the {args.split} split"), encoding="utf-8",
        errors="backslashreplace")  # a tool's evidence may hold an unpaired surrogate, which UTF-8 cannot encode
    print(table)
    return 0


if __name__ == "__main__":
    sys.exit(main())
