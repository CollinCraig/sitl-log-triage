"""The model runners must never start a program from the working directory (audit SLT-2).

These tests import only triage.model_eval, so they also run under Windows Python, where the
current-directory lookup actually happens.
"""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import textwrap

import pytest

from triage import model_eval

ROOT = Path(__file__).resolve().parents[1]
PLANTED = ("claude.exe", "codex.exe", "agy", "agy.exe", "git.exe", "wsl.exe")


def plant(directory):
    """Fill `directory` with executables named like the CLIs. Running one would print PLANTED."""
    for name in PLANTED:
        path = directory / name
        if os.name == "nt":
            shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / "hostname.exe", path)
        else:
            path.write_text("#!/bin/sh\necho PLANTED\n")
            path.chmod(path.stat().st_mode | stat.S_IXUSR)


def test_relative_path_entries_never_resolve_a_cli(tmp_path, monkeypatch):
    planted, appdata = tmp_path / "planted", tmp_path / "appdata"
    planted.mkdir()
    appdata.mkdir()
    plant(planted)
    monkeypatch.chdir(planted)
    # "." and an empty entry both mean the working directory to shutil.which.
    monkeypatch.setenv("PATH", os.pathsep.join([".", "", str(appdata)]))
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.delenv("TRIAGE_GEMINI_CLI", raising=False)
    claude = Path(model_eval.command("claude")[0])
    assert claude.is_absolute() and appdata in claude.parents
    for vendor in ("codex", "gemini"):
        with pytest.raises(RuntimeError):
            model_eval.command(vendor)
    for name in PLANTED:
        assert model_eval.find_program(name) is None


def test_an_absolute_path_entry_still_resolves(tmp_path, monkeypatch):
    plant(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("TRIAGE_GEMINI_CLI", raising=False)
    assert model_eval.command("codex")[0] == str(tmp_path / "codex.exe")
    assert model_eval.command("claude")[0] == str(tmp_path / "claude.exe")
    assert Path(model_eval.command("gemini")[0]).parent == tmp_path


def test_missing_or_relative_locations_fail_closed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("APPDATA", raising=False)
    with pytest.raises(RuntimeError, match="APPDATA"):
        model_eval.command("claude")
    monkeypatch.setenv("APPDATA", "relative/appdata")
    with pytest.raises(RuntimeError, match="APPDATA"):
        model_eval.command("codex")
    monkeypatch.setenv("TRIAGE_GEMINI_CLI", "agy.exe")
    with pytest.raises(RuntimeError, match="absolute"):
        model_eval.command("gemini")


@pytest.mark.skipif(os.name != "nt", reason="Windows searches the working directory for bare program names")
def test_planted_programs_in_the_working_directory_do_not_run_on_windows(tmp_path):
    """A fresh interpreter without NoDefaultCurrentDirectoryInExePath, as in a normal Windows shell."""
    plant(tmp_path)
    shutil.copyfile(tmp_path / "git.exe", tmp_path / "slt-cwd-probe.exe")  # on no PATH: only the working directory has it
    system32 = Path(os.environ["SystemRoot"]) / "System32"
    env = {k: v for k, v in os.environ.items() if k.upper() not in ("NODEFAULTCURRENTDIRECTORYINEXEPATH", "PYTHONPATH")}
    env.update(PATH=str(system32), APPDATA=str(tmp_path / "appdata"), PYTHONPATH=str(ROOT))
    env.pop("TRIAGE_GEMINI_CLI", None)
    script = textwrap.dedent("""
        import json, os, subprocess
        from triage import model_eval
        out = {"variable": os.environ.get("NoDefaultCurrentDirectoryInExePath")}
        for vendor in model_eval.MODELS:
            try:
                out[vendor] = os.path.abspath(model_eval.command(vendor)[0])
            except RuntimeError as error:
                out[vendor] = "refused: " + str(error)
        try:
            out["probe"] = subprocess.run(["slt-cwd-probe"], capture_output=True, text=True).stdout.strip()
        except FileNotFoundError:
            out["probe"] = None
        print(json.dumps(out))
    """)
    done = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["probe"] is None, f"a program in the working directory ran: {out}"
    for vendor in model_eval.MODELS:
        assert Path(out[vendor]).parent != tmp_path, out
    assert out["variable"] is not None
