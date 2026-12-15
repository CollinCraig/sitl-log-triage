"""Tests of the prediction validator. Every record here is SYNTHETIC, written by hand."""
import json
import sys
from pathlib import Path

import pytest

from triage import schema

ROOT = Path(__file__).resolve().parents[1]
HUGE = 10 ** 400  # an integer no float can hold


def record(**prediction):
    """One valid record with one prediction. Keyword arguments replace or add prediction fields."""
    return {"schema": schema.PREDICTION_SCHEMA, "log_id": "a", "tool": "synthetic-tool",
            "predictions": [{"fault_class": "baro", "onset_s": 60.0, **prediction}],
            "cost": {"wall_s": 1.0, "llm_input_tokens": None, "llm_output_tokens": None, "llm_usd": None}}


def with_cost(**cost):
    changed = record()
    changed["cost"].update(cost)
    return changed


@pytest.mark.parametrize("bad,message", [
    (record(onset_s=HUGE), "onset_s must be a finite number"),
    (record(onset_s=-HUGE), "onset_s must be a finite number"),
    (record(end_s=HUGE), "end_s must be a finite number"),
    (record(confidence=HUGE), "confidence must be a finite number"),
    (with_cost(wall_s=HUGE), "cost.wall_s must be a finite number"),
    (with_cost(llm_input_tokens=HUGE), "cost.llm_input_tokens must be a finite number"),
    (with_cost(llm_usd=-HUGE), "cost.llm_usd must be a finite number"),
])
def test_an_integer_too_large_for_a_float_is_a_schema_error_not_a_crash(bad, message):
    with pytest.raises(schema.SchemaError, match=message):
        schema.validate(bad)


@pytest.mark.parametrize("bad,message", [
    (record(confidence=7), "confidence must be between 0 and 1"),
    (record(confidence=1.0000001), "confidence must be between 0 and 1"),
    (record(confidence=-0.1), "confidence must be between 0 and 1"),
    (record(end_s=59.999), "end_s must not be before onset_s"),
    (record(onset_s=5.0, end_s=-1.0), "end_s must not be before onset_s"),
    (record(onset_s=-1e9), "onset_s must not be negative"),
    (record(onset_s=-0.001), "onset_s must not be negative"),
    (with_cost(wall_s=-1.0), "cost.wall_s must not be negative"),
    (with_cost(llm_input_tokens=-5), "cost.llm_input_tokens must not be negative"),
    (with_cost(llm_output_tokens=-1), "cost.llm_output_tokens must not be negative"),
    (with_cost(llm_usd=-0.01), "cost.llm_usd must not be negative"),
])
def test_out_of_range_fields_are_rejected(bad, message):
    with pytest.raises(schema.SchemaError, match=message):
        schema.validate(bad)


@pytest.mark.parametrize("bad", [
    record(onset_s=True), record(onset_s="60"), record(onset_s=None), record(onset_s=float("inf")),
    record(end_s=float("nan")), record(end_s="61"), record(confidence=False), record(confidence="high"),
    with_cost(wall_s=None), with_cost(llm_usd=float("-inf")),
])
def test_values_that_are_not_finite_numbers_are_still_rejected(bad):
    with pytest.raises(schema.SchemaError, match="must be a finite number"):
        schema.validate(bad)


@pytest.mark.parametrize("good", [
    record(),
    record(onset_s=0), record(onset_s=0.0),  # the log starts at boot
    record(end_s=60.0),  # an event with no measurable length
    record(end_s=None), record(confidence=None),
    record(confidence=0), record(confidence=1), record(confidence=0.5),
    record(onset_s=10 ** 15, end_s=10 ** 15 + 1),  # a large integer a float can still hold
    record(evidence="free text"),
    with_cost(wall_s=0, llm_input_tokens=0, llm_output_tokens=0, llm_usd=0.0),
    with_cost(llm_input_tokens=77255, llm_output_tokens=3155, llm_usd=1.25),
])
def test_values_at_the_edges_of_their_ranges_are_accepted(good):
    assert schema.validate(good) is good


def test_only_the_bad_prediction_of_a_record_matters():
    good = record()
    good["predictions"].append({"fault_class": "compass", "onset_s": 80.0, "end_s": 70.0})
    with pytest.raises(schema.SchemaError, match="end_s must not be before onset_s"):
        schema.validate(good)


@pytest.mark.parametrize("line,message", [
    (json.dumps(record(confidence=7)), "confidence must be between 0 and 1"),
    (json.dumps(record(end_s=1.0)), "end_s must not be before onset_s"),
    (json.dumps(record(onset_s=-1e9)), "onset_s must not be negative"),
    (json.dumps(record()).replace("60.0", "1" + "0" * 400), "onset_s must be a finite number"),
    ("{not json", "Expecting property name"),
])
def test_a_bad_line_in_a_predictions_file_is_reported_with_its_line_number(tmp_path, line, message):
    path = tmp_path / "predictions.jsonl"
    good = record()
    good["log_id"] = "first"
    path.write_text(json.dumps(good) + "\n\n" + line + "\n", encoding="utf-8")
    with pytest.raises(schema.SchemaError, match=f"predictions.jsonl line 3: .*{message}"):
        schema.read_predictions(path)


def test_an_integer_with_more_digits_than_python_converts_is_reported_with_its_line_number(tmp_path):
    # json.loads raises a plain ValueError for this, not a JSONDecodeError.
    digits = sys.get_int_max_str_digits() + 1 if hasattr(sys, "get_int_max_str_digits") else 5000
    path = tmp_path / "predictions.jsonl"
    path.write_text(json.dumps(record()).replace("60.0", "9" * digits) + "\n", encoding="utf-8")
    with pytest.raises(schema.SchemaError, match="predictions.jsonl line 1: "):
        schema.read_predictions(path)


def test_every_published_predictions_file_passes_the_stricter_validator():
    files = sorted((ROOT / "published").glob("*/*/predictions/*.jsonl"))
    assert len(files) == 12
    assert sum(len(schema.read_predictions(path)) for path in files) == 520
