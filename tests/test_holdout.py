import ast
import copy
import hashlib
import json
import re
from collections import Counter

import pytest

from triage import baseline, dflog, holdout, logread, schema
from triage.faults import CLASSES
from triage.manifest import dumps
from triage.model_eval import MODELS
from triage.telemetry_packet import PROMPT, check_blind, render
from triage.v1_audit import report

ROOT = holdout.ROOT
SPLIT = ROOT / "published/v4/holdout"


def test_release_one_rescore():
    assert report() + "\n" == (ROOT / "results/v1-overlap.md").read_text()


def test_holdout_is_disjoint():
    runs = json.loads(holdout.PLAN.read_bytes())["splits"]["holdout"]
    assert dumps(holdout.build()).encode() == holdout.PLAN.read_bytes()
    assert Counter(r["fault"]["class"] if r["fault"] else "clean" for r in runs) == {
        **dict.fromkeys(CLASSES, 4), "clean": 12}
    dev = holdout.development()
    seen_keys = {key for r in dev if r["fault"] for key in r["fault"]["params"]}
    for r in runs:
        if r["fault"]:
            assert set(r["fault"]["params"]) <= seen_keys
    holdout.validate(runs, dev)


@pytest.mark.parametrize(("field", "reason"), [
    ("seed", "repeated seed"), ("cell", "repeated development fault cell"),
    ("params", "in development range: SIM_"), ("onset_after_arm_s", "in development range: onset"),
    ("duration_s", "in development range: duration"), ("wind", "in development range: SIM_WIND_SPD"),
    ("mission", "in development range: side_m"), ("empty", "empty fault parameter map"),
    ("unknown", "unknown fault parameter: SIM_UNKNOWN"),
])
def test_a_single_leaking_dimension_fails(field, reason):
    dev = holdout.development()
    old = next(r for r in dev if r["fault"])
    run = copy.deepcopy(next(r for r in holdout.build()["splits"]["holdout"] if r["fault"]))
    if field == "seed":
        run["seed"] = old["seed"]
    elif field == "cell":
        run["fault"].update({k: old["fault"][k] for k in ("class", "variant", "severity")})
    elif field in ("empty", "unknown"):
        run["fault"]["params"] = {} if field == "empty" else {"SIM_UNKNOWN": 9}
    elif field == "wind":
        run["nuisance"]["SIM_WIND_SPD"] = old["nuisance"]["SIM_WIND_SPD"]
    elif field == "mission":
        run["mission"]["side_m"] = old["mission"]["side_m"]
    else:
        run["fault"][field] = old["fault"][field]
    with pytest.raises(ValueError, match=reason):
        holdout.validate([run], dev)


def test_input_rejects_truth_filename_and_bytes(tmp_path):
    raw = tmp_path / "gps_loss.BIN"
    raw.write_bytes(b"\xa3\x95\x80SIM_RC_FAIL")
    with pytest.raises(ValueError, match="filename"):
        check_blind(raw)
    blind = tmp_path / "0123456789ab.BIN"
    raw.rename(blind)
    with pytest.raises(ValueError, match="unblinded"):
        check_blind(blind)


def test_every_scored_input_and_flight():
    plan = {r["run_id"]: r for r in holdout.build()["splits"]["holdout"]}
    inventory = json.loads((SPLIT / "inventory.json").read_bytes())
    ids = set(inventory)
    assert len(ids) == len(plan) == 40
    assert {p.name for p in (SPLIT / "packets").iterdir()} == {f"{i}.txt" for i in ids}
    assert {p.name for p in (SPLIT / "labels").iterdir()} == {f"{i}.json" for i in ids}
    outputs = {system: schema.read_predictions(SPLIT / "predictions" / f"{system}.jsonl")
               for system in ["baseline", *MODELS]}
    assert all(set(preds) == ids for preds in outputs.values())
    seen = set()
    for i, row in inventory.items():
        path = SPLIT / "packets" / f"{i}.txt"
        label = json.loads((SPLIT / "labels" / f"{i}.json").read_bytes())
        assert label["blinding"]["blinder_sha256"] == hashlib.sha256((ROOT / "triage/dflog.py").read_bytes()).hexdigest()
        run = plan[label["run_id"]]
        seen.add(label["run_id"])
        assert label["log_id"] == i and label["seed"] == run["seed"]
        assert label["nuisance"] == run["nuisance"] and label["mission"] == run["mission"]
        assert label["provenance"]["manifest_sha256"] == hashlib.sha256(holdout.PLAN.read_bytes()).hexdigest()
        assert len(label["faults"]) == int(run["fault"] is not None)
        for f in label["faults"]:
            assert (f["fault_class"], f["variant"], f["params"]) == (
                run["fault"]["class"], run["fault"]["variant"], run["fault"]["params"])
            assert label["flight"]["t_arm_s"] < f["onset_s"] < f["end_s"] <= label["flight"]["t_end_s"]
        prompt = path.read_bytes().decode()
        assert prompt.startswith(PROMPT + "\n")
        header, *lines = prompt[len(PROMPT) + 1:].splitlines()
        assert re.fullmatch(r"ARM [-.\d]+ [-.\d]+", header)
        assert lines[0].startswith("t,GPS0.n,")
        assert all(re.fullmatch(r"[\d.,NA\-]+|ERR [\d.]+ \d+ \d+", line) for line in lines[1:])
        assert not any(s in prompt for s in (i, path.name, run["run_id"], "SIM_", ".BIN"))
        input_hash = hashlib.sha256(prompt.encode()).hexdigest()
        assert input_hash == row["input_sha256"]
        for vendor in MODELS:
            rec = outputs[vendor][i]
            assert rec["input_sha256"] == input_hash and rec["bin_sha256"] == row["evaluated_bin_sha256"]
            assert rec["receipt"]["model"] == rec["tool_version"] == MODELS[vendor]
    assert seen == set(plan)


def test_scorecard_is_current_and_sessions_reconcile():
    from triage.scorecard import report as scorecard
    assert scorecard() == (ROOT / "results/v2-scorecard.md").read_text(encoding="utf-8")
    execution = json.loads((SPLIT / "execution.json").read_bytes())
    ids = set(json.loads((SPLIT / "inventory.json").read_bytes()))
    for vendor in MODELS:
        receipt = execution["systems"][vendor]
        assert receipt["attempted_sessions"] == receipt["accepted_sessions"] + receipt["failed_sessions"]
        assert receipt["accepted_sessions"] == len(ids)
        assert set(receipt["transcript_sha256"]) == ids

def test_local_binary_archive(tmp_path):
    locations = [p for p in (SPLIT / "blind", ROOT / "data/v4/holdout/blind") if p.is_dir()]
    if not locations:
        pytest.skip("optional binary asset is absent")
    inventory = json.loads((SPLIT / "inventory.json").read_bytes())
    notes = json.loads((SPLIT / "execution.json").read_bytes())["receipt_notes"]
    superseded = {tag: notes[f"{tag}_bin_sha256"] for tag in ("v2_0_0", "v2_0_1")}
    assert all(set(digests) == set(inventory) for digests in superseded.values())
    predictions = schema.read_predictions(SPLIT / "predictions/baseline.jsonl")
    for directory in locations:
        assert {p.name for p in directory.iterdir()} == {f"{i}.BIN" for i in inventory}
        for i, row in inventory.items():
            path = directory / f"{i}.BIN"
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() in {digests[i] for digests in superseded.values()}:
                # A v2.0.0 copy still holds the MAV and UART link counters and the DSF logger statistics, a v2.0.1
                # copy still holds DSF, and most end inside a record. Neither is valid model input any more, and
                # blinding it again must remove only those and give exactly the current file.
                with pytest.raises(ValueError, match="simulator truth"):
                    check_blind(path)
                names = [name for *_, name in dflog.records(data)]
                data, dropped = dflog.blind(data)
                assert {k for k, n in dropped.items() if n} - {"unparsed"} == {"link", "link_format"}
                assert dropped["link"] == sum(names.count(kind) for kind in dflog.LINK_TYPES) > 0
                path = tmp_path / f"{i}.BIN"
                path.write_bytes(data)
            assert check_blind(path) == row["bin_sha256"] and len(data) == row["bytes"]
            assert not any(marker in data for marker in (b"FILE", b"storage.bin", b"SIM Hit ground"))
            assert sum(length for _p, _k, length, _n in dflog.records(data)) == len(data)  # no byte is unexplained
            declared = {data[p + 5:p + 9].split(b"\0")[0].decode() for p, kind, _l, _n in dflog.records(data)
                        if kind == dflog.FMT_TYPE}
            assert not declared & (dflog.LINK_TYPES | {"FILE"}) and not any(dflog.is_truth_type(n) for n in declared)
            log = logread.load(path)
            assert render(log).encode() == (SPLIT / "packets" / f"{i}.txt").read_bytes()
            assert baseline.triage(log) == predictions[i]["predictions"]


def pinned_protocol():
    return dict(reversed(line.split("  ")) for line in (ROOT / "results/v2-protocol.sha256").read_text().splitlines())


def test_release_protocol_hashes():
    entries = (ROOT / "results/v2-protocol.sha256").read_text().splitlines()
    files = set()
    for line in entries:
        expected, name = line.split("  ")
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == expected, name
        files.add(name)
    assert len(files) == len(entries)
    assert {"manifest/v4.json", "triage/baseline.py", "triage/evaluate.py", "triage/model_eval.py",
            "triage/telemetry_packet.py", "triage/dflog.py", "triage/seal.py", "triage/holdout.py",
            "triage/schema.py", "triage/faults.py", "triage/logread.py", "triage/scorecard.py",
            "triage/collect_predictions.py"} <= files


def triage_imports(path):
    """The triage modules a source file imports, as repository paths."""
    names = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            names |= {node.module.split(".")[0]} if node.module else {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module == "triage":
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("triage."):
            names.add(node.module.split(".")[1])
        elif isinstance(node, ast.Import):
            names |= {a.name.split(".")[1] for a in node.names if a.name.startswith("triage.")}
    return {f"triage/{n}.py" for n in names if (ROOT / "triage" / f"{n}.py").is_file()}


def test_protocol_hashes_cover_everything_the_hashed_code_runs():
    """No file that the scoring, packet, blinding or sealing code imports or reads may change unhashed (audit SLT-3)."""
    pinned = set(pinned_protocol())
    needed = {"triage/__init__.py", holdout.PLAN.relative_to(ROOT).as_posix(),
              *(f"manifest/{tag}.json" for tag in holdout.ARCHIVE)}
    todo = sorted(n for n in pinned if n.endswith(".py")) + ["triage/scorecard.py", "triage/collect_predictions.py"]
    seen = set()
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            needed.add(name)
            todo.extend(triage_imports(ROOT / name))
    assert sorted(needed - pinned) == []


def test_every_protocol_change_after_release_is_recorded():
    pinned = pinned_protocol()
    notes = json.loads((SPLIT / "execution.json").read_bytes())["receipt_notes"]
    released, changes = notes["release_v2_0_0_protocol_sha256"], notes["protocol_changes_after_v2_0_0"]
    assert set(released) == set(pinned) and set(changes) <= set(pinned)
    for name, digest in pinned.items():
        if name in changes:
            assert digest != released[name], f"{name} is listed as changed but matches v2.0.0"
        else:
            assert digest == released[name], f"{name} changed after v2.0.0 without a note in execution.json"
