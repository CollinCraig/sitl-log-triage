"""Tests of the baseline rules on SYNTHETIC logs (tests/synth.py). No simulator data.

Each test writes a hand-made hover log with one changed signal and checks the rule that should
fire, and that no other rule fires.
"""
import struct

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


def test_selfreport_reports_the_same_fault_again_in_the_next_armed_period(tmp_path):
    from triage import selfreport
    log = synth.Writer()
    for arm, records in ((0.0, [(5.0, 1), (6.0, 1)]), (20.0, [(25.0, 1), (27.0, 0)])):
        log.add("ARM", arm + 1.0, 1)
        for when, code in records:
            log.add("ERR", when, 5, code)
        log.add("ARM", arm + 10.0, 0)
        log.add("ERR", arm + 12.0, 5, 1)  # disarmed: not a flight fault
    path = tmp_path / "synthetic.BIN"
    path.write_bytes(log.bytes())
    assert logread.load(path).armed_spans() == [(1.0, 10.0), (21.0, 30.0)]
    predictions = schema.validate(selfreport.triage_file(path))["predictions"]
    # The repeat at 6 s belongs to the event still open from 5 s. The one at 25 s is a new flight's fault.
    assert [(p["fault_class"], p["onset_s"], p["end_s"]) for p in predictions] == [
        ("rc_loss", 5.0, None), ("rc_loss", 25.0, 27.0)]


HEADER = len(synth.Writer().bytes())


def verdict(tmp_path, data):
    path = tmp_path / "synthetic.BIN"
    path.write_bytes(data)
    return schema.validate(baseline.triage_file(path))["predictions"]


def vibrate(name, t, v):
    if name == "VIBE" and during(t):
        v[3] = 6.0


def without(data, name, start):
    """The log without the records of one type from `start` on."""
    out, last = b"", 0
    for pos, _kind, length, kind in dflog.records(data):
        if kind == name and struct.unpack_from("<Q", data, pos + 3)[0] / 1e6 >= start:
            out, last = out + data[last:pos], pos + length
    return out + data[last:]


def test_a_fault_in_a_later_armed_period_is_reported(tmp_path):
    first = synth.Writer()
    first.add("ARM", 20.0, 1)
    first.add("ARM", 21.0, 0)
    single = synth.flight(alter=vibrate)
    expected = verdict(tmp_path, single)
    assert [p["fault_class"] for p in expected] == ["vibration"]
    assert verdict(tmp_path, first.bytes() + single[HEADER:]) == expected
    log = logread.load(tmp_path / "synthetic.BIN")
    assert log.flight_span() == (20.0, 21.0) and log.armed_spans() == [(20.0, 21.0), (40.0, 110.0)]


def test_gps_records_that_stop_before_disarm_are_a_loss(tmp_path):
    predictions = verdict(tmp_path, without(synth.flight(), "GPS", ONSET))
    assert [p["fault_class"] for p in predictions] == ["gps_loss"]
    assert predictions[0]["onset_s"] == pytest.approx(ONSET, abs=0.3) and predictions[0]["end_s"] == 110.0


def test_one_nan_sample_does_not_hide_a_fault(tmp_path):
    def drift(name, t, v):
        if name == "BARO" and t >= ONSET:
            v[1] += min(8.0, 0.5 * (t - ONSET))
        if name == "BARO" and abs(t - 45.0) < 0.01:
            v[1] = float("nan")

    def one_axis(name, t, v):
        vibrate(name, t, v)
        if name == "VIBE" and during(t):
            v[2] = float("nan")
    assert [p["fault_class"] for p in verdict(tmp_path, synth.flight(alter=drift))] == ["baro"]
    assert [p["fault_class"] for p in verdict(tmp_path, synth.flight(alter=one_axis))] == ["vibration"]


def test_one_damaged_byte_does_not_hide_the_rest_of_the_flight(tmp_path):
    data = bytearray(synth.flight(alter=vibrate))
    expected = verdict(tmp_path, bytes(data))
    assert [p["fault_class"] for p in expected] == ["vibration"]
    at = next(pos for pos, _k, _l, name in dflog.records(bytes(data))
              if name == "ATT" and struct.unpack_from("<Q", data, pos + 3)[0] >= 45e6)
    data[at + 2] ^= 0x80  # one bit: a record type that the log does not declare
    assert verdict(tmp_path, bytes(data)) == expected


@pytest.mark.parametrize("kind", ["GPS", "BARO"])
@pytest.mark.parametrize("bit", [22, 24, 40])  # 4 s, 17 s and 13 days
def test_one_damaged_time_is_not_a_fault_and_hides_none(tmp_path, kind, bit):
    for alter in (None, vibrate):
        data = bytearray(synth.flight(alter=alter))
        expected = verdict(tmp_path, bytes(data))
        at = next(pos for pos, _k, _l, name in dflog.records(bytes(data))
                  if name == kind and struct.unpack_from("<Q", data, pos + 3)[0] >= 46e6)
        data[at + 3 + bit // 8] ^= 1 << bit % 8
        assert verdict(tmp_path, bytes(data)) == expected


def test_no_time_of_a_log_in_time_order_is_marked_as_damaged():
    import numpy as np
    assert not logread.stray(np.array([0.0, 0.0, 1.0, 9.0, 9.1, 500.0, 500.0, 501.0, 9000.0])).any()
    assert logread.stray(np.array([1.0, 1.1, 900.0, 1.2, 0.0, 1.3])).tolist() == [False, False, True, False, True, False]
    assert not logread.stray(np.array([])).any() and not logread.stray(np.array([5.0])).any()


def test_a_log_that_pymavlink_refuses_gives_its_own_error(tmp_path):
    data = bytearray(synth.flight())
    at = next(pos for pos, kind, _l, _n in dflog.records(bytes(data))
              if kind == dflog.FMT_TYPE and data[pos + 5:pos + 9] == b"RCIN")
    data[at + 9] = ord("?")
    data += b"\0"  # damaged, so the reader gets a temporary copy, which Windows cannot delete while it is open
    with pytest.raises(Exception, match="Unsupported format char"):
        verdict(tmp_path, bytes(data))


@pytest.mark.parametrize("data", [b"", b"\0" * 4096, synth.Writer().bytes()])
def test_a_log_without_sensor_records_is_refused(tmp_path, data):
    with pytest.raises(ValueError, match="no sensor record"):
        verdict(tmp_path, data)
