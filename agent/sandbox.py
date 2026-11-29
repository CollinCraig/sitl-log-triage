"""Build and check the agent's sandbox directory. Standard library only (runs on Windows and in WSL).

A sandbox holds, and may hold, only:
  logs/<12 hex>.BIN      copies of blinded logs of ONE split
  SHA256SUMS.txt         hashes of those copies
  tool/                  dfl.py, server.py, jail.sh, jail_probe.py (the agent's tool code)
  baseline/<id>.json     "baseline" variant only: the baseline's predictions for that log
  cwd/, mcp/, out/       created by the driver: empty working directories, tool server configs, transcripts
  proof.json, predictions.partial.jsonl   written by the driver

It must not hold labels, a manifest, raw logs, results, reports or any other file of the repository.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

SANDBOX_ROOT = Path(os.environ.get("TRIAGE_SANDBOX_ROOT", "D:/triage-sandbox"))
TOOL_FILES = ("dfl.py", "server.py", "jail.sh", "jail_probe.py")
LOG_NAME = re.compile(r"^[0-9a-f]{12}\.BIN$")
# Byte strings that must not occur in any log copy: the fault injection and the simulator-truth
# record names are removed by the blinding step; run ids and label keys must never get in.
FORBIDDEN_BYTES = (b"SIM_", b"v3-pilot-", b"v3-dev-", b"v3-test", b"fault_class", b"manifest")


class SandboxError(RuntimeError):
    pass


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def build(blind_dir, name, agent_dir, baseline_jsonl=None, root=None):
    """Copy the blinded logs of one split and the tool code into a new directory. Returns its path."""
    root = Path(root or SANDBOX_ROOT)
    repo = Path(agent_dir).resolve().parent
    box = (root / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}").resolve()
    if repo in box.parents or box == repo:
        raise SandboxError("the sandbox must be outside the repository")
    box.mkdir(parents=True, exist_ok=False)
    (box / "logs").mkdir()
    (box / "tool").mkdir()
    sums = []
    for source in sorted(Path(blind_dir).glob("*.BIN")):
        if not LOG_NAME.match(source.name):
            raise SandboxError(f"{source.name} is not an opaque blinded log name")
        target = box / "logs" / source.name
        shutil.copyfile(source, target)
        sums.append(f"{sha256(target)}  logs/{source.name}")
    if not sums:
        raise SandboxError(f"no blinded logs in {blind_dir}")
    (box / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8", newline="\n")
    for name_ in TOOL_FILES:
        data = (Path(agent_dir) / name_).read_bytes().replace(b"\r\n", b"\n")  # WSL needs LF
        (box / "tool" / name_).write_bytes(data)
    if baseline_jsonl is not None:
        (box / "baseline").mkdir()
        ids = {p.stem for p in (box / "logs").glob("*.BIN")}
        seen = set()
        for line in Path(baseline_jsonl).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            record = json.loads(line)
            if record["log_id"] not in ids:
                raise SandboxError("the baseline file has a log that is not in this split")
            # Only what the baseline derived from the blinded log: class, times, evidence text.
            report = {"detector": record["tool"], "findings": [
                {k: p.get(k) for k in ("fault_class", "onset_s", "end_s", "evidence")} for p in record["predictions"]]}
            (box / "baseline" / f"{record['log_id']}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
            seen.add(record["log_id"])
        if seen != ids:
            raise SandboxError("the baseline file does not cover every log")
    return box


def check(box, variant="plain"):
    """Raise SandboxError unless the sandbox holds only what it may hold. Returns the file listing."""
    box = Path(box)
    allowed_top = {"logs", "tool", "SHA256SUMS.txt", "cwd", "mcp", "out", "proof.json", "predictions.partial.jsonl"}
    if variant == "baseline":
        allowed_top.add("baseline")
    extra = {p.name for p in box.iterdir()} - allowed_top
    if extra:
        raise SandboxError(f"unexpected entries in the sandbox: {sorted(extra)}")
    logs = sorted((box / "logs").iterdir())
    for path in logs:
        if not path.is_file() or path.is_symlink() or not LOG_NAME.match(path.name):
            raise SandboxError(f"logs/ holds something that is not a blinded log: {path.name}")
        data = path.read_bytes()
        for needle in FORBIDDEN_BYTES:
            if needle in data:
                raise SandboxError(f"{path.name} contains the forbidden text {needle!r}")
    expected = {line.split("  ", 1)[1]: line.split("  ", 1)[0]
                for line in (box / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()}
    if set(expected) != {f"logs/{p.name}" for p in logs}:
        raise SandboxError("SHA256SUMS.txt does not list exactly the logs")
    for path in logs:
        if sha256(path) != expected[f"logs/{path.name}"]:
            raise SandboxError(f"{path.name} changed after the copy")
    tool = sorted(p.name for p in (box / "tool").iterdir())
    if tool != sorted(TOOL_FILES):
        raise SandboxError(f"tool/ holds {tool}, expected {sorted(TOOL_FILES)}")
    if variant == "baseline":
        names = sorted(p.name for p in (box / "baseline").iterdir())
        if names != sorted(f"{p.stem}.json" for p in logs):
            raise SandboxError("baseline/ does not hold exactly one report for each log")
        for path in (box / "baseline").iterdir():
            report = json.loads(path.read_text(encoding="utf-8"))
            if set(report) != {"detector", "findings"}:
                raise SandboxError(f"{path.name} has unexpected keys")
    for path in box.rglob("*"):
        lowered = path.name.lower()
        if "label" in lowered or "manifest" in lowered or lowered == "raw" or lowered.endswith((".md", ".git")):
            raise SandboxError(f"forbidden name in the sandbox: {path}")
        if path.is_symlink():
            raise SandboxError(f"symbolic link in the sandbox: {path}")
    return sorted(p.relative_to(box).as_posix() for p in box.rglob("*") if p.is_file()
                  and p.relative_to(box).parts[0] in ("logs", "tool", "baseline", "SHA256SUMS.txt"))


def wsl_path(path):
    path = Path(path).resolve()
    if path.drive:
        return f"/mnt/{path.drive[0].lower()}{path.as_posix()[2:]}"
    return path.as_posix()


def jail_probe(box, log_id, variant, distro="Ubuntu-22.04"):
    """Run jail_probe.py inside the jail. Raise SandboxError unless it finds only what the jail may hold."""
    command = ["bash", wsl_path(Path(box) / "tool" / "jail.sh"), wsl_path(box), log_id, variant,
               "python3", "/tool/jail_probe.py", log_id, variant]
    if os.name == "nt":
        command = ["wsl.exe", "-d", distro, "--"] + command
    done = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
    if done.returncode != 0:
        raise SandboxError(f"jail probe failed: {done.stdout[-2000:]} {done.stderr[-2000:]}")
    report = json.loads(done.stdout)
    if not report.get("clean"):
        raise SandboxError(f"jail probe found a leak: {report}")
    return report
