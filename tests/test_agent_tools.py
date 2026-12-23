"""The release 1 agent files still match their pin, and the CI steps fail when their command fails."""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "agent"))
import run_agent  # noqa: E402


def test_the_agent_files_match_the_frozen_record():
    """Every release 1 prediction carries this hash, so a pinned file must not change unnoticed."""
    frozen = json.loads((REPO / "agent" / "FROZEN.json").read_text(encoding="utf-8"))
    assert frozen["files"] == list(run_agent.FROZEN_FILES)
    current = {name: hashlib.sha256((REPO / "agent" / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
               for name in run_agent.FROZEN_FILES}
    assert frozen["file_sha256"] == current
    assert frozen["agent_hash"] == run_agent.agent_hash()


def ci_command(contains):
    """The shell text of the one CI step whose `run` contains the given text (one line or a `|` block)."""
    text = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    blocks = re.findall(r"^        run: (?:\|\n((?:          .*\n?)+)|(.+)$)", text, flags=re.M)
    found = [re.sub(r"^          ", "", block or line, flags=re.M) for block, line in blocks
             if contains in (block or line)]
    assert len(found) == 1
    return found[0]


def run_step(command, cwd, path=None):
    """Run a step as GitHub does when it names no shell: bash -e, without pipefail."""
    script = cwd / "step.sh"
    script.write_text(command + "\n", encoding="utf-8", newline="\n")
    env = dict(os.environ, PATH=f"{path}{os.pathsep}{os.environ['PATH']}") if path else None
    return subprocess.run(["bash", "-e", str(script)], cwd=cwd, env=env, capture_output=True, check=False).returncode


needs_bash = pytest.mark.skipif(os.name == "nt", reason="needs a POSIX shell")


@needs_bash
@pytest.mark.parametrize("code", [0, 5])
def test_ci_scorecard_step_reports_a_crash_after_the_full_output(tmp_path, code):
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "v2-scorecard.md").write_text("table\n")
    fake = tmp_path / "bin" / "python"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\necho table\nexit {code}\n")
    fake.chmod(0o755)
    assert run_step(ci_command("triage.scorecard"), tmp_path, fake.parent) == code


@needs_bash
@pytest.mark.parametrize("damaged", [False, True])
def test_ci_protocol_step_refuses_a_damaged_hash_line(tmp_path, damaged):
    """Plain sha256sum -c only warns about a line it cannot parse, so that file would go unchecked."""
    (tmp_path / "results").mkdir()
    lines = []
    for name in ("a", "b"):
        (tmp_path / name).write_text(name)
        lines.append(f"{hashlib.sha256(name.encode()).hexdigest()}  {name}\n")
    if damaged:
        lines[1] = "<" + lines[1]
    (tmp_path / "results" / "v2-protocol.sha256").write_text("".join(lines))
    assert (run_step(ci_command("sha256sum"), tmp_path) != 0) == damaged
