"""Tests of the byte-level log tools. All inputs are SYNTHETIC (tests/synth.py)."""
import random
import statistics
import struct

import pytest
from pymavlink import DFReader

from tests import synth
from triage import dflog, logread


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


# Ground-station link counters with ArduPilot's field layouts (MAV: per-channel packet counters; UART: per-port byte rates).
LINK = {"MAV": (84, "<QBHHHBHHI", "QBHHHBHHI", "TimeUS,chan,txp,rxp,rxdp,flags,ss,tf,mgs"),
        "UART": (85, "<QBfff", "QBfff", "TimeUS,I,Tx,Rx,RxDp")}
HEARTBEAT_BYTES, PARAM_SET_BYTES = 21, 35  # MAVLink 2 frames: 9- and 23-byte payloads plus 12 bytes of framing
VIBRATION = {"SIM_ACC2_RND": 9.8, "SIM_VIB_FREQ_X": 82.0, "SIM_VIB_FREQ_Y": 82.0, "SIM_VIB_FREQ_Z": 82.0}
INJECTION = [(60.2, VIBRATION), (66.0, dict.fromkeys(VIBRATION, 0.0))]  # onset and end, as triage/sitl.py sends them


def link_flight(injections=(), link=True):
    """A 1 Hz GCS heartbeat seen through the MAV and UART counters, with one PARAM_SET packet per injected parameter.

    The injector's PARM records are in the log too, as in a real run. With link=False the same log has no
    link-counter records and no FMT or FMTU for them.
    """
    w = synth.Writer()
    if link:
        for name, (kind, fmt, df_format, columns) in LINK.items():
            w.out += synth.HEAD + bytes([128]) + struct.pack(
                "<BB4s16s64s", kind, 3 + struct.calcsize(fmt), synth._pad(name, 4), synth._pad(df_format, 16),
                synth._pad(columns, 64))
            w.add("FMTU", 0.0, kind, "s" + "-" * (len(df_format) - 1), "F" + "-" * (len(df_format) - 1))
    w.add("ARM", 40.0, 1)
    received = 0
    for second in range(41, 111):
        sent = [(t, params) for t, params in injections if second - 1 < t <= second]
        for t, params in sent:
            for name, value in params.items():
                w.add("PARM", t, name, value)
        w.add("BARO", float(second), 0, 10.0)
        if link:
            packets = sum(len(params) for _t, params in sent)
            received += 1 + packets
            w.out += synth.HEAD + bytes([LINK["MAV"][0]]) + struct.pack(
                LINK["MAV"][1], second * 10**6, 0, 3 * (second - 40), received, 0, 0, 255, 0, 0)
            w.out += synth.HEAD + bytes([LINK["UART"][0]]) + struct.pack(
                LINK["UART"][1], second * 10**6, 0, 60.0, HEARTBEAT_BYTES + PARAM_SET_BYTES * packets, 0.0)
    w.add("ARM", 111.0, 0)
    return w.bytes()


def counter_cheat(data):
    """Read only the MAV channel 0 packet counter and the UART 0 byte rate. Return the times of unexplained traffic.

    No sensor record and no label: every interval with more traffic than the usual heartbeat is reported.
    """
    packets, rx_bytes = [], []
    for pos, _kind, _length, name in dflog.records(data):
        if name == "MAV":
            time_us, chan, _txp, rxp = struct.unpack_from("<QBHH", data, pos + 3)
            if chan == 0:
                packets.append((time_us / 1e6, rxp))
        elif name == "UART":
            time_us, instance, _tx, rx = struct.unpack_from("<QBff", data, pos + 3)
            if instance == 0:
                rx_bytes.append((time_us / 1e6, rx))
    found = set()
    steps = [(t1, (n1 - n0) % 65536) for (_t0, n0), (t1, n1) in zip(packets, packets[1:])]
    if steps:
        usual = statistics.median(n for _t, n in steps)
        found |= {t for t, n in steps if n > usual}
    if rx_bytes:
        usual = statistics.median(b for _t, b in rx_bytes)
        found |= {t for t, b in rx_bytes if b > usual}
    return sorted(found)


def test_blind_drops_link_counter_records_and_their_formats_and_nothing_else():
    raw = link_flight(INJECTION)
    blinded, dropped = dflog.blind(raw)
    assert blinded == dflog.blind(link_flight(INJECTION, link=False))[0]
    assert dropped["link"] == 2 * 70 and dropped["link_format"] == 4  # one FMT and one FMTU for each type
    assert not {name for *_, name in dflog.records(blinded)} & {"MAV", "UART", "FMTU"}
    assert dflog.blind(blinded) == (blinded, dict.fromkeys(dropped, 0))


def test_blinded_link_log_is_readable_and_keeps_the_sensor_records(tmp_path):
    raw = link_flight(INJECTION)
    (tmp_path / "raw.BIN").write_bytes(raw)
    (tmp_path / "blind.BIN").write_bytes(dflog.blind(raw)[0])
    before, after = types_in(tmp_path / "raw.BIN"), types_in(tmp_path / "blind.BIN")
    assert before["MAV"] == before["UART"] == 70 and not {"MAV", "UART"} & set(after)
    assert before["BARO"] == after["BARO"] and before["ARM"] == after["ARM"]


def test_a_counter_only_detector_finds_the_injection_before_blinding_and_nothing_after():
    faulted, clean = link_flight(INJECTION), link_flight()
    onset, end = INJECTION[0][0], INJECTION[1][0]
    # The fixture carries the leak: the counters alone place the onset inside the scoring window.
    found = counter_cheat(faulted)
    assert found == [61.0, 66.0] and onset - 2 <= found[0] <= end + 5
    assert counter_cheat(clean) == []
    # After blinding the faulted and the clean flight give the detector the same nothing.
    assert counter_cheat(dflog.blind(faulted)[0]) == counter_cheat(dflog.blind(clean)[0]) == []


def logger_flight(injections=()):
    """A 10 Hz log with the logger's own statistics once a second: DSF counts every record written since the last one."""
    fmt, kind = "<QIHIIII", 86
    w = synth.Writer()
    w.out += synth.HEAD + bytes([128]) + struct.pack(
        "<BB4s16s64s", kind, 3 + struct.calcsize(fmt), synth._pad("DSF", 4), synth._pad("QIHIIII", 16),
        synth._pad("TimeUS,Dp,Blk,Bytes,FMn,FMx,FAv", 64))
    w.add("ARM", 40.0, 1)
    mark = len(w.out)
    for tick in range(400, 1100):
        t = tick / 10
        for when, params in injections:
            if t <= when < t + 0.1:
                for name, value in params.items():
                    w.add("PARM", when, name, value)
        w.add("BARO", t, 0, 10.0)
        w.add("SIM", t, 0.0, 0.0, 90.0)
        if tick % 10 == 9:
            size = 3 + struct.calcsize(fmt)
            written = bytes(w.out[mark:])
            count = sum(1 for _ in dflog.records(synth.Writer().bytes() + written)) - len(synth.TYPES) - 1
            mark = len(w.out)
            w.out += synth.HEAD + bytes([kind]) + struct.pack(
                fmt, int(t * 1e6), 0, count + 1, len(written) + size, 0, 0, 0)
    w.add("ARM", 110.0, 0)
    return w.bytes()


def logger_cheat(data):
    """Compare what the logger says it wrote with the records that are left. Return the times that stand out."""
    rows, left = [], 0
    for pos, _kind, length, name in dflog.records(data):
        if name == "DSF":
            time_us, _dropped, _blocks, written = struct.unpack_from("<QIHI", data, pos + 3)
            rows.append((time_us / 1e6, written - left - length))
            left = 0
        elif name not in ("FMT", "ARM"):
            left += length
    usual = statistics.median(n for _t, n in rows) if rows else 0
    return [t for t, n in rows if n > usual]


def test_logger_statistics_do_not_show_the_removed_records():
    raw = logger_flight(INJECTION)
    onset, end = INJECTION[0][0], INJECTION[1][0]
    leaking, _dropped = dflog.blind(raw.replace(b"DSF\0", b"DSX\0"))  # the same log with DSF kept
    assert logger_cheat(leaking.replace(b"DSX\0", b"DSF\0")) == [60.9, 66.9]
    assert onset - 2 <= 60.9 <= end + 5
    blinded, dropped = dflog.blind(raw)
    assert dropped["link"] == 70 and dropped["link_format"] == 1
    assert logger_cheat(blinded) == logger_cheat(dflog.blind(logger_flight())[0]) == []


SIM_ID = synth.TYPES["SIM"][0]


@pytest.mark.parametrize("kept", [3, 11, 22])
def test_blind_drops_a_truth_record_cut_off_at_the_end_of_the_log(kept):
    """A raw log usually ends inside a record. Twelve of the 40 holdout logs ended inside a SIM2 record."""
    raw = synth.flight()
    cut = synth.HEAD + bytes([SIM_ID]) + struct.pack("<Qfff", 110_100_000, 1.5, 2.5, 90.0)
    blinded, dropped = dflog.blind(raw + cut[:kept])
    assert blinded == dflog.blind(raw)[0] and dropped["unparsed"] == 1


EMBEDDED = 105.878947  # as microseconds this time holds the bytes A3 95 4F, the header of an EV record


def test_a_cut_off_truth_record_is_not_searched_for_records():
    writer = synth.Writer()
    clean = dflog.blind(writer.bytes())[0]
    writer.add("SIM", EMBEDDED, 1.0, 2.0, 3.0)
    raw = writer.bytes()
    assert synth.HEAD + bytes([synth.TYPES["EV"][0]]) in raw[-20:]
    for cut in range(1, 23):
        assert dflog.blind(raw[:-cut])[0] == clean
        assert "EV" not in {name for *_, name in dflog.records(raw[:-cut])}


def declaration_of(raw, kind):
    return next(p for p, k, _l, _n in dflog.records(bytes(raw)) if k == dflog.FMT_TYPE and raw[p + 3] == kind)


def test_blind_refuses_a_log_whose_truth_declaration_is_damaged():
    writer = synth.Writer()
    writer.add("SIM", EMBEDDED, 1.0, 2.0, 3.0)
    raw = bytearray(writer.bytes())
    raw[declaration_of(raw, SIM_ID) + 2] ^= 0x80  # one bit: the SIM record is still there but no longer declared
    with pytest.raises(ValueError, match="damaged log"):
        dflog.blind(bytes(raw))
    assert "EV" in {name for *_, name in dflog.records(bytes(raw))}  # why: a tolerant walk finds a false record


@pytest.mark.parametrize("offset, value", [
    (4, 3), (4, 22), (4, 24),  # the length of a SIM record is 23
    (9, ord("?")), (9, ord("I")),  # the first format character: unknown, and one of another size
])
def test_blind_refuses_a_declaration_whose_length_does_not_match_its_format(offset, value):
    writer = synth.Writer()
    writer.add("SIM", EMBEDDED, 1.0, 2.0, 3.0)
    raw = bytearray(writer.bytes())
    raw[declaration_of(raw, SIM_ID) + offset] = value
    for data in (bytes(raw), bytes(raw[:-1])):
        with pytest.raises(ValueError, match="does not match its format"):
            dflog.blind(data)


def test_the_format_sizes_are_those_of_pymavlink():
    assert dflog.FORMAT_SIZES == {c: struct.calcsize("<" + s) for c, (s, _m, _t) in DFReader.FORMAT_TO_STRUCT.items()}


def test_blind_refuses_garbage_between_records_and_drops_it_after_the_last():
    raw = synth.flight()
    at = [pos for pos, *_ in dflog.records(raw)][500]
    with pytest.raises(ValueError, match="damaged log"):
        dflog.blind(raw[:at] + b"garbage" + raw[at:])
    assert dflog.blind(raw + b"garbage")[0] == dflog.blind(raw)[0]


@pytest.mark.parametrize("length", [0, 3, 81, 255])
def test_a_damaged_declaration_of_fmt_does_not_change_the_framing(tmp_path, length):
    raw = synth.flight()
    damaged = bytearray(raw)
    damaged[4] = length  # the first record declares FMT itself
    damaged = bytes(damaged)
    assert list(dflog.records(damaged, strict=True)) == list(dflog.records(raw))[1:]
    assert dflog.blind(damaged)[0] == dflog.blind(raw)[0][89:]
    (tmp_path / "raw.BIN").write_bytes(raw)
    (tmp_path / "damaged.BIN").write_bytes(damaged)
    before, after = logread.load(tmp_path / "raw.BIN"), logread.load(tmp_path / "damaged.BIN")
    assert {kind: len(times) for kind, times in after.t.items()} == {kind: len(times) for kind, times in before.t.items()}


def damage(data, rnd):
    """The log after one to six random bit flips, cuts, insertions, repeats and changes to its declarations."""
    data = bytearray(data)
    for _ in range(rnd.randint(1, 6)):
        at, size, kind = rnd.randrange(len(data)), rnd.randint(1, 300), rnd.randrange(6)
        if kind == 0:
            data[at] ^= 1 << rnd.randrange(8)
        elif kind == 1:
            del data[at:at + size]
        elif kind == 2:
            data[at:at] = rnd.randbytes(size)
        elif kind == 3:
            source = rnd.randrange(len(data))
            data[at:at] = data[source:source + size]
        elif kind == 4:
            del data[len(data) // 2 + at // 2:]
        else:
            data[rnd.randrange(89 * (len(synth.TYPES) + 1))] = rnd.randrange(256)
    return bytes(data)


def test_a_damaged_log_is_blinded_completely_or_refused():
    base = synth.flight(end_s=46.0, sim_parms=[(43.0, "SIM_RC_FAIL", 1.0), (45.0, "SIM_RC_FAIL", 0.0)])
    originals = {base[p:p + length] for p, _k, length, name in dflog.records(base) if not dflog.is_truth_type(name)}
    refused = 0
    for seed in range(300):
        damaged = damage(base, random.Random(seed)) if seed % 3 else base[:-seed - 1]
        try:
            blinded, _dropped = dflog.blind(damaged)
        except ValueError:
            refused += 1
            continue
        left = list(dflog.records(blinded, strict=True))
        assert sum(length for _p, _k, length, _n in left) == len(blinded), seed  # whole declared records only
        assert not any(dflog.is_truth_type(name) or name in dflog.LINK_TYPES for *_, name in left), seed
        assert not any(name.startswith("SIM_") for *_, name, _v in dflog.parm_records(blinded)), seed
        assert dflog.blind(blinded)[0] == blinded, seed
        if not seed % 3:  # only cut short, so every record that is left is one of the original records
            assert {blinded[p:p + length] for p, _k, length, _n in left} <= originals, seed
    assert 100 < refused < 200
