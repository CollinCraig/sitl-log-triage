"""Build the pre-registered run manifest of version 3 (the harder dataset) from one master seed.

Version 3 has new seeds, a new fault catalogue (triage/faults_v3.py) and more nuisance in every
run. Version 2 (triage/manifest.py, manifest/v2.json) is unchanged and stays a regression set.

Registration and calibration:

  - While faults_v3.FROZEN is false the manifest is a calibration manifest. Its tag is
    "v3-calN" (N = faults_v3.CALIBRATION_ROUND), its file is manifest/v3-calN.json, and the
    generator flies only its pilot split. A new round changes only the SEVERITY table, raises
    N and registers a new file. The plan, the seeds and the nuisance never change.
  - When FROZEN is true the tag is "v3" and the file is manifest/v3.json. The generator then
    flies dev, and test or test_ext (a reserve block that doubles the test split) only with --allow-test.
  - The generator refuses a manifest file that is not committed, so each manifest is in the git
    history before any of its runs exists.

Usage: python3 -m triage.manifest_v3 [--check]
"""
import argparse
import hashlib
import random
import sys
from pathlib import Path

from . import faults_v3
from .faults import CLASSES
from .manifest import MASTER_SEED, dumps, load  # noqa: F401  (load is used by the generator)

MANIFEST_VERSION = 3
SPLITS = ("pilot", "dev", "test", "test_ext")
MANIFEST_DIR = Path(__file__).resolve().parent.parent / "manifest"


def tag():
    return "v3" if faults_v3.FROZEN else f"v3-cal{faults_v3.CALIBRATION_ROUND}"


def path():
    return MANIFEST_DIR / f"{tag()}.json"


def allowed_splits():
    """Splits the generator may fly from the current manifest (test also needs --allow-test)."""
    return SPLITS if faults_v3.FROZEN else ("pilot",)


def run_seed(split, index):
    digest = hashlib.sha256(f"{MASTER_SEED}:v3:{split}:{index}".encode()).digest()
    return int.from_bytes(digest[:4], "big")


def nuisance(rng):
    """Conditions drawn for every run, clean or not. Version 3 adds GPS and battery noise."""
    return {
        "SIM_WIND_SPD": round(rng.uniform(0.0, 7.0), 1),
        "SIM_WIND_DIR": rng.randrange(0, 360, 15),
        "SIM_WIND_TURB": round(rng.uniform(0.0, 1.5), 1),
        "SIM_BARO_RND": 0.2,
        "SIM_BAR2_RND": 0.2,
        # GPS: a slow altitude error of this amplitude (m), the satellite count, the reported
        # accuracy (m), and a small share of lost serial bytes (%), which drops a fix now and then
        # (0.2 % and more blocks arming with "GPS 1: not healthy", seen in the mechanism probe).
        "SIM_GPS1_NOISE": round(rng.uniform(0.0, 0.6), 2),
        "SIM_GPS1_NUMSATS": rng.randrange(9, 15),
        "SIM_GPS1_ACC": round(rng.uniform(0.3, 0.8), 2),
        "SIM_GPS1_BYTELOS": round(rng.uniform(0.0, 0.06), 3),
        # Battery: a finite pack (Ah). With the SITL default of 0 the voltage is a constant 12.6 V.
        # With a capacity the voltage falls with the charge drawn and moves with the motor current.
        "SIM_BATT_CAP_AH": round(rng.uniform(3.0, 6.0), 1),
    }


def build_run(split, index, cell):
    seed = run_seed(split, index)
    rng = random.Random(seed)
    run = {
        "run_id": f"v3-{split}-{index:03d}",
        "split": split,
        "seed": seed,
        "nuisance": nuisance(rng),
        "mission": {
            "alt_m": rng.choice([10, 15, 20]),
            "side_m": rng.choice([15, 25, 35]),
            "speed_cms": rng.choice([300, 500, 800]),
            "leg_s": rng.choice([8, 10, 12]),
            "flight_s": rng.choice([60, 66, 72]),
        },
        "fault": None,
    }
    if cell is not None:
        fault_class, variant, severity = cell
        # Onset, duration and the seed's choices (axis, sign, sensor) are drawn before the magnitude is
        # looked up, so a calibration round changes the magnitude of a run and nothing else.
        onset, duration = round(rng.uniform(20.0, 38.0), 1), round(rng.uniform(8.0, 15.0), 1)
        params, profile, detail = faults_v3.build(fault_class, variant, severity, rng)
        run["fault"] = {
            "class": fault_class, "variant": variant, "severity": severity,
            "magnitude": faults_v3.SEVERITY[(fault_class, variant)][severity],
            "detail": detail, "profile": profile, "params": params,
            "onset_after_arm_s": onset, "duration_s": duration,
        }
    return run


def build_split(split):
    plan = [None] * faults_v3.CLEAN[split]
    for fault_class in CLASSES:
        cells = faults_v3.PLAN[fault_class]
        count = faults_v3.COUNTS[split][fault_class]
        first = faults_v3.CELL_OFFSET.get(split, {}).get(fault_class, 0)
        plan += [(fault_class, *cells[(first + i) % len(cells)]) for i in range(count)]
    random.Random(f"{MASTER_SEED}:v3:{split}:layout").shuffle(plan)
    return [build_run(split, i, cell) for i, cell in enumerate(plan)]


def build():
    return {
        "manifest_version": MANIFEST_VERSION,
        "tag": tag(),
        "calibration_round": faults_v3.CALIBRATION_ROUND,
        "frozen": faults_v3.FROZEN,
        "master_seed": MASTER_SEED,
        "classes": list(CLASSES),
        "severity": {f"{c}/{v}": {str(s): m for s, m in table.items()}
                     for (c, v), table in faults_v3.SEVERITY.items()},
        "splits": {split: build_split(split) for split in SPLITS},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail if the committed manifest differs")
    args = parser.parse_args(argv)
    out, text = path(), dumps(build())
    if args.check:
        if not out.exists() or out.read_text(encoding="utf-8") != text:
            print(f"{out.name} is missing or differs from the generator output", file=sys.stderr)
            return 1
        print(f"{out.name} matches")
        return 0
    if out.exists():
        print(f"{out} exists; refusing to overwrite a registered manifest (use --check)", file=sys.stderr)
        return 2
    out.write_bytes(text.encode("utf-8"))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
