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
import time

import pytest

from triage import model_eval

ROOT = Path(__file__).resolve().parents[1]
PLANTED = ("claude.exe", "codex.exe", "agy", "agy.exe", "git.exe", "wsl.exe")


def make_program(path):
    """An executable at `path`. Running it would print PLANTED (or the host name on Windows)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / "hostname.exe", path)
    else:
        path.write_text("#!/bin/sh\necho PLANTED\n")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)


def plant(directory):
    """Fill `directory` with executables named like the CLIs."""
    for name in PLANTED:
        make_program(directory / name)


NPM_CLAUDE = Path("npm/node_modules/@anthropic-ai/claude-code/bin/claude.exe")
NPM_CODEX = Path("npm/node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/bin/codex.exe")


def plant_npm(appdata):
    """Put CLIs where the runner's %APPDATA% npm fallback looks for them."""
    for relative in (NPM_CLAUDE, NPM_CODEX):
        make_program(appdata / relative)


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


# Fully qualified locations (blind review of bf38f44). Before Python 3.13 os.path.isabs accepts \x and /x on
# Windows, though both name a folder on the current drive, and C:x names a folder under drive C's current
# directory. An absolute name can also reach the working directory through a link, a case variant, a ..
# component or a second name for the same folder, so the runner resolves every location and refuses those.
GRAMMAR = [
    *((True, True, p) for p in ("C:\\x", "c:/x", "C:\\", "Z:/", "\\\\server\\share", "\\\\server\\share\\x",
                                "//server/share/x", "\\\\?\\C:\\x", "\\\\?\\UNC\\server\\share\\x")),
    *((True, False, p) for p in ("\\x", "/x", "\\", "/", "C:x", "C:", "C:..\\x", "x", ".\\x", "..\\x", "",
                                 "\\\\server", "\\\\server\\", "\\\\", "\\\\\\x\\y", "\\\\server\\\\share", "1:\\x",
                                 "CC:\\x", " C:\\x", '"C:\\x"', "\\\\?\\", "C:\\x\0y")),
    *((False, True, p) for p in ("/", "/x", "/usr/bin", "//x")),
    *((False, False, p) for p in ("", "x", "./x", "../x", "~/x", "\\x", "C:\\x", "C:x", "/x\0y")),
]


@pytest.mark.parametrize("windows, expected, path", GRAMMAR)
def test_fully_qualified_gives_one_answer_on_every_host_and_python(windows, expected, path):
    """pathlib's own parsing of 1:\\x, \\\\server\\ and \\\\server\\\\share differs between Python 3.10 and 3.12."""
    assert model_eval.fully_qualified(path, windows=windows) is expected


def current_drive_forms(target, cwd):
    """Names for `target` that depend on the current drive (\\x and /x) or on the drive's current directory (C:x)."""
    drive, rest = os.path.splitdrive(str(target))
    return [rest, rest.replace("\\", "/"), drive + os.path.relpath(target, cwd)]


@pytest.mark.skipif(os.name != "nt", reason="only Windows paths depend on the current drive")
def test_paths_that_depend_on_the_current_drive_never_resolve_a_cli(tmp_path, monkeypatch):
    planted, appdata, empty, work = (tmp_path / n for n in ("planted", "appdata", "empty", "work"))
    plant(planted)
    plant_npm(appdata)
    empty.mkdir()
    work.mkdir()
    monkeypatch.chdir(work)  # the planted programs lie outside the working directory: only the form of the name is wrong
    monkeypatch.delenv("TRIAGE_GEMINI_CLI", raising=False)
    forms = list(zip(current_drive_forms(planted, work), current_drive_forms(appdata, work)))
    # Every form reaches the planted programs from here, and before 3.13 os.path.isabs accepted \x and /x.
    assert [os.path.isabs(b) for b, _ in forms] == [sys.version_info < (3, 13)] * 2 + [False]
    for bin_form, appdata_form in forms:
        assert os.path.isfile(os.path.join(bin_form, "codex.exe"))
        assert os.path.isfile(os.path.join(appdata_form, NPM_CLAUDE))
        monkeypatch.setenv("PATH", bin_form)
        monkeypatch.setenv("APPDATA", str(empty))
        assert all(model_eval.find_program(name) is None for name in PLANTED), bin_form
        with pytest.raises(RuntimeError, match="not on PATH"):
            model_eval.command("codex")
        with pytest.raises(RuntimeError, match="set TRIAGE_GEMINI_CLI"):
            model_eval.command("gemini")
        assert Path(model_eval.command("claude")[0]) == empty / NPM_CLAUDE  # the fallback, not the planted copy
        monkeypatch.setenv("TRIAGE_GEMINI_CLI", os.path.join(bin_form, "agy.exe"))
        with pytest.raises(RuntimeError, match="TRIAGE_GEMINI_CLI is unset or not a fully qualified"):
            model_eval.command("gemini")
        monkeypatch.delenv("TRIAGE_GEMINI_CLI")
        monkeypatch.setenv("PATH", "")
        monkeypatch.setenv("APPDATA", appdata_form)
        for call in (model_eval.npm_packages, lambda: model_eval.command("claude"), lambda: model_eval.command("codex")):
            with pytest.raises(RuntimeError, match="APPDATA is unset or not a fully qualified"):
                call()
    monkeypatch.setenv("PATH", str(planted))
    assert model_eval.find_program("codex.exe") == str(planted / "codex.exe")


def link_directory(link, target):
    """A symbolic link from `link` to the folder `target`, or a junction on Windows without the symlink privilege."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi
        _winapi.CreateJunction(str(target), str(link))


def link_file_or_skip(link, target):
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, link)
    except OSError as error:
        pytest.skip(f"this account cannot create file symbolic links: {error}")


def other_names(directory):
    """Other existing names for `directory`: its last part in swapped case on a case-insensitive file system,
    and on Windows the \\\\localhost\\c$ administrative share."""
    text = str(directory)
    names = [str(directory.parent / directory.name.swapcase())]
    if os.name == "nt":
        drive, rest = os.path.splitdrive(text)
        names.append(f"\\\\localhost\\{drive[0].lower()}$" + rest)
    return [n for n in names if n != text and os.path.isdir(n) and os.path.samefile(n, text)]


def test_absolute_path_entries_that_name_the_working_directory_are_skipped(tmp_path, monkeypatch):
    work, outside, real = tmp_path / "work", tmp_path / "outside", tmp_path / "real"
    plant(work)
    plant(work / "tools" / "bin")
    plant(real)
    outside.mkdir()
    link_directory(outside / "bin", work)
    monkeypatch.chdir(work)
    monkeypatch.setenv("APPDATA", str(outside))
    monkeypatch.delenv("TRIAGE_GEMINI_CLI", raising=False)
    entries = [str(work), str(work) + os.sep, str(work / "tools" / "bin"), str(outside / ".." / "work"),
               str(work / "tools" / "bin" / ".." / ".."), str(outside / "bin"), *other_names(work)]
    for entry in entries:
        monkeypatch.setenv("PATH", entry)
        assert all(model_eval.find_program(name) is None for name in PLANTED), entry
        for vendor in ("codex", "gemini"):
            with pytest.raises(RuntimeError):
                model_eval.command(vendor)
    # A skipped entry moves the search on to the next one, and every entry resolves again from another directory.
    monkeypatch.setenv("PATH", os.pathsep.join(entries + [str(real)]))
    assert model_eval.find_program("codex.exe") == str(real / "codex.exe")
    monkeypatch.chdir(outside)
    for entry in entries:
        monkeypatch.setenv("PATH", entry)
        assert model_eval.find_program("codex.exe") == os.path.join(entry, "codex.exe"), entry


def test_a_linked_program_that_resolves_into_the_working_directory_is_refused(tmp_path, monkeypatch):
    work, bin_dir, appdata, elsewhere = (tmp_path / n for n in ("work", "bin", "appdata", "elsewhere"))
    plant(work)
    elsewhere.mkdir()
    for name in PLANTED:
        link_file_or_skip(bin_dir / name, work / name)
    for relative in (NPM_CLAUDE, NPM_CODEX):
        link_file_or_skip(appdata / relative, work / relative.name)
    monkeypatch.chdir(work)
    monkeypatch.setenv("PATH", str(bin_dir))
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.delenv("TRIAGE_GEMINI_CLI", raising=False)
    assert all(model_eval.find_program(name) is None for name in PLANTED)
    with pytest.raises(RuntimeError, match="The Claude CLI resolves into the working directory"):
        model_eval.command("claude")
    with pytest.raises(RuntimeError, match="not on PATH"):
        model_eval.command("codex")
    monkeypatch.setenv("TRIAGE_GEMINI_CLI", str(bin_dir / "agy.exe"))
    with pytest.raises(RuntimeError, match="TRIAGE_GEMINI_CLI resolves into the working directory"):
        model_eval.command("gemini")
    monkeypatch.chdir(elsewhere)
    assert model_eval.command("gemini")[0] == str(bin_dir / "agy.exe")
    assert model_eval.command("codex")[0] == str(bin_dir / "codex.exe")
    monkeypatch.setenv("PATH", "")
    assert model_eval.command("claude")[0] == str(appdata / NPM_CLAUDE)
    assert model_eval.command("codex")[0] == str(appdata / NPM_CODEX)


def test_gemini_cli_and_appdata_inside_the_working_directory_are_refused(tmp_path, monkeypatch):
    work, outside = tmp_path / "work", tmp_path / "outside"
    plant(work)
    plant_npm(work / "appdata")
    outside.mkdir()
    link_directory(outside / "appdata", work / "appdata")
    monkeypatch.chdir(work)
    monkeypatch.setenv("PATH", "")
    gemini = [work / "agy.exe", outside / ".." / "work" / "agy.exe", *(Path(n) / "agy.exe" for n in other_names(work))]
    appdata = [work, work / "appdata", outside / ".." / "work" / "appdata", outside / "appdata",
               *(Path(n) / "appdata" for n in other_names(work))]
    for exe in gemini:
        monkeypatch.setenv("TRIAGE_GEMINI_CLI", str(exe))
        with pytest.raises(RuntimeError, match="TRIAGE_GEMINI_CLI resolves into the working directory"):
            model_eval.command("gemini")
    monkeypatch.delenv("TRIAGE_GEMINI_CLI")
    for folder in appdata:
        monkeypatch.setenv("APPDATA", str(folder))
        for call in (model_eval.npm_packages, lambda: model_eval.command("claude"), lambda: model_eval.command("codex")):
            with pytest.raises(RuntimeError, match="APPDATA resolves into the working directory"):
                call()
    # The same locations are accepted from a directory that does not contain them.
    monkeypatch.chdir(outside)
    for exe in gemini:
        monkeypatch.setenv("TRIAGE_GEMINI_CLI", str(exe))
        assert model_eval.command("gemini")[0] == str(exe)
    monkeypatch.setenv("APPDATA", str(work / "appdata"))
    assert model_eval.command("claude")[0] == str(work / "appdata" / NPM_CLAUDE)
    assert model_eval.command("codex")[0] == str(work / "appdata" / NPM_CODEX)


def test_a_second_name_for_the_working_directory_is_caught_by_file_identity(tmp_path, monkeypatch):
    """\\\\localhost\\c$\\... on Windows, or a case variant on WSL's /mnt/c, does not start with the working
    directory's resolved text, so only the file-identity comparison can catch it."""
    (tmp_path / "work").mkdir()
    (tmp_path / "other").mkdir()
    checked = 0
    for directory, other in ((tmp_path / "work", tmp_path / "other"), (ROOT / "tests", ROOT / "triage")):
        for name in other_names(directory):
            if model_eval._canonical(name).startswith(model_eval._canonical(str(directory))):
                continue  # the text comparison already covers this name
            checked += 1
            monkeypatch.chdir(directory)
            assert model_eval.in_working_directory(name), name
            assert model_eval.in_working_directory(os.path.join(name, "sub", "agy.exe")), name
            monkeypatch.chdir(other)
            assert not model_eval.in_working_directory(name), name
    if not checked:
        pytest.skip("no second name for a folder here: case-sensitive file systems and no administrative share")


# Device paths and program files (blind review of 4cbe738). The \\?\ prefix is complete only before a drive
# with a root or before UNC\server\share; \\?\UNC alone parsed as the share UNC on the server ?. And Windows
# CreateProcess appends .exe to a program name without an extension, so a TRIAGE_GEMINI_CLI of C:\dir\tool that
# does not exist passed the checks and started C:\dir\tool.exe.
DEVICE_GRAMMAR = [
    *((True, p) for p in ("\\\\?\\C:\\", "\\\\?\\z:\\x", "\\\\?\\UNC\\server\\share", "\\\\?\\unc\\server\\share\\x")),
    *((False, p) for p in ("\\\\?\\UNC", "\\\\?\\UNC\\", "\\\\?\\UNC\\server", "\\\\?\\UNC\\server\\",
                           "\\\\?\\UNC\\\\share", "\\\\?\\UNC/server/share", "\\\\?\\C:", "\\\\?\\C:x", "\\\\?\\C:/x",
                           "\\\\?\\x", "\\\\?\\x\\y", "\\\\?\\Volume{0}\\x", "\\\\?\\GLOBALROOT\\Device\\x",
                           "\\\\.\\C:\\x", "\\\\.\\pipe\\x", "\\\\.\\UNC\\server\\share", "//?/C:/x", "\\\\?/C:\\x",
                           "//./pipe/x", "/\\?\\C:\\x")),
]


@pytest.mark.parametrize("expected, path", DEVICE_GRAMMAR)
def test_only_complete_device_prefixes_are_fully_qualified(expected, path):
    assert model_eval.fully_qualified(path, windows=True) is expected


def test_gemini_cli_must_be_an_existing_program_file(tmp_path, monkeypatch):
    work, bin_dir = tmp_path / "work", tmp_path / "bin"
    work.mkdir()
    (bin_dir / "agy.exe").mkdir(parents=True)  # a folder with a program's name
    monkeypatch.chdir(work)
    monkeypatch.setenv("PATH", "")
    refused = [tmp_path / "missing" / "tool", tmp_path / "missing" / "tool.exe", bin_dir / "agy.exe"]
    if os.name != "nt":
        (bin_dir / "agy").write_text("#!/bin/sh\necho PLANTED\n")  # not executable
        refused.append(bin_dir / "agy")
    for exe in refused:
        monkeypatch.setenv("TRIAGE_GEMINI_CLI", str(exe))
        with pytest.raises(RuntimeError, match="TRIAGE_GEMINI_CLI (must name a program|is not an existing program)"):
            model_eval.command("gemini")
    make_program(bin_dir / "real" / "agy.exe")
    monkeypatch.setenv("TRIAGE_GEMINI_CLI", str(bin_dir / "real" / "agy.exe"))
    assert model_eval.command("gemini")[0] == str(bin_dir / "real" / "agy.exe")


@pytest.mark.skipif(os.name != "nt", reason="only Windows appends .exe to a program name")
def test_a_name_without_an_extension_never_starts_another_file_on_windows(tmp_path, monkeypatch):
    work, bin_dir = tmp_path / "work", tmp_path / "bin"
    work.mkdir()
    make_program(bin_dir / "tool.exe")
    monkeypatch.chdir(work)
    monkeypatch.setenv("PATH", "")
    hostname = subprocess.run([str(bin_dir / "tool.exe")], capture_output=True, text=True).stdout
    # The hazard on this host: the name C:\...\bin\tool, which does not exist, starts tool.exe.
    assert subprocess.run([str(bin_dir / "tool")], capture_output=True, text=True).stdout == hostname
    for name in ("tool", "tool.", "tool.exe.", "tool.exe ", "tool.exe::$DATA"):
        monkeypatch.setenv("TRIAGE_GEMINI_CLI", str(bin_dir) + "\\" + name)
        with pytest.raises(RuntimeError, match="TRIAGE_GEMINI_CLI must name a program ending in .exe"):
            model_eval.command("gemini")
    shutil.copyfile(bin_dir / "tool.exe", bin_dir / "tool")  # an existing file without an extension is refused too
    monkeypatch.setenv("TRIAGE_GEMINI_CLI", str(bin_dir / "tool"))
    with pytest.raises(RuntimeError, match="must name a program ending in .exe"):
        model_eval.command("gemini")
    monkeypatch.setenv("TRIAGE_GEMINI_CLI", str(bin_dir / "TOOL.EXE"))
    assert model_eval.command("gemini")[0] == str(bin_dir / "TOOL.EXE")


class _Launched(Exception):
    pass


def test_the_program_is_checked_again_and_pinned_at_launch(tmp_path, monkeypatch):
    work, bin_dir = tmp_path / "work", tmp_path / "bin"
    work.mkdir()
    make_program(bin_dir / "claude.exe")
    monkeypatch.chdir(work)
    calls = []

    def check_output(args, **kwargs):
        calls.append(("version", args, kwargs.get("executable")))
        return "1.0\n"

    def run(args, **kwargs):
        calls.append(("run", args, kwargs.get("executable")))
        raise _Launched

    monkeypatch.setattr(model_eval.subprocess, "check_output", check_output)
    monkeypatch.setattr(model_eval.subprocess, "run", run)
    for missing in (tmp_path / "missing" / "claude", tmp_path / "missing" / "claude.exe"):
        monkeypatch.setattr(model_eval, "command", lambda vendor, exe=str(missing): [exe, "-p"])
        with pytest.raises(RuntimeError, match="The claude CLI (must name a program|is not an existing program)"):
            model_eval.predict("claude", "prompt")
    assert calls == []
    exe = str(bin_dir / "claude.exe")
    monkeypatch.setattr(model_eval, "command", lambda vendor: [exe, "-p"])
    with pytest.raises(_Launched):
        model_eval.predict("claude", "prompt")
    assert calls == [("version", [exe, "--version"], exe), ("run", [exe, "-p"], exe)]


# What the runner does with a CLI's output.


@pytest.mark.parametrize("answer, expected", [
    ('{"predictions":[]}', '{"predictions":[]}'),
    ('\n```json\n{"predictions":[]}\n```\n', '{"predictions":[]}'),
    ('``` {"predictions":[]} ```', '{"predictions":[]}'),
    ('```json\n{"predictions":[]}', '{"predictions":[]}'),
    ('{"predictions":[]}\n```', '{"predictions":[]}'),
    ("```", ""), ("``````", ""), ("x````", "x`"), ("", ""),
])
def test_the_code_fence_around_an_answer_is_removed(answer, expected):
    assert model_eval.unfence(answer) == expected


def session(monkeypatch, tmp_path, answer):
    """Make predict() receive `answer` from a Claude CLI that is never started."""
    events = [{"type": "system", "subtype": "init", "model": model_eval.MODELS["claude"]},
              {"type": "result", "result": answer, "usage": {}}]
    stdout = "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events)
    exe = str(tmp_path / "claude.exe")
    monkeypatch.setattr(model_eval, "command", lambda vendor: [exe])
    monkeypatch.setattr(model_eval, "safe_program", lambda path, source: path)
    monkeypatch.setattr(model_eval.subprocess, "check_output", lambda *args, **kwargs: "1.0\n")
    monkeypatch.setattr(model_eval.subprocess, "run",
                        lambda args, **kwargs: subprocess.CompletedProcess(args, 0, stdout, ""))


def test_a_long_run_of_blanks_in_an_answer_is_parsed_in_linear_time(tmp_path, monkeypatch):
    session(monkeypatch, tmp_path, '```json\n{"predictions":[' + "\n" * 30_000 + "]}\n```")
    started = time.process_time()
    assert model_eval.predict("claude", "prompt")[0] == []
    assert time.process_time() - started < 1.0  # about 10 s when the closing fence was searched for with a regex


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85"])
def test_a_unicode_line_separator_inside_an_answer_does_not_split_the_event(tmp_path, monkeypatch, separator):
    # JSON writers may leave these characters unescaped, and str.splitlines breaks a line at each of them.
    prediction = {"fault_class": "baro", "onset_s": 60.0, "evidence": f"drift{separator}then return"}
    session(monkeypatch, tmp_path, json.dumps({"predictions": [prediction]}, ensure_ascii=False))
    assert model_eval.predict("claude", "prompt")[0] == [prediction]
