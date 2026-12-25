"""Tests of the onset diagnostic. The first part uses SYNTHETIC labels written by hand.

The last part pins what the diagnostic says about the published release 2 holdout, and checks
that it leaves the frozen scorecard and protocol files alone.
"""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from triage import evaluate, onset_diagnostic, schema

ROOT = Path(__file__).resolve().parents[1]
HOLDOUT = ROOT / "published/v4/holdout"


def label(log_id, onset=None, end=None, cls="baro", t_arm=40.0, t_end=200.0):
    faults = [] if onset is None else [{"fault_class": cls, "variant": "synthetic", "severity": 2, "params": {},
                                         "onset_s": onset, "end_s": end, "duration_s": end - onset}]
    return {"log_id": log_id, "run_id": f"synthetic-{log_id}", "faults": faults,
            "flight": {"t_arm_s": t_arm, "t_end_s": t_end}}


def record(log_id, *preds):
    return {"schema": schema.PREDICTION_SCHEMA, "log_id": log_id, "tool": "synthetic-tool",
            "predictions": [{"fault_class": c, "onset_s": t} for c, t in preds],
            "cost": {"wall_s": 1.0, "llm_input_tokens": None, "llm_output_tokens": None, "llm_usd": None}}


def narrow_band():
    """Three faults that all start 50 to 53 s after arming and last 6 s, as on the release 2 holdout."""
    return {"a": label("a", 90.0, 96.0, "baro"), "b": label("b", 91.5, 97.5, "compass"),
            "c": label("c", 113.0, 119.0, "gps_glitch", t_arm=60.0), "clean": label("clean")}


def spread_out():
    """Three faults that start 20, 60 and 100 s after arming."""
    return {"a": label("a", 60.0, 66.0, "baro"), "b": label("b", 100.0, 106.0, "compass"),
            "c": label("c", 140.0, 146.0, "gps_glitch"), "clean": label("clean")}


# ---- the strict window ----


@pytest.mark.parametrize("value", ["-3", "nan", "inf"])
def test_invalid_strict_window_is_rejected_before_scoring(value, capsys):
    with pytest.raises(ValueError, match="finite and non-negative"):
        onset_diagnostic.diagnose({}, {}, strict_post_s=float(value))
    with pytest.raises(SystemExit) as error:
        onset_diagnostic.main(["--strict-post", value, "--json"])
    output = capsys.readouterr()
    assert error.value.code == 2 and not output.out
    assert "--strict-post" in output.err and "finite and non-negative" in output.err


def test_zero_strict_post_closes_at_onset():
    strict = onset_diagnostic.strict_labels({"a": label("a", 50, 60)}, 0)
    assert evaluate.window(strict["a"]["faults"][0], 200) == (48, 50)


def test_strict_labels_close_the_window_after_the_onset_and_leave_the_originals_alone():
    labels = narrow_band()
    before = copy.deepcopy(labels)
    strict = onset_diagnostic.strict_labels(labels, 2.0)
    assert labels == before
    fault = strict["a"]["faults"][0]
    assert evaluate.window(fault, 200.0) == (88.0, 92.0)  # onset 90: from 2 s before to 2 s after
    assert evaluate.window(labels["a"]["faults"][0], 200.0) == (88.0, 101.0)  # frozen: to 5 s after the end


@pytest.mark.parametrize("onset,frozen_hit,strict_hit", [
    (87.9, False, False),  # before both windows
    (88.0, True, True),  # the shared early edge
    (92.0, True, True),  # the strict late edge
    (92.1, True, False),  # inside the event, more than 2 s late
    (101.0, True, False),  # 5 s after the true end: the frozen late edge
    (101.1, False, False),
])
def test_a_late_onset_is_a_hit_under_the_frozen_window_and_a_miss_under_the_strict_one(onset, frozen_hit, strict_hit):
    labels = {"a": label("a", 90.0, 96.0)}
    result = onset_diagnostic.diagnose(labels, {"tool": {"a": record("a", ("baro", onset))}})
    row = result["systems"]["tool"]
    assert (row["frozen"]["hits"], row["strict"]["hits"]) == (int(frozen_hit), int(strict_hit))
    # A wrong-time report is a miss and a false report, under either window.
    assert row["strict"]["false_reports"] == 1 - int(strict_hit)
    assert row["strict"]["misses"] == 1 - int(strict_hit)


def test_the_strict_window_width_is_a_parameter():
    labels = {"a": label("a", 90.0, 96.0)}
    systems = {"tool": {"a": record("a", ("baro", 93.0))}}
    assert onset_diagnostic.diagnose(labels, systems, strict_post_s=2.0)["systems"]["tool"]["strict"]["hits"] == 0
    assert onset_diagnostic.diagnose(labels, systems, strict_post_s=3.0)["systems"]["tool"]["strict"]["hits"] == 1


def test_the_wrong_class_is_a_miss_under_both_windows():
    labels = {"a": label("a", 90.0, 96.0)}
    row = onset_diagnostic.diagnose(labels, {"tool": {"a": record("a", ("compass", 90.0))}})["systems"]["tool"]
    assert (row["frozen"]["hits"], row["strict"]["hits"]) == (0, 0)


# ---- the constant-onset baseline ----


def test_one_constant_reaches_every_window_when_all_onsets_fall_in_a_narrow_band():
    labels = narrow_band()
    best = onset_diagnostic.best_constant(labels)
    # Windows after arming: a 48 to 61, b 49.5 to 62.5, c 51 to 64. All three overlap from 51 to 61.
    assert (best["faults"], best["covered"], best["low_s"], best["high_s"], best["offset_s"]) == (3, 3, 51.0, 61.0, 56.0)
    result = onset_diagnostic.diagnose(labels, {})
    constant = result["constant_onset"]["frozen"]
    assert (constant["hits"], constant["misses"], constant["false_reports"], constant["macro_f1"]) == (3, 0, 0, 1.0)
    assert result["frozen_window_requires_timing"] is False


def test_the_strict_window_takes_the_constant_apart_on_the_same_labels():
    result = onset_diagnostic.diagnose(narrow_band(), {})
    strict = result["constant_onset"]["strict"]
    # Strict windows after arming: a 48 to 52, b 49.5 to 53.5, c 51 to 55. All three still share 51 to 52,
    # because these three onsets lie within 3 s of each other.
    assert (strict["covered"], strict["low_s"], strict["high_s"]) == (3, 51.0, 52.0)
    narrower = onset_diagnostic.diagnose(narrow_band(), {}, strict_post_s=0.5)["constant_onset"]["strict"]
    assert (narrower["covered"], narrower["hits"], narrower["false_reports"]) == (2, 2, 1)


def test_no_constant_reaches_faults_that_are_spread_over_the_flight():
    result = onset_diagnostic.diagnose(spread_out(), {})
    constant = result["constant_onset"]["frozen"]
    assert (constant["covered"], constant["hits"], constant["misses"], constant["false_reports"]) == (1, 1, 2, 2)
    assert (constant["low_s"], constant["high_s"]) == (18.0, 31.0)  # the earliest of the equally good ranges
    assert result["frozen_window_requires_timing"] is True


def test_the_reported_coverage_is_what_the_scorer_gives_the_constant():
    for labels in (narrow_band(), spread_out()):
        for strict_post in (0.5, 2.0, 4.0):
            result = onset_diagnostic.diagnose(labels, {}, strict_post_s=strict_post)
            for window in ("frozen", "strict"):
                constant = result["constant_onset"][window]
                assert constant["hits"] == constant["covered"]


def test_windows_that_only_touch_count_as_overlapping():
    # a's window ends 61 s after arming, exactly where b's begins.
    labels = {"a": label("a", 90.0, 96.0), "b": label("b", 103.0, 109.0)}
    best = onset_diagnostic.best_constant(labels)
    assert (best["covered"], best["low_s"], best["high_s"]) == (2, 61.0, 61.0)
    assert onset_diagnostic.diagnose(labels, {})["constant_onset"]["frozen"]["hits"] == 2


def test_a_split_without_faults_has_no_constant():
    result = onset_diagnostic.diagnose({"clean": label("clean")}, {"tool": {"clean": record("clean")}})
    assert result["faults"] == 0
    assert result["constant_onset"]["frozen"] == {"faults": 0, "covered": 0, "low_s": None, "high_s": None, "offset_s": None}
    assert "constant onset" not in onset_diagnostic.markdown(result, "empty")


def test_a_faulted_label_without_an_arm_time_is_refused():
    labels = {"a": label("a", 90.0, 96.0)}
    del labels["a"]["flight"]["t_arm_s"]
    with pytest.raises(schema.SchemaError, match="no flight.t_arm_s"):
        onset_diagnostic.best_constant(labels)


def test_an_open_ended_fault_uses_the_end_of_the_log():
    labels = {"a": label("a", 90.0, 96.0, t_end=150.0)}
    labels["a"]["faults"][0]["end_s"] = None
    best = onset_diagnostic.best_constant(labels)
    assert (best["low_s"], best["high_s"]) == (48.0, 115.0)  # to 5 s after the log end, 150 - 40 + 5


# ---- the published release 2 holdout ----


@pytest.fixture(scope="module")
def holdout():
    labels, systems = onset_diagnostic.load(HOLDOUT)
    return labels, systems, onset_diagnostic.diagnose(labels, systems)


def test_on_the_holdout_one_constant_onset_reaches_all_28_frozen_windows(holdout):
    _, _, result = holdout
    constant = result["constant_onset"]["frozen"]
    assert (constant["faults"], constant["covered"]) == (28, 28)
    assert constant["low_s"] == pytest.approx(50.823) and constant["high_s"] == pytest.approx(53.616)
    assert (constant["hits"], constant["misses"], constant["false_reports"], constant["macro_f1"]) == (28, 0, 0, 1.0)
    assert result["frozen_window_requires_timing"] is False


def test_on_the_holdout_the_strict_window_halves_the_constant_and_keeps_every_model_hit(holdout):
    _, _, result = holdout
    constant = result["constant_onset"]["strict"]
    assert (constant["covered"], constant["hits"], constant["false_reports"]) == (14, 14, 14)
    assert constant["macro_f1"] == pytest.approx(0.5)
    hits = {name: (row["frozen"]["hits"], row["strict"]["hits"]) for name, row in result["systems"].items()}
    assert hits == {"baseline": (12, 10), "claude": (24, 24), "codex": (25, 25), "gemini": (24, 24)}
    for name in ("claude", "codex", "gemini"):
        row = result["systems"][name]
        assert row["strict"] == row["frozen"]  # no model hit depended on the wide window
        assert row["max_abs_onset_error_s"] < 2.0
        assert row["strict"]["hits"] > constant["hits"]


def test_the_frozen_columns_repeat_the_published_scores(holdout):
    labels, systems, result = holdout
    for name, predictions in systems.items():
        overall = evaluate.evaluate(labels, predictions)[0]["overall"]
        assert result["systems"][name]["frozen"] == {"hits": overall["tp"], "misses": overall["fn"],
                                                      "false_reports": overall["fp"], "macro_f1": overall["macro_f1"]}
    scorecard = (ROOT / "results/v2-scorecard.md").read_text(encoding="utf-8")
    for name, shown in (("claude", "| 0.857 | 24 | 4 | 0 |"), ("codex", "| 0.914 | 25 | 3 | 0 |")):
        row = result["systems"][name]["frozen"]
        assert f"| {row['macro_f1']:.3f} | {row['hits']} | {row['misses']} | {row['false_reports']} |" == shown
        assert shown in scorecard


def test_the_diagnostic_reads_the_frozen_files_and_changes_none_of_them(holdout, capsys):
    watched = [ROOT / "results/v2-scorecard.md", ROOT / "results/v2-protocol.sha256",
               *sorted((HOLDOUT / "predictions").glob("*.jsonl")), *sorted((HOLDOUT / "labels").glob("*.json"))]
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in watched}
    assert onset_diagnostic.main([]) == 0
    text = capsys.readouterr().out
    assert onset_diagnostic.main(["--json"]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in watched} == before
    assert printed == json.loads(json.dumps(holdout[2]))
    assert "| true class at one constant onset | 28 | 1.000 | 14 | 0.500 | n/a | n/a |" in text
    assert "falls inside 28 of 28 windows" in text and "falls inside 14 of 28 windows" in text
    assert "It replaces no published score." in text


def test_the_scoring_rule_the_diagnostic_borrows_is_still_the_frozen_one():
    assert (evaluate.PRE_S, evaluate.POST_S) == (2.0, 5.0)
    pinned = dict(reversed(line.split("  ")) for line in
                  (ROOT / "results/v2-protocol.sha256").read_text(encoding="utf-8").splitlines())
    assert hashlib.sha256((ROOT / "triage/evaluate.py").read_bytes()).hexdigest() == pinned["triage/evaluate.py"]
    assert "triage/onset_diagnostic.py" not in pinned  # a post-hoc diagnostic, not part of the protocol
