"""Tests of the byte-level log tools. All inputs are SYNTHETIC (tests/synth.py)."""
from pymavlink import DFReader

from tests import synth
from triage import dflog


def types_in(path):
    reader = DFReader.DFReader_binary(str(path))
    seen = {}
    while True:
        m = reader.recv_msg()
        if m is None:
            return seen
        seen[m.get_type()] = seen.get(m.get_type(), 0) + 1


def test_blind_drops_sim_parameters_and_truth_records(tmp_path):
    raw = synth.flight(sim_parms=[(60.0, "SIM_GPS1_ENABLE", 0.0), (70.0, "SIM_GPS1_ENABLE", 1.0)])
    blinded, dropped = dflog.blind(raw)
    assert b"SIM_" in raw and b"SIM_" not in blinded
    assert dropped["parm"] == 3  # SIM_SPEEDUP and the two fault records
    assert dropped["truth"] > 0 and dropped["truth_format"] == 2  # the FMT and the FMTU of SIM
    names = {name for _p, _k, _l, name in dflog.records(blinded)}
    assert "SIM" not in names and {"PARM", "GPS", "XKF4"} <= names
    kept = [name for _p, _l, _t, name, _v in dflog.parm_records(blinded)]
    assert kept == ["WP_SPD"]


def test_blinded_log_is_still_readable_by_pymavlink_and_other_records_are_untouched(tmp_path):
    raw = synth.flight(sim_parms=[(60.0, "SIM_RC_FAIL", 1.0)])
    blinded, _ = dflog.blind(raw)
    (tmp_path / "raw.BIN").write_bytes(raw)
    (tmp_path / "blind.BIN").write_bytes(blinded)
    before, after = types_in(tmp_path / "raw.BIN"), types_in(tmp_path / "blind.BIN")
    assert "SIM" in before and "SIM" not in after
    for kind in ("GPS", "XKF4", "BARO", "VIBE", "BAT", "RCIN", "MSG", "MODE", "ARM"):
        assert before[kind] == after[kind]


def test_blind_of_a_log_without_sim_content_is_identical():
    clean = synth.flight(truth=False)
    stripped, _ = dflog.blind(clean)  # removes SIM_SPEEDUP and the SIM format records
    again, dropped = dflog.blind(stripped)
    assert again == stripped and sum(dropped.values()) == 0


def test_fault_times_come_from_the_parm_records():
    raw = synth.flight(sim_parms=[(1.0, "SIM_BARO_DRIFT", 0.0), (61.5, "SIM_BARO_DRIFT", 0.8),
                                  (61.5, "SIM_BAR2_DRIFT", 0.8), (73.25, "SIM_BARO_DRIFT", 0.0),
                                  (73.3, "SIM_BAR2_DRIFT", 0.0)])
    onset, end = dflog.fault_times(raw, {"SIM_BARO_DRIFT": 0.8, "SIM_BAR2_DRIFT": 0.8})
    assert abs(onset - 61.5) < 1e-6 and abs(end - 73.3) < 1e-6
    assert dflog.fault_times(raw, {"SIM_RC_FAIL": 1}) == (None, None)


def test_records_survives_garbage_and_a_truncated_tail():
    raw = synth.flight()
    damaged = raw[:5000] + b"\x00\x11\x22garbage" + raw[5000:-7]
    count = sum(1 for _ in dflog.records(damaged))
    assert count >= sum(1 for _ in dflog.records(raw)) - 3


def test_fault_times_with_a_very_small_fault_value():
    # A 6 m GPS glitch is about 5.4e-5 degrees. The start-up record with value 0 must not count as the onset.
    glitch = 6.0 / 111320.0
    raw = synth.flight(sim_parms=[(5.4, "SIM_GPS1_GLTCH_X", 0.0), (72.0, "SIM_GPS1_GLTCH_X", glitch),
                                  (86.0, "SIM_GPS1_GLTCH_X", 0.0)])
    onset, end = dflog.fault_times(raw, {"SIM_GPS1_GLTCH_X": round(glitch, 9)})
    assert abs(onset - 72.0) < 1e-6 and abs(end - 86.0) < 1e-6


def test_blind_removes_embedded_files_and_simulator_messages(monkeypatch):
    monkeypatch.setitem(synth.TYPES, "FILE", (83, "<Q64s", "QZ", "TimeUS,Data"))
    writer = synth.Writer()
    writer.add("FMTU", 0, 83, "", "")
    writer.add("FILE", 1, b"@SYS/storage.bin")
    writer.add("FILE", 2, b"embedded continuation")
    writer.add("MSG", 3, "SIM Hit ground at 3.0 m/s")
    writer.add("MSG", 4, "Arming motors")
    raw = writer.bytes()
    clean, _ = dflog.blind(raw)
    for sentinel in (b"FILE", b"storage.bin", b"embedded continuation", b"SIM Hit ground"):
        assert sentinel in raw and sentinel not in clean
    assert b"Arming motors" in clean
    assert all(name not in ("FILE", "FMTU") for _, _, _, name in dflog.records(clean))
