"""Verify simulated flights against the registered settings and archive their blinded logs."""
import argparse
import hashlib
import json
import math
import shutil
import tempfile
from pathlib import Path

from . import baseline, dflog, generate, holdout, logread, schema, telemetry_packet


def check_flight(run, label, raw):
    flight = label["flight"]
    if flight["outcome"] != "landed" or flight["t_arm_s"] >= flight["t_end_s"]:
        raise ValueError("incomplete flight")
    regenerated = generate.make_label(run, raw, flight, label["provenance"], label["log_id"])
    if any(label[k] != v for k, v in regenerated.items()):
        raise ValueError("label differs from raw telemetry or plan")
    settings = run["fault"]
    planned = settings["params"] if settings else {}
    # Reconstruct changes from the pre-arm values in the binary. SITL can log
    # duplicate acknowledgements and unchanged sibling parameters.
    previous, before_arm, transitions = {}, {}, {}
    for _, _, t, name, value in dflog.parm_records(raw):
        if not name.startswith("SIM_"):
            continue
        if t <= flight["t_arm_s"]:
            before_arm[name] = value
        elif previous.get(name) != value:
            if name not in planned:
                raise ValueError(f"unexpected post-arm parameter change: {name}")
            transitions.setdefault(name, []).append(value)
        previous[name] = value
    for name, target in planned.items():
        if name not in before_arm or not math.isclose(before_arm[name], flight["restore"][name], rel_tol=1e-5):
            raise ValueError(f"restore differs from pre-arm value for {name}")
        changes = transitions.get(name, [])
        if len(changes) != 2 or not math.isclose(changes[0], target, rel_tol=1e-5) or not math.isclose(
                changes[1], flight["restore"][name], rel_tol=1e-5):
            raise ValueError(f"unexpected setpoint or restore for {name}")
    if settings:
        fault = label["faults"][0]
        if fault["end_s"] is None or abs(fault["duration_s"] - settings["duration_s"]) >= 2:
            raise ValueError("observed fault duration outside tolerance")
        if abs(fault["onset_s"] - flight["t_arm_s"] - settings["onset_after_arm_s"]) >= 2:
            raise ValueError("observed fault onset outside tolerance")


def check_packet(blind, packet):
    digest = telemetry_packet.check_blind(blind)
    expected = telemetry_packet.render(logread.load(blind)).encode()
    if (digest != packet["bin_sha256"] or expected != packet["prompt"].encode() or
            hashlib.sha256(expected).hexdigest() != packet["input_sha256"]):
        raise ValueError(f"packet differs from rendered binary: {blind.name}")
    return expected


def seal(source, packets, dest):
    if dest.exists():
        raise FileExistsError(f"choose a new archive directory: {dest}")
    runs = holdout.build()["splits"]["holdout"]
    labels = generate.existing_labels(source)
    if set(labels) != {r["run_id"] for r in runs} or len(list((source / "labels").glob("*.json"))) != len(runs):
        raise ValueError("expected one complete label per planned flight")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage_dir:
        stage = Path(stage_dir) / "archive"
        for name in ("blind", "labels", "predictions", "packets"):
            (stage / name).mkdir(parents=True)
        inventory = {}
        records = []
        for run in runs:
            key = run["run_id"]
            label = labels[key]
            i = label["log_id"]
            raw = (source / "raw" / f"{key}.BIN").read_bytes()
            blind = source / "blind" / f"{i}.BIN"
            check_flight(run, label, raw)
            clean, info = generate.blind_checked(raw)
            if clean != blind.read_bytes() or info != label["blinding"]:
                raise ValueError(f"blinding mismatch for {key}")
            digest = hashlib.sha256(clean).hexdigest()
            packet = json.loads((packets / f"{i}.json").read_bytes())
            (stage / "packets" / f"{i}.txt").write_bytes(check_packet(blind, packet))
            inventory[i] = dict(bin_sha256=digest, raw_sha256=hashlib.sha256(raw).hexdigest(),
                                input_sha256=packet["input_sha256"], bytes=len(clean))
            shutil.copyfile(blind, stage / "blind" / blind.name)
            shutil.copyfile(source / "labels" / f"{i}.json", stage / "labels" / f"{i}.json")
            records.append(schema.validate(baseline.triage_file(blind)))
            print(key, "verified", flush=True)
        (stage / "inventory.json").write_text(json.dumps(inventory, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        lines = [json.dumps(r) for r in sorted(records, key=lambda r: r["log_id"])]
        (stage / "predictions/baseline.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        stage.rename(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("generated", type=Path)
    parser.add_argument("packets", type=Path)
    parser.add_argument("new_archive", type=Path)
    args = parser.parse_args()
    seal(args.generated, args.packets, args.new_archive)
