"""Build the pre-registered run manifest from one master seed.

The manifest fixes, before any scorer exists, every run of every split: its
seed, its fault (class, variant, severity, SIM_ parameters, onset, duration),
its nuisance conditions (wind, barometer noise) and its mission shape. `manifest/v2.json`
is the committed output; `python3 -m triage.manifest --check` proves it is reproducible.

Version 2 differs from version 1 (kept as manifest/v1.json, flown once as a shakedown) only by the
barometer noise in every run. Seeds, faults, wind and missions are the same. See EVAL-PLAN.md.

Usage: python3 -m triage.manifest [--check] [--out manifest/v2.json]
"""
import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

from .faults import CLASSES, FAULTS, SEVERITIES

MANIFEST_VERSION = 2
MASTER_SEED = 20261129
# split: (clean runs, faulted runs per class, extra faulted runs)
SPLITS = {
    "pilot": (2, 1, 3),   # 12 runs. Used to write the baseline rules. In-sample for the baseline.
    "dev": (8, 4, 0),     # 36 runs. For iterating on a triage tool.
    "test": (12, 6, 0),   # 54 runs. Held out. Scored once, at the end, for every tool.
}
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "manifest" / "v2.json"


def run_seed(split, index):
    digest = hashlib.sha256(f"{MASTER_SEED}:{split}:{index}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def build_run(split, index, fault_class, severity):
    seed = run_seed(split, index)
    rng = random.Random(seed)
    run = {
        "run_id": f"{split}-{index:03d}",
        "split": split,
        "seed": seed,
        # Nuisance conditions are drawn for every run, clean or not, so "anything unusual" is not a fault cue.
        "nuisance": {
            "SIM_WIND_SPD": round(rng.uniform(0.0, 7.0), 1),
            "SIM_WIND_DIR": rng.randrange(0, 360, 15),
            "SIM_WIND_TURB": round(rng.uniform(0.0, 1.5), 1),
            # SITL's own default barometer noise. The autotest defaults file sets it to 0, which makes a
            # frozen barometer in level flight identical to a healthy one (seen in the version 1 pilot runs).
            "SIM_BARO_RND": 0.2,
            "SIM_BAR2_RND": 0.2,
        },
        "mission": {
            "alt_m": rng.choice([10, 15, 20]),
            "side_m": rng.choice([15, 25, 35]),
            "speed_cms": rng.choice([300, 500, 800]),
            "leg_s": rng.choice([8, 10, 12]),
            "flight_s": rng.choice([60, 66, 72]),
        },
        "fault": None,
    }
    if fault_class is not None:
        variant, params = FAULTS[fault_class](severity, rng)
        run["fault"] = {
            "class": fault_class,
            "variant": variant,
            "severity": severity,
            "params": params,
            "onset_after_arm_s": round(rng.uniform(20.0, 38.0), 1),
            "duration_s": round(rng.uniform(8.0, 15.0), 1),
        }
    return run


def build_split(split):
    clean, per_class, extra = SPLITS[split]
    rng = random.Random(f"{MASTER_SEED}:{split}:layout")
    plan = [None] * clean
    for fault_class in CLASSES:
        severities = [SEVERITIES[i % len(SEVERITIES)] for i in range(per_class)]
        if per_class < len(SEVERITIES):
            severities = [rng.choice(SEVERITIES) for _ in range(per_class)]
        rng.shuffle(severities)
        plan += [(fault_class, s) for s in severities]
    plan += [(rng.choice(CLASSES), rng.choice(SEVERITIES)) for _ in range(extra)]
    rng.shuffle(plan)
    return [build_run(split, i, *(item or (None, None))) for i, item in enumerate(plan)]


def build():
    return {
        "manifest_version": MANIFEST_VERSION,
        "master_seed": MASTER_SEED,
        "classes": list(CLASSES),
        "splits": {split: build_split(split) for split in SPLITS},
    }


def dumps(manifest):
    return json.dumps(manifest, indent=1, sort_keys=True) + "\n"


def load(path=DEFAULT_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--check", action="store_true", help="fail if the committed manifest differs")
    args = parser.parse_args(argv)
    text = dumps(build())
    if args.check:
        if args.out.read_text(encoding="utf-8") != text:
            print("manifest differs from the generator output", file=sys.stderr)
            return 1
        print("manifest matches")
        return 0
    if args.out.exists():
        print(f"{args.out} exists; refusing to overwrite a registered manifest (use --check)", file=sys.stderr)
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(text.encode("utf-8"))
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
