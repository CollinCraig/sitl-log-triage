"""Build and fly the release-2 holdout (manifest version 4)."""
import argparse
import hashlib
import json
import random
import socket
from collections import defaultdict
from pathlib import Path

from . import manifest_v3
from .faults import CLASSES
from .manifest import dumps

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "manifest/v4.json"
ARCHIVE = ("v1", "v2", "v3-cal1", "v3-cal2", "v3")
MASTER = "triage-release2-holdout-20261204"


def injection(cls, level):
    # Severity is the physical setpoint (or RC mode), not a renamed v1 severity tier.
    specs = {
        "gps_loss": ("byteloss", "SIM_GPS1_BYTELOS", [1.8, 2.1, 2.4, 2.7]),
        "gps_glitch": ("alt_step", "SIM_GPS1_GLTCH_Z", [9, 10, 11, 12]),
        "baro": ("drift_one", "SIM_BAR2_DRIFT", [.035, .045, .055, .065]),
        "compass": ("motor", "SIM_MAG_MOT_Y", [2.2, 2.4, 2.6, 2.8]),
        "battery_sag": ("step", "SIM_BATT_VOLTAGE", [11.8, 11.9, 12.0, 12.1]),
        "vibration": ("one_imu", "SIM_ACC2_RND", [9.2, 9.4, 9.6, 9.8]),
        "rc_loss": ("throttle_950", "SIM_RC_FAIL", [2] * 4),
    }
    variant, key, values = specs[cls]
    magnitude = values[level]
    params = {key: magnitude}
    if cls == "vibration":
        params.update({f"SIM_VIB_FREQ_{axis}": 70 + level * 4 for axis in "XYZ"})
    return dict(params=params, magnitude=magnitude, severity=magnitude, variant=variant,
                profile="step", **{"class": cls})


def build():
    cells = [(cls, level) for cls in CLASSES for level in range(4)] + [None] * 12
    random.Random(MASTER).shuffle(cells)
    runs = []
    for i, cell in enumerate(cells):
        seed = int.from_bytes(hashlib.sha256(f"{MASTER}/{i}".encode()).digest()[:4], "big")
        rng = random.Random(seed)
        wind = manifest_v3.nuisance(rng)
        wind.update(SIM_WIND_SPD=round(rng.uniform(7.2, 8.2), 1),
                    SIM_WIND_DIR=rng.randrange(5, 360, 15), SIM_WIND_TURB=round(rng.uniform(1.6, 1.9), 1))
        mission = dict(alt_m=rng.choice([22, 24]), side_m=rng.choice([40, 45]), speed_cms=850,
                       leg_s=rng.choice([13, 14]), flight_s=rng.choice([80, 84]))
        fault = None
        if cell:
            fault = injection(*cell)
            fault.update(onset_after_arm_s=round(rng.uniform(42, 53), 2), duration_s=round(rng.uniform(5, 7), 2))
        runs.append(dict(run_id=f"v4-holdout-{i:03}", split="holdout", seed=seed, mission=mission,
                         nuisance=wind, fault=fault, manifest_version=4, manifest_tag="v4"))
    return dict(master_seed=MASTER, manifest_version=4, splits={"holdout": runs})


def development():
    runs = []
    for tag in ARCHIVE:
        splits = json.loads((PLAN.parent / f"{tag}.json").read_text())["splits"]
        for name in ("pilot", "dev", "test", "test_ext"):
            runs.extend(splits.get(name, []))
    return runs


def validate(runs, dev):
    def outside(value, reference, name):
        if min(reference) <= value <= max(reference):
            raise ValueError(f"in development range: {name}={value}")

    faults = [r["fault"] for r in dev if r["fault"]]
    seen_cells = {(f["class"], f["variant"], f["severity"]) for f in faults}
    ranges = defaultdict(list)
    for f in faults:
        for key, value in f["params"].items():
            ranges[key].append(abs(value))
    seeds = {r["seed"] for r in dev}
    for run in runs:
        if run["seed"] in seeds:
            raise ValueError("repeated seed")
        seeds.add(run["seed"])
        for k, v in run["mission"].items():
            outside(v, [r["mission"][k] for r in dev], k)
        for k in ["SIM_WIND_SPD", "SIM_WIND_TURB"]:
            outside(run["nuisance"][k], [r["nuisance"][k] for r in dev], k)
        if run["nuisance"]["SIM_WIND_DIR"] in {r["nuisance"]["SIM_WIND_DIR"] for r in dev}:
            raise ValueError("repeated wind direction")
        f = run["fault"]
        if f is None:
            continue
        if (f["class"], f["variant"], f["severity"]) in seen_cells:
            raise ValueError("repeated development fault cell")
        for k in ["onset_after_arm_s", "duration_s"]:
            outside(f[k], [old[k] for old in faults], k)
        if not f["params"]:
            raise ValueError("empty fault parameter map")
        for k, v in f["params"].items():
            if k not in ranges:
                raise ValueError(f"unknown fault parameter: {k}")
            outside(abs(v), ranges[k], k)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--register", action="store_true")
    parser.add_argument("--fly", action="store_true")
    parser.add_argument("--speedup", type=int, default=8)
    args = parser.parse_args()
    plan = build()
    runs = plan["splits"]["holdout"]
    validate(runs, development())
    payload = dumps(plan).encode()
    if args.register:
        with PLAN.open("xb") as out:
            out.write(payload)
    if PLAN.read_bytes() != payload:
        raise ValueError("registered plan differs")
    if not args.fly:
        return 0
    from . import generate, sitl
    import subprocess
    # The network namespace is a prerequisite even when this module is invoked directly.
    if {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("use scripts/netns-run.sh")
    provenance = sitl.check_dependencies()
    provenance["manifest_sha256"] = hashlib.sha256(payload).hexdigest()
    provenance["generator_sources"] = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                       for p in map(Path, [__file__, generate.__file__, sitl.__file__,
                                                           generate.dflog.__file__])}
    provenance["generator_base"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    split = ROOT / "data/v4/holdout"
    done = generate.existing_labels(split)
    failures = 0
    for run in runs:
        if run["run_id"] in done:
            label = done[run["run_id"]]
            if any(label["provenance"].get(k) != v for k, v in provenance.items() if k != "generator_base"):
                raise ValueError("resume provenance mismatch")
            continue
        if not sitl.wall_power_online():
            raise RuntimeError("wall power unavailable")
        try:
            label = generate.generate_run(run, split, Path.home() / "sitl-triage-work", provenance, args.speedup)
        except sitl.RunError as error:
            failures += 1
            print(run["run_id"], f"FAILED: {error}", flush=True)
            continue
        print(run["run_id"], label["log_id"], label["flight"]["outcome"], flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
