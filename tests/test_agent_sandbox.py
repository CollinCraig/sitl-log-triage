"""The agent's sandbox: it holds blinded logs and tool code and nothing that reveals the truth.

The fixtures are hand-made logs (tests/synth.py). The jail test needs bubblewrap and is skipped
where it is missing (for example on Windows).
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "agent"))
import run_agent  # noqa: E402
import sandbox  # noqa: E402

IDS = ("0123456789ab", "ba9876543210")


@pytest.fixture
def split(tmp_path):
    """A fake split with the same layout as data/<tag>/<split>: blind, labels, raw."""
    data = tmp_path / "repo-data" / "dev"
    for sub in ("blind", "labels", "raw"):
        (data / sub).mkdir(parents=True)
    for index, log_id in enumerate(IDS):
        (data / "blind" / f"{log_id}.BIN").write_bytes(b"\xa3\x95\x80" + bytes([index]) * 200)
        (data / "labels" / f"{log_id}.json").write_text(json.dumps({"log_id": log_id, "faults": []}))
        (data / "raw" / f"v3-dev-00{index}.BIN").write_bytes(b"SIM_GPS1_GLTCH_X" + bytes(100))
    return data


def build(split, tmp_path, baseline=None):
    return sandbox.build(split / "blind", "unit", REPO / "agent", baseline, root=tmp_path / "boxes")


def test_sandbox_holds_only_blinded_logs_and_tool_code(split, tmp_path):
    box = build(split, tmp_path)
    listing = sandbox.check(box)
    assert listing == sorted(["SHA256SUMS.txt"] + [f"logs/{i}.BIN" for i in IDS]
                             + [f"tool/{name}" for name in sandbox.TOOL_FILES])
    names = [p.name.lower() for p in box.rglob("*")]
    assert not any("label" in n or "manifest" in n or n == "raw" or n.endswith(".json") for n in names)
    for path in box.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            assert b"v3-dev-" not in data and b'"faults"' not in data
    # The copies are the blinded logs, byte for byte.
    for log_id in IDS:
        assert (box / "logs" / f"{log_id}.BIN").read_bytes() == (split / "blind" / f"{log_id}.BIN").read_bytes()


def test_sandbox_is_outside_the_repository(split, tmp_path):
    box = build(split, tmp_path)
    assert REPO not in box.resolve().parents
    with pytest.raises(sandbox.SandboxError):
        sandbox.build(split / "blind", "inside", REPO / "agent", root=REPO / "_dropped" / "never")


@pytest.mark.parametrize("plant", ["labels/0123456789ab.json", "manifest.json", "raw/v3-dev-000.BIN",
                                   "logs/v3-dev-000.BIN", "logs/0123456789ab.json", "notes.md"])
def test_check_refuses_a_planted_truth_file(split, tmp_path, plant):
    box = build(split, tmp_path)
    target = box / plant
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("{}")
    with pytest.raises(sandbox.SandboxError):
        sandbox.check(box)


def test_check_refuses_a_raw_log_under_a_blinded_name(split, tmp_path):
    # Raw bytes in the source directory, so the hash list matches and only the byte scan can refuse them.
    (split / "blind" / f"{IDS[0]}.BIN").write_bytes(b"PARM SIM_GPS1_GLTCH_X")
    box = build(split, tmp_path)
    with pytest.raises(sandbox.SandboxError, match="forbidden text"):
        sandbox.check(box)


def test_check_refuses_a_changed_log(split, tmp_path):
    box = build(split, tmp_path)
    (box / "logs" / f"{IDS[0]}.BIN").write_bytes(b"\xa3\x95\x80 changed")
    with pytest.raises(sandbox.SandboxError):
        sandbox.check(box)


def test_baseline_variant_copies_only_the_baseline_findings(split, tmp_path):
    lines = [json.dumps({"log_id": log_id, "tool": "baseline-rules", "secret": "v3-dev-000", "predictions": [
        {"fault_class": "baro", "onset_s": 50.0, "end_s": None, "evidence": "text", "extra": "dropped"}]})
        for log_id in IDS]
    baseline = tmp_path / "baseline.jsonl"
    baseline.write_text("\n".join(lines) + "\n")
    box = build(split, tmp_path, baseline)
    sandbox.check(box, "baseline")
    report = json.loads((box / "baseline" / f"{IDS[0]}.json").read_text())
    assert report == {"detector": "baseline-rules", "findings": [
        {"fault_class": "baro", "onset_s": 50.0, "end_s": None, "evidence": "text"}]}
    with pytest.raises(sandbox.SandboxError):
        sandbox.check(box, "plain")  # a plain sandbox must not hold baseline reports


def test_the_model_gets_no_built_in_tool_and_no_settings(tmp_path):
    args = run_agent.cli_args("plain", tmp_path / "mcp.json", "prompt")
    assert args[args.index("--tools") + 1] == ""  # no Read, no Bash, no web
    assert "--strict-mcp-config" in args and args[args.index("--setting-sources") + 1] == ""
    assert args[args.index("--allowedTools") + 1] == "mcp__flightlog__python"
    assert "--dangerously-skip-permissions" not in args
    with_baseline = run_agent.cli_args("baseline", tmp_path / "mcp.json", "prompt")
    assert with_baseline[with_baseline.index("--allowedTools") + 1] == \
        "mcp__flightlog__python,mcp__flightlog__baseline_report"


def test_the_prompt_holds_no_dataset_facts():
    """EVAL-PLAN.md: no number of faulted runs, no onset range, no duration range, no example."""
    for variant in ("plain", "baseline"):
        text = run_agent.system_prompt(variant).lower()
        for banned in ("20 s to 38", "8 s to 15", "after arming", "v3-", "sim_", "sitl", "simulat", "42", "54",
                       "28 ", "36 ", "exactly one fault", "severity", "mgauss", "byteloss"):
            assert banned not in text, banned


def test_the_child_environment_drops_keys_and_parent_session_variables(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "x")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "kept")
    env = run_agent.child_env()
    assert "ANTHROPIC_API_KEY" not in env and "CLAUDE_CODE_SESSION_ID" not in env
    assert env["CLAUDE_CONFIG_DIR"] == "kept"


def test_parse_answer():
    text = 'Reasoning.\n```json\n{"predictions": [{"fault_class": "baro", "onset_s": 61.5, "end_s": null, ' \
           '"confidence": 0.7, "evidence": "e"}]}\n```'
    predictions, error = run_agent.parse_answer(text)
    assert error is None and predictions[0]["fault_class"] == "baro" and predictions[0]["onset_s"] == 61.5
    assert run_agent.parse_answer('```json\n{"predictions": []}\n```') == ([], None)
    assert run_agent.parse_answer("no answer")[0] is None
    assert run_agent.parse_answer('{"predictions": [{"fault_class": "engine", "onset_s": 1}]}')[0] is None


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="needs bubblewrap (WSL)")
def test_the_jail_cannot_reach_labels_repository_or_network(split, tmp_path):
    """Inside the jail: no /mnt, no home directory, no repository, no label, no network."""
    box = build(split, tmp_path)
    report = sandbox.jail_probe(box, IDS[0], "plain")
    assert report["clean"] and report["interfaces"] == ["lo"]
    assert report["files_outside_usr"] == sorted(
        ["/etc/ld.so.cache", f"/log/{IDS[0]}.BIN"] + [f"/tool/{name}" for name in sandbox.TOOL_FILES])
    assert all(result != "CONNECTED" for result in report["connect_attempts"].values())
    # The other log of the split is not in this jail either: one session, one log.
    assert f"/log/{IDS[1]}.BIN" not in report["files_outside_usr"]
