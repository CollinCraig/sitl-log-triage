"""Fault triage for ArduPilot DataFlash logs: generation, blinding, the rule baseline, the model runners and the scorer."""
import os

# Windows looks for a bare program name in the current directory before PATH (and before System32), and
# Python's shutil.which did the same before 3.12. With this variable set, CreateProcess and shutil.which
# (3.12 and later) skip the current directory, so a claude.exe, codex.exe, agy.exe, git.exe or wsl.exe
# planted in the working directory cannot run in place of the real tool. setdefault keeps a value the
# operator chose; Windows only checks that the variable exists. Other platforms ignore it.
os.environ.setdefault("NoDefaultCurrentDirectoryInExePath", "1")
