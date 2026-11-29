"""Tests of the baseline rules on SYNTHETIC logs (tests/synth.py). No simulator data.

Each test writes a hand-made hover log with one changed signal and checks the rule that should
fire, and that no other rule fires.
"""
import pytest

from tests import synth
from triage import baseline, dflog, logread, schema

ONSET, END = 70.0, 80.0


def run(tmp_path, alter=None):
    path = tmp_path / "synthetic.BIN"
    path.write_bytes(dflog.blind(synth.flight(alter=alter))[0])
    record = schema.validate(baseline.triage_file(path))
    return record["predictions"]


def during(time_s):
    return ONSET <= time_s < END


def test_clean_synthetic_log_gives_no_prediction(tmp_path):
    assert run(tmp_path) == []


def one(predictions, fault_class, onset_tolerance=1.0):
    assert [p["fault_class"] for p in predictions] == [fault_class], predictions
    assert abs(predictions[0]["onset_s"] - ONSET) <= onset_tolerance
    return predictions[0]


def test_gps_loss(tmp_path):
    def alter(name, t, v):
        if name == "GPS" and during(t):
            v[1], v[2] = 1, 3
    one(run(tmp_path, alter), "gps_loss")


def test_gps_glitch_out_and_back_is_one_event(tmp_path):
    def alter(name, t, v):
        if name == "GPS" and during(t):
            v[4] += int(6.0 / 111320.0 * 1e7)
    prediction = one(run(tmp_path, alter), "gps_glitch")
    assert abs(prediction["end_s"] - END) <= 1.0


def test_baro_drift_onset_is_walked_back(tmp_path):
    def alter(name, t, v):
        if name == "BARO" and t >= ONSET:
            v[1] += 0.5 * (min(t, END) - ONSET)
    one(run(tmp_path, alter), "baro", onset_tolerance=2.5)


def test_baro_freeze(tmp_path):
    def alter(name, t, v):
        if name == "BARO" and during(t):
            v[1] = 15.0
    one(run(tmp_path, alter), "baro")


def test_compass_offset(tmp_path):
    def alter(name, t, v):
        if name == "MAG" and during(t):
            v[1] += 200
    one(run(tmp_path, alter), "compass")


def test_vibration_and_touchdown_spike_is_ignored(tmp_path):
    def alter(name, t, v):
        if name == "VIBE" and (during(t) or t > 108.0):
            v[3] = 6.0
    one(run(tmp_path, alter), "vibration")


def test_battery_step(tmp_path):
    def alter(name, t, v):
        if name == "BAT" and during(t):
            v[1] = 11.2
    one(run(tmp_path, alter), "battery_sag")


def test_rc_failsafe_record(tmp_path):
    path = tmp_path / "synthetic.BIN"
    writer_bytes = synth.flight()
    extra = synth.Writer()
    extra.add("ERR", ONSET, 5, 1)
    extra.add("ERR", END, 5, 0)
    # Append only the two ERR records (skip the format block the second writer starts with).
    header = len(synth.Writer().bytes())
    path.write_bytes(writer_bytes + extra.bytes()[header:])
    prediction = one(baseline.triage_file(path)["predictions"], "rc_loss")
    assert prediction["end_s"] == pytest.approx(END)


def test_intervals_merges_and_filters():
    import numpy as np
    t = np.arange(0, 10, 0.5)
    mask = (t >= 1) & (t <= 2) | (t >= 3) & (t <= 4) | (t == 9)
    assert baseline.intervals(t, mask, 1.0, merge_gap_s=2.0) == [(1.0, 4.0)]
    assert baseline.intervals(t, mask, 1.0, merge_gap_s=0.0) == [(1.0, 2.0), (3.0, 4.0)]


def test_log_reader_flight_span(tmp_path):
    path = tmp_path / "synthetic.BIN"
    path.write_bytes(synth.flight(arm_s=40.0, end_s=110.0))
    assert logread.load(path).flight_span() == (40.0, 110.0)


def test_selfreport_reads_only_the_autopilot_error_records(tmp_path):
    from triage import selfreport
    path = tmp_path / "synthetic.BIN"
    extra = synth.Writer()
    extra.add("ERR", ONSET, 11, 2)      # GPS glitch
    extra.add("ERR", ONSET + 1, 24, 1)  # EKF primary changed: not mapped to a class
    extra.add("ERR", END, 11, 0)
    header = len(synth.Writer().bytes())

    def alter(name, t, v):  # a vibration that the autopilot does not report
        if name == "VIBE" and during(t):
            v[3] = 6.0
    path.write_bytes(synth.flight(alter=alter) + extra.bytes()[header:])
    predictions = schema.validate(selfreport.triage_file(path))["predictions"]
    assert [(p["fault_class"], p["onset_s"], p["end_s"]) for p in predictions] == [("gps_glitch", ONSET, END)]
