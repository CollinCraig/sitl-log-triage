"""Collect complete per-flight model outputs in the JSONL format used by the scorer."""
import argparse
import json
from pathlib import Path

from . import evaluate, schema
from .model_eval import MODELS


def collect(split, runs, out):
    labels = evaluate.load_labels(split / "labels")
    if not labels:
        raise ValueError("empty split")
    inventory = json.loads((split / "inventory.json").read_bytes())
    if set(inventory) != set(labels):
        raise ValueError("inventory and labels differ")
    files = {}
    for vendor, model in MODELS.items():
        paths = sorted((runs / vendor).glob("*.json"))
        if {p.stem for p in paths} != set(labels):
            raise ValueError(f"{vendor} does not cover the full split")
        lines = []
        for p in paths:
            rec = schema.validate(json.loads(p.read_bytes()))
            if (rec["log_id"], rec["tool"], rec["tool_version"]) != (p.stem, vendor, model):
                raise ValueError(f"unexpected system or log ID in {p}")
            row = inventory[p.stem]
            # The original sessions predate the public binary's additional redactions.
            allowed_bins = {row["bin_sha256"], row.get("evaluated_bin_sha256", row["bin_sha256"])}
            if rec["input_sha256"] != row["input_sha256"] or rec["bin_sha256"] not in allowed_bins:
                raise ValueError(f"input digest mismatch in {p}")
            lines.append(json.dumps(rec))
        files[f"{vendor}.jsonl"] = "\n".join(lines) + "\n"
    out.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        target = out / name
        if target.exists() and target.read_text(encoding="utf-8") != content:
            raise FileExistsError(f"refusing to replace different predictions in {target}")
    for name, content in files.items():
        target = out / name
        if not target.exists():
            tmp = target.with_suffix(".tmp")
            tmp.write_text(content, encoding="utf-8")
            tmp.replace(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", type=Path)
    parser.add_argument("runs", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    collect(args.split, args.runs, args.out)
