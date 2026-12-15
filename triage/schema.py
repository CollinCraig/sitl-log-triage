"""The fixed prediction format every triage tool must write, and its validator.

One JSON object per log, one per line (JSON Lines):

  {"schema": "sitl-triage/prediction/v1",
   "log_id": "09acb922deb3",                 # the blinded file name without .BIN
   "tool": "baseline-rules", "tool_version": "1",
   "predictions": [                           # empty list = "this log is clean"
     {"fault_class": "gps_glitch",            # one of faults.CLASSES
      "onset_s": 73.7,                        # seconds since boot (TimeUS / 1e6), not negative
      "end_s": 86.2,                          # optional, may be null, not before onset_s
      "confidence": 0.8,                      # optional, 0..1
      "evidence": "free text"}],              # optional
   "cost": {"wall_s": 1.9,                    # required: wall time spent on this log, not negative
            "llm_input_tokens": null, "llm_output_tokens": null, "llm_usd": null}}  # optional, not negative

A tool reports one prediction per fault event. Two predictions for the same event count as
one hit and one false alarm.

Every number must be finite. An integer too large for a float (10**400, for example) counts
as not finite. A value outside its range is a SchemaError like any other malformed field, and
read_predictions reports it with the file and the line number.
"""
import json
import math

from .faults import CLASSES

PREDICTION_SCHEMA = "sitl-triage/prediction/v1"


class SchemaError(ValueError):
    pass


def _number(value, what, optional=False, low=None, high=None):
    """Check one number. low and high are inclusive bounds; None means no bound on that side."""
    if value is None and optional:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SchemaError(f"{what} must be a finite number")
    try:
        finite = math.isfinite(value)
    except OverflowError:  # an integer beyond the float range, for example 10**400
        finite = False
    if not finite:
        raise SchemaError(f"{what} must be a finite number")
    if low is not None and high is not None and not low <= value <= high:
        raise SchemaError(f"{what} must be between {low:g} and {high:g}")
    if low is not None and value < low:
        raise SchemaError(f"{what} must not be negative" if low == 0 else f"{what} must not be below {low:g}")


def validate(record):
    if not isinstance(record, dict) or record.get("schema") != PREDICTION_SCHEMA:
        raise SchemaError(f"schema must be {PREDICTION_SCHEMA}")
    for key in ("log_id", "tool"):
        if not isinstance(record.get(key), str) or not record[key]:
            raise SchemaError(f"{key} must be a non-empty string")
    if not isinstance(record.get("predictions"), list):
        raise SchemaError("predictions must be a list")
    for p in record["predictions"]:
        if not isinstance(p, dict) or p.get("fault_class") not in CLASSES:
            raise SchemaError(f"fault_class must be one of {CLASSES}")
        _number(p.get("onset_s"), "onset_s", low=0)
        _number(p.get("end_s"), "end_s", optional=True)
        if p.get("end_s") is not None and p["end_s"] < p["onset_s"]:
            raise SchemaError("end_s must not be before onset_s")
        _number(p.get("confidence"), "confidence", optional=True, low=0, high=1)
    cost = record.get("cost")
    if not isinstance(cost, dict):
        raise SchemaError("cost must be an object")
    _number(cost.get("wall_s"), "cost.wall_s", low=0)
    for key in ("llm_input_tokens", "llm_output_tokens", "llm_usd"):
        _number(cost.get(key), f"cost.{key}", optional=True, low=0)
    return record


def read_predictions(path):
    """Return {log_id: record}. A log id may appear only once."""
    records = {}
    with open(path, encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                record = validate(json.loads(line))
            except ValueError as error:
                # SchemaError and JSONDecodeError are ValueErrors. So is what json.loads raises for an
                # integer with more digits than Python will convert (4300 by default).
                raise SchemaError(f"{path} line {number}: {error}") from None
            if record["log_id"] in records:
                raise SchemaError(f"{path} line {number}: duplicate log_id {record['log_id']}")
            records[record["log_id"]] = record
    return records
