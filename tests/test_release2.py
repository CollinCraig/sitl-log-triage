import hashlib
import json
from pathlib import Path

import pytest

from tests import synth
from triage import collect_predictions, generate, holdout, logread, model_eval, schema, seal, telemetry_packet

ROOT = Path(__file__).resolve().parents[1]
SPLIT = ROOT / "published/v4/holdout"


def events(vendor):
    if vendor == "claude":
        return [{"type": "system", "subtype": "init", "model": model_eval.MODELS[vendor]},
                {"type": "result", "result": "answer", "usage": {}}]
    if vendor == "codex":
        return [{"type": "item.completed", "item": {"type": "agent_message", "text": "answer"}},
                {"type": "turn.completed", "usage": {}}]
    return [{"event": "init", "init": {"model": model_eval.MODELS[vendor]}},
            {"event": "result", "result": {"status": "SUCCESS", "response": "answer", "usage": {}}}]


@pytest.mark.parametrize("vendor", model_eval.MODELS)
def test_decode_accepts_completed_session_and_rejects_tool_calls(vendor):
    stream = events(vendor)
    assert model_eval.decode(vendor, stream) == ("answer", {}, model_eval.MODELS[vendor])
    activity = {"codex": {"type": "item.completed", "item": {"type": "command_execution"}},
                "claude": {"type": "assistant", "message": {"content": [{"type": "tool_use"}]}},
                "gemini": {"event": "step_update", "step_update": {"step_type": "tool_call"}}}
    stream.insert(1, activity[vendor])
    with pytest.raises(ValueError, match="unexpected .* (tool|session)"):
        model_eval.decode(vendor, stream)


def test_cli_environment(monkeypatch):
    keys = ["GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTIGRAVITY_TOKEN", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"]
    for key in keys:
        monkeypatch.setenv(key, "test")
    assert not set(keys).intersection(model_eval.child_env())


def test_clean_label_cannot_certify_faulted_raw():
    run = dict(run_id="example", split="holdout", seed=1, mission={}, nuisance={}, fault=None)
    flight = dict(outcome="landed", t_arm_s=40, t_end_s=110, restore={})
    start = [(1, "SIM_RC_FAIL", 0)]
    raw = synth.flight(sim_parms=start)
    label = generate.make_label(run, raw, flight, {}, "0123456789ab")
    seal.check_flight(run, label, raw)
    bad = synth.flight(sim_parms=start + [(60, "SIM_RC_FAIL", 2), (70, "SIM_RC_FAIL", 0)])
    with pytest.raises(ValueError, match="unexpected post-arm parameter change: SIM_RC_FAIL"):
        seal.check_flight(run, label, bad)


def test_seal_rejects_self_consistent_forged_packet(tmp_path):
    path = tmp_path / "0123456789ab.BIN"
    clean, info = generate.blind_checked(synth.flight())
    assert info["blinder_sha256"] == hashlib.sha256((ROOT / "triage/dflog.py").read_bytes()).hexdigest()
    path.write_bytes(clean)
    prompt = telemetry_packet.render(logread.load(path))
    packet = dict(prompt=prompt, input_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                  bin_sha256=telemetry_packet.check_blind(path))
    assert seal.check_packet(path, packet) == prompt.encode()
    packet.update(prompt="forged", input_sha256=hashlib.sha256(b"forged").hexdigest())
    with pytest.raises(ValueError, match="packet differs from rendered binary"):
        seal.check_packet(path, packet)


def test_collect_requires_full_coverage_and_matching_input(tmp_path):
    split, runs, out = (tmp_path / n for n in ("dataset", "runs", "output"))
    (split / "labels").mkdir(parents=True)
    label = next((SPLIT / "labels").glob("*.json"))
    i = label.stem
    (split / "labels" / label.name).write_bytes(label.read_bytes())
    row = json.loads((SPLIT / "inventory.json").read_bytes())[i]
    (split / "inventory.json").write_text(json.dumps({i: row}))
    for vendor in model_eval.MODELS:
        (runs / vendor).mkdir(parents=True)
        rec = schema.read_predictions(SPLIT / "predictions" / f"{vendor}.jsonl")[i]
        (runs / vendor / label.name).write_text(json.dumps(rec))
    collect_predictions.collect(split, runs, out)
    p = runs / "gemini" / label.name
    rec = json.loads(p.read_bytes())
    assert schema.read_predictions(out / "gemini.jsonl")[i] == rec
    rec["input_sha256"] = "wrong"
    p.write_text(json.dumps(rec))
    with pytest.raises(ValueError, match="input digest mismatch"):
        collect_predictions.collect(split, runs, out)
    p.unlink()
    with pytest.raises(ValueError, match="does not cover the full split"):
        collect_predictions.collect(split, runs, out)


def test_a_raw_log_that_cannot_be_blinded_fails_its_run_only():
    raw = synth.flight()
    with pytest.raises(generate.sitl.RunError, match="damaged log"):
        generate.blind_checked(raw[:5000] + b"garbage" + raw[5000:])


DAMAGED = synth.flight()[:5000] + b"garbage" + synth.flight()[5000:]


def test_reblind_goes_on_after_a_refused_log_and_reports_it(tmp_path, capsys):
    split = tmp_path / "pilot"
    for name in ("raw", "blind", "labels"):
        (split / name).mkdir(parents=True)
    for log_id, raw in (("a", DAMAGED), ("b", synth.flight())):
        (split / "raw" / f"run-{log_id}.BIN").write_bytes(raw)
        (split / "blind" / f"{log_id}.BIN").write_bytes(b"old")
        (split / "labels" / f"{log_id}.json").write_text(json.dumps(dict(run_id=f"run-{log_id}", log_id=log_id)))
    args = ["--split", "pilot", "--data", str(tmp_path), "--reblind"]
    assert generate.main(args) == 1
    assert "FAILED a (run-a), old files kept: damaged log" in capsys.readouterr().out
    assert (split / "blind/a.BIN").read_bytes() == b"old" and "blinding" not in json.loads((split / "labels/a.json").read_text())
    assert (split / "blind/b.BIN").read_bytes() == generate.blind_checked(synth.flight())[0]
    (split / "raw/run-a.BIN").write_bytes(synth.flight())
    assert generate.main(args) == 0


@pytest.mark.parametrize("damaged, status", [(True, 1), (False, 0)])
def test_the_holdout_runner_goes_on_after_a_failed_run_and_reports_it(tmp_path, monkeypatch, capsys, damaged, status):
    flown = []

    def generate_run(run, *_args):
        flown.append(run["run_id"])
        generate.blind_checked(DAMAGED if damaged and len(flown) == 1 else synth.Writer().bytes())
        return dict(log_id="x", flight=dict(outcome="landed"))
    monkeypatch.setattr(generate, "generate_run", generate_run)
    monkeypatch.setattr(generate.sitl, "check_dependencies", dict)
    monkeypatch.setattr(generate.sitl, "wall_power_online", lambda: True)
    monkeypatch.setattr(holdout.socket, "if_nameindex", lambda: [(1, "lo")])
    monkeypatch.setattr("subprocess.check_output", lambda *_args, **_kwargs: "commit")
    monkeypatch.setattr(holdout, "ROOT", tmp_path)
    monkeypatch.setattr("sys.argv", ["holdout", "--fly"])
    assert holdout.main() == status
    assert len(flown) == 40 and capsys.readouterr().out.count("FAILED: damaged log") == status
