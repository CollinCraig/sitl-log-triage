"""Generate a split of the fault-injection dataset from the registered manifest.

For each run: fly it in SITL, keep the raw .BIN, write a blinded .BIN under an opaque
log id, and write the ground-truth label next to nothing a triage tool is given.

Layout under --data (default <repo>/data, not committed):
  <split>/raw/<run_id>.BIN       raw log. Contains the SIM_ parameter changes. Never give this to a tool.
  <split>/blind/<log_id>.BIN     what a triage tool reads. SIM_ PARM records removed, opaque name.
  <split>/labels/<log_id>.json   ground truth. Never give this to a tool.

Usage: python3 -m triage.generate --split pilot [--limit N] [--only RUN_ID] [--speedup N]
A run that already has a label is skipped, so an interrupted generation resumes.
"""
import argparse
import hashlib
import json
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import dflog, manifest as manifest_v2, manifest_v3, sitl

REPO = Path(__file__).resolve().parent.parent
LABEL_SCHEMA = "sitl-triage/label/v1"


def existing_labels(split_dir):
    labels = {}
    for path in sorted((split_dir / "labels").glob("*.json")):
        label = json.loads(path.read_text(encoding="utf-8"))
        labels[label["run_id"]] = label
    return labels


def make_label(run, raw, record, provenance, log_id):
    """Build the label from the raw log. Fault times come from the log's own PARM records."""
    fault = run["fault"]
    label = {
        "schema": LABEL_SCHEMA, "log_id": log_id, "run_id": run["run_id"], "split": run["split"],
        "seed": run["seed"], "manifest_version": run.get("manifest_version", 2),
        "manifest_tag": run.get("manifest_tag", "v2"), "faults": [], "nuisance": run["nuisance"],
        "mission": run["mission"],
        "flight": record, "provenance": provenance,
    }
    if fault:
        # The first change of a fault parameter after arming and the last change back. For a step
        # fault this is the same as dflog.fault_times, which labelled the version 2 data.
        onset, end = dflog.change_times(raw, record["restore"], after_s=record["t_arm_s"])
        if onset is None:
            raise sitl.RunError("the log has no PARM record of the fault onset")
        if abs(onset - record["driver_onset_s"]) > 2.0:
            raise sitl.RunError(f"log onset {onset:.2f} s and driver onset {record['driver_onset_s']:.2f} s disagree")
        label["faults"].append({
            "fault_class": fault["class"], "variant": fault["variant"], "severity": fault["severity"],
            "params": fault["params"], "profile": fault.get("profile", "step"), "detail": fault.get("detail"),
            "magnitude": fault.get("magnitude"), "onset_s": round(onset, 3),
            "end_s": None if end is None else round(end, 3),
            "duration_s": None if end is None else round(end - onset, 3),
        })
    return label


def blind_checked(raw):
    try:
        blinded, dropped = dflog.blind(raw)
    except ValueError as error:
        raise sitl.RunError(str(error)) from error
    if any(marker in blinded for marker in (b"SIM_", b"storage.bin", b"SIM Hit ground")):
        raise sitl.RunError("the blinded log still contains simulator metadata")
    leaked = sorted({name for _p, _k, _l, name in dflog.records(blinded) if dflog.is_truth_type(name)})
    if leaked:
        raise sitl.RunError(f"the blinded log still contains simulator-truth records: {leaked}")
    return blinded, {"dropped": dropped, "raw_bytes": len(raw), "blind_bytes": len(blinded),
                     "blinder_sha256": hashlib.sha256(Path(dflog.__file__).read_bytes()).hexdigest()}


def reblind(split_dir):
    """Rewrite every blinded log of a split from its raw log (after a change to the blinding rules).

    Returns the number of raw logs that were refused. Their old blinded log and label stay as they were.
    """
    failures = 0
    for label_path in sorted((split_dir / "labels").glob("*.json")):
        label = json.loads(label_path.read_text(encoding="utf-8"))
        raw = (split_dir / "raw" / f"{label['run_id']}.BIN").read_bytes()
        try:
            blinded, label["blinding"] = blind_checked(raw)
        except sitl.RunError as error:
            failures += 1
            print(f"FAILED {label['log_id']} ({label['run_id']}), old files kept: {error}", flush=True)
            continue
        (split_dir / "blind" / f"{label['log_id']}.BIN").write_bytes(blinded)
        label_path.write_text(json.dumps(label, indent=1) + "\n", encoding="utf-8")
        print(f"reblinded {label['log_id']}: {label['blinding']}")
    return failures


def registered(manifest_path):
    """True when the manifest file and the code that flies it are committed and unchanged."""
    def git(*args):
        return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=False)
    relative = manifest_path.relative_to(REPO).as_posix()
    tracked = git("ls-files", "--error-unmatch", relative).returncode == 0
    dirty = git("status", "--porcelain", "--", relative, "triage").stdout.strip()
    return tracked and not dirty


def generate_run(run, split_dir, work_root, provenance, speedup):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    workdir = work_root / f"{run['run_id']}-{stamp}"
    started = time.monotonic()
    raw_path, record = sitl.fly(run, workdir, provenance, speedup=speedup)
    record["wall_s"] = round(time.monotonic() - started, 1)
    raw = raw_path.read_bytes()
    log_id = secrets.token_hex(6)  # opaque: carries no information about the run
    label = make_label(run, raw, record, provenance, log_id)
    blinded, label["blinding"] = blind_checked(raw)
    for sub in ("raw", "blind", "labels"):
        (split_dir / sub).mkdir(parents=True, exist_ok=True)
    shutil.copyfile(raw_path, split_dir / "raw" / f"{run['run_id']}.BIN")
    (split_dir / "blind" / f"{log_id}.BIN").write_bytes(blinded)
    (split_dir / "labels" / f"{log_id}.json").write_text(json.dumps(label, indent=1) + "\n", encoding="utf-8")
    return label


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--split", required=True)
    parser.add_argument("--manifest", choices=["v2", "v3"], default="v2",
                        help="v3 uses the current version 3 manifest (a calibration round, or the frozen one)")
    parser.add_argument("--data", type=Path, help="data root (default: <repo>/data for v2, <repo>/data/<tag> for v3)")
    parser.add_argument("--work", type=Path, default=Path.home() / "sitl-triage-work")
    parser.add_argument("--limit", type=int, help="generate at most N runs this call")
    parser.add_argument("--only", action="append", help="run id; repeat for several")
    parser.add_argument("--speedup", type=int, default=1)
    parser.add_argument("--reblind", action="store_true", help="only rewrite the blinded logs from the raw logs")
    parser.add_argument("--allow-test", action="store_true", help="required to generate the held-out split")
    args = parser.parse_args(argv)

    if args.manifest == "v2":
        manifest_path, built, tag, version = manifest_v2.DEFAULT_PATH, manifest_v2.build(), "v2", 2
    else:
        manifest_path, built, tag, version = manifest_v3.path(), manifest_v3.build(), manifest_v3.tag(), 3
        if args.split not in manifest_v3.allowed_splits():
            print(f"manifest {tag} is a calibration manifest: only its pilot split may be flown", file=sys.stderr)
            return 2
    if not manifest_path.exists() or manifest_v2.dumps(built) != manifest_path.read_text(encoding="utf-8"):
        print(f"{manifest_path.name} is missing or differs from the generator; refusing to run", file=sys.stderr)
        return 2
    if args.manifest == "v3" and not args.reblind and not registered(manifest_path):
        print(f"{manifest_path.name} or triage/ has changes that are not committed; register first", file=sys.stderr)
        return 2
    if args.data is None:
        args.data = REPO / "data" if args.manifest == "v2" else REPO / "data" / tag
    runs = [dict(run, manifest_version=version, manifest_tag=tag) for run in built["splits"][args.split]]
    if args.split.startswith("test") and not args.allow_test:
        print("the test split is held out; pass --allow-test when the plan says it is time", file=sys.stderr)
        return 2
    if args.only:
        runs = [r for r in runs if r["run_id"] in args.only]
    if args.reblind:
        return 1 if reblind(args.data / args.split) else 0
    provenance = sitl.check_dependencies()
    provenance["generator_commit"] = subprocess.run(
        ["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, check=False).stdout.strip()
    if not sitl.wall_power_online():
        print("wall power is not confirmed online; not starting SITL", file=sys.stderr)
        return 3
    split_dir = args.data / args.split
    done = existing_labels(split_dir)
    todo = [r for r in runs if r["run_id"] not in done][:args.limit]
    print(f"{args.split}: {len(runs)} selected, {len(runs) - len([r for r in runs if r['run_id'] not in done])} done, "
          f"{len(todo)} to fly")
    failures = 0
    for run in todo:
        fault = run["fault"]
        print(f"{run['run_id']}: {fault['class'] + '/' + fault['variant'] if fault else 'clean'}", flush=True)
        try:
            label = generate_run(run, split_dir, args.work, provenance, args.speedup)
        except sitl.RunError as error:
            failures += 1
            print(f"  FAILED: {error}", flush=True)
            continue
        flight = label["flight"]
        print(f"  ok: {label['log_id']} {flight['outcome']} sim {flight['t_end_s']:.0f} s wall {flight['wall_s']:.0f} s",
              flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
