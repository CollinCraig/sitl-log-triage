"""Rescore archived release-1 predictions, including its exact novelty subset."""
from pathlib import Path

from . import evaluate, holdout, manifest_v3, schema

ROOT = Path(__file__).resolve().parents[1]


def cell(fault):
    return fault["class"], fault["variant"], fault["severity"]


def overlap_summary():
    splits = manifest_v3.load(manifest_v3.path())["splits"]
    def faults(runs):
        return [r["fault"] for r in runs if r["fault"]]

    def params(f):
        return tuple(sorted(f["params"].items()))

    dev = faults(splits["pilot"] + splits["dev"])
    old = faults(splits["test"])
    cells = {cell(f) for f in dev}
    maps = {params(f) for f in dev}
    archive = faults(holdout.development())
    archive_maps = {params(f) for f in archive}
    variants = {(f["class"], f["variant"]) for f in archive}
    new = faults(holdout.build()["splits"]["holdout"])
    pairs = [(f["class"], f["variant"]) for f in new]
    return (f"Release 1 repeated {sum(cell(f) in cells for f in old)}/{len(old)} (class, variant, severity) cells "
            f"and {sum(params(f) in maps for f in old)}/{len(old)} exact parameter maps from pilot and dev. "
            f"Release 2 repeated {sum(params(f) in archive_maps for f in new)}/{len(new)} exact parameter maps "
            "across all archived pilot, dev, test and test_ext splits. "
            f"It reused {len(set(pairs) & variants)}/{len(set(pairs))} (class, variant) pairs "
            f"on {sum(pair in variants for pair in pairs)}/{len(new)} flights. Its {len({params(f) for f in new})} "
            "distinct maps include one RC switch setting used on four flights.")


def report():
    splits = manifest_v3.load(manifest_v3.path())["splits"]
    seen = {cell(r["fault"]) for s in ("pilot", "dev") for r in splits[s] if r["fault"]}
    novel = {r["run_id"] for r in splits["test"] if r["fault"] and cell(r["fault"]) not in seen}
    base = ROOT / "published/v3/test"
    labels = evaluate.load_labels(base / "labels")
    parts = {
        "All flights": labels,
        "Unseen faults only": {k: v for k, v in labels.items() if v["run_id"] in novel},
        "Repeated faults only": {k: v for k, v in labels.items() if v["faults"] and v["run_id"] not in novel},
    }
    lines = ["# Release 1 overlap audit", "", overlap_summary(), "",
             "The reference set is the union of pilot and dev in manifest/v3.json. A cell is the "
             "tuple (class, variant, severity). The subsets exclude clean flights. Macro F1 uses "
             "the original scorer, which omits a class when TP + FP + FN is zero. The number "
             "of defined classes is shown for each row.", "",
             "| Population | System | Flights | TP | FP | FN | Macro F1 | Defined classes | Clean FP |",
             "|---|---|---:|---:|---:|---:|---:|---:|---|"]
    for name, part in parts.items():
        for path in sorted((base / "predictions").glob("*.jsonl")):
            predictions = schema.read_predictions(path)
            m, _ = evaluate.evaluate(part, {k: predictions[k] for k in part})
            o, c = m["overall"], m["clean_runs"]
            n = sum(x["f1"] is not None for x in m["per_class"].values())
            clean = f"{c['logs_with_any_prediction']}/{c['logs']}" if c["logs"] else "n/a"
            lines.append(f"| {name} | {path.stem} | {len(part)} | {o['tp']} | {o['fp']} | "
                         f"{o['fn']} | {o['macro_f1']:.4f} | {n} | {clean} |")
    lines += ["", "## Unseen test faults", "", "| Run | Blind ID | Class | Variant | Severity |",
              "|---|---|---|---|---:|"]
    for k, v in sorted(parts["Unseen faults only"].items(), key=lambda item: item[1]["run_id"]):
        f = v["faults"][0]
        lines.append(f"| {v['run_id']} | {k} | {f['fault_class']} | {f['variant']} | {f['severity']} |")
    return "\n".join(lines)


if __name__ == "__main__":
    print(report())
