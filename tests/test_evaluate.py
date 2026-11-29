"""Tests of the scoring maths. Labels and predictions are SYNTHETIC, written by hand here."""
import json

import pytest

from triage import evaluate, schema


def label(log_id, faults=(), t_arm=40.0, t_end=120.0):
    return {"log_id": log_id, "run_id": f"synthetic-{log_id}", "faults": list(faults),
            "flight": {"t_arm_s": t_arm, "t_end_s": t_end}}


def fault(cls, onset, end, severity=2):
    return {"fault_class": cls, "variant": "synthetic", "severity": severity, "params": {}, "onset_s": onset,
            "end_s": end, "duration_s": end - onset}


def record(log_id, *preds, wall=1.0, usd=None):
    return {"schema": schema.PREDICTION_SCHEMA, "log_id": log_id, "tool": "synthetic-tool",
            "predictions": [{"fault_class": c, "onset_s": t} for c, t in preds],
            "cost": {"wall_s": wall, "llm_input_tokens": None, "llm_output_tokens": None, "llm_usd": usd}}


def test_hit_window_and_one_to_one_matching():
    f = fault("gps_glitch", 60.0, 70.0)
    hits, misses, alarms = evaluate.match_log([f], [{"fault_class": "gps_glitch", "onset_s": 58.0}])
    assert len(hits) == 1 and not misses and not alarms
    for onset in (57.9, 75.1):
        hits, misses, alarms = evaluate.match_log([f], [{"fault_class": "gps_glitch", "onset_s": onset}])
        assert not hits and len(misses) == 1 and len(alarms) == 1
    # Two predictions for one fault: the closer one is the hit, the other is a false alarm.
    preds = [{"fault_class": "gps_glitch", "onset_s": 66.0}, {"fault_class": "gps_glitch", "onset_s": 61.0}]
    hits, misses, alarms = evaluate.match_log([f], preds)
    assert hits[0][1]["onset_s"] == 61.0 and [p["onset_s"] for p in alarms] == [66.0]


def test_wrong_class_inside_the_window_is_a_miss_and_a_false_alarm():
    f = fault("baro", 60.0, 70.0)
    hits, misses, alarms = evaluate.match_log([f], [{"fault_class": "gps_glitch", "onset_s": 62.0}])
    assert not hits and misses[0][1][0]["fault_class"] == "gps_glitch" and len(alarms) == 1


def test_metrics_on_a_small_hand_made_split():
    labels = {
        "a": label("a", [fault("gps_glitch", 60, 70)]),
        "b": label("b", [fault("gps_glitch", 60, 70)]),
        "c": label("c", [fault("baro", 60, 70, severity=3)]),
        "d": label("d"),
        "e": label("e"),
    }
    predictions = {
        "a": record("a", ("gps_glitch", 61.0)),                    # hit, onset error +1
        "b": record("b"),                                          # miss
        "c": record("c", ("gps_glitch", 63.0), ("baro", 59.0)),    # hit (-1) and a wrong-class false alarm
        "d": record("d", ("vibration", 80.0), usd=0.5),            # false alarm on a clean run
        "e": record("e", wall=3.0),
    }
    metrics, cases = evaluate.evaluate(labels, predictions)
    glitch, baro = metrics["per_class"]["gps_glitch"], metrics["per_class"]["baro"]
    assert (glitch["tp"], glitch["fp"], glitch["fn"]) == (1, 1, 1)
    assert glitch["precision"] == 0.5 and glitch["recall"] == 0.5
    assert (baro["tp"], baro["fp"], baro["fn"]) == (1, 0, 0)
    assert metrics["per_class"]["vibration"]["fp"] == 1 and metrics["per_class"]["vibration"]["recall"] is None
    overall = metrics["overall"]
    assert (overall["tp"], overall["fp"], overall["fn"]) == (2, 2, 1)
    assert overall["onset_error"]["median_abs_s"] == 1.0 and overall["onset_error"]["mean_signed_s"] == 0.0
    clean = metrics["clean_runs"]
    assert clean["logs"] == 2 and clean["logs_with_any_prediction"] == 1 and clean["false_alarm_log_rate"] == 0.5
    assert clean["false_alarms_per_flight_minute"] == pytest.approx(1 * 60 / 160)
    assert metrics["cost"]["wall_s_per_log_mean"] == pytest.approx(7.0 / 5)
    assert metrics["cost"]["llm_usd_total"] == 0.5 and metrics["cost"]["llm_usd_per_log"] == 0.1
    assert metrics["confusion"]["gps_glitch"] == {"gps_glitch": 1, "nothing": 1}
    assert len(cases["misses"]) == 1 and len(cases["false_alarms"]) == 2
    assert "gps_glitch" in evaluate.metrics_markdown(metrics, "synthetic")


def test_predictions_must_cover_exactly_the_split():
    with pytest.raises(schema.SchemaError):
        evaluate.evaluate({"a": label("a")}, {})
    with pytest.raises(schema.SchemaError):
        evaluate.evaluate({"a": label("a")}, {"a": record("a"), "zz": record("zz")})


def test_wilson_interval():
    low, high = evaluate.wilson(0, 2)
    assert low == 0.0 and 0.6 < high < 0.7
    assert evaluate.wilson(0, 0) == (None, None)


def test_prediction_schema_rejects_bad_records(tmp_path):
    good = record("a", ("gps_glitch", 61.0))
    schema.validate(good)
    for change in ({"schema": "other"}, {"predictions": [{"fault_class": "aliens", "onset_s": 1}]},
                   {"predictions": [{"fault_class": "baro", "onset_s": float("nan")}]}, {"cost": {}}, {"log_id": ""}):
        with pytest.raises(schema.SchemaError):
            schema.validate({**good, **change})
    path = tmp_path / "p.jsonl"
    path.write_text(json.dumps(good) + "\n" + json.dumps(good) + "\n", encoding="utf-8")
    with pytest.raises(schema.SchemaError):
        schema.read_predictions(path)


def test_paired_bootstrap_separates_a_better_tool_from_an_equal_one():
    from triage import compare
    classes = ["gps_glitch", "baro", "compass", "vibration"]
    labels, perfect, blind_tool = {}, {}, {}
    for i in range(24):
        log_id = f"s{i:02d}"
        cls = classes[i % 4]
        labels[log_id] = label(log_id, [fault(cls, 60, 70)] if i < 20 else [])
        perfect[log_id] = record(log_id, *([(cls, 61.0)] if i < 20 else []))
        blind_tool[log_id] = record(log_id, *([(cls, 61.0)] if i < 20 and i % 4 == 0 else []))
    better = compare.compare(labels, blind_tool, perfect, resamples=300)
    assert better["candidate_beats_baseline"] and better["difference_ci95"][0] > 0
    same = compare.compare(labels, perfect, perfect, resamples=300)
    assert not same["candidate_beats_baseline"] and same["macro_f1_difference"] == 0
