"""Minimal DataFlash (.BIN) byte-level tools: walk records, read PARM, write a blinded copy.

This is deliberately independent of pymavlink: the blinding step must copy every
kept record byte for byte, and the ground-truth times must come from the log itself.

Format: each record is 0xA3 0x95 <type> <body>. Type 128 (FMT, 89 bytes) declares the
type, length, name, field format and field names of every other record type.
"""
import struct

HEAD1, HEAD2, FMT_TYPE, FMT_LEN = 0xA3, 0x95, 128, 89
# Bytes of each DataFlash format character (ArduPilot libraries/AP_Logger/LogStructure.h; g is a 2-byte float).
FORMAT_SIZES = {"a": 64, "b": 1, "B": 1, "h": 2, "H": 2, "i": 4, "I": 4, "f": 4, "d": 8, "g": 2, "n": 4, "N": 16,
                "Z": 64, "c": 2, "C": 2, "e": 4, "E": 4, "L": 4, "M": 1, "q": 8, "Q": 8}


def declared_length(fmt):
    """Record length that the format string of an FMT record implies, or None with an unknown format character."""
    sizes = [FORMAT_SIZES.get(chr(c)) for c in fmt.split(b"\0")[0]]
    return None if None in sizes else 3 + sum(sizes)


def records(data, strict=False):
    """Yield (offset, type, length, name) for every well-formed record. Skip bytes that do not parse.

    A record cut off at the end of the log ends the walk: its payload is not searched for more records. After any
    other bytes that do not parse, the next header can be a real one or two payload bytes that look like one. The
    walk goes on from there, which suits reading a damaged log, but with strict=True it raises ValueError. So does a
    declaration whose length differs from its format string: a wrong length puts later headers in the wrong place.

    FMT itself is always 89 bytes. A record that declares anything else for type 128 is damaged and is skipped.
    """
    lengths = {FMT_TYPE: FMT_LEN}
    names = {FMT_TYPE: "FMT"}
    pos, size = 0, len(data)
    while pos + 3 <= size:
        kind = data[pos + 2] if data[pos] == HEAD1 and data[pos + 1] == HEAD2 else None
        length = lengths.get(kind)
        if length is None:
            nxt = data.find(bytes([HEAD1, HEAD2]), pos + (1 if kind is None else 2))
            if nxt < 0:
                return
            if strict:
                raise ValueError(f"damaged log: cannot tell where the record after byte {pos} starts")
            pos = nxt
            continue
        if pos + length > size:
            return
        if kind == FMT_TYPE:
            new_type, new_len = data[pos + 3], data[pos + 4]
            name = data[pos + 5:pos + 9].split(b"\0")[0].decode("ascii", "replace")
            if new_type == FMT_TYPE and (new_len, name) != (FMT_LEN, "FMT"):
                pos += length
                continue
            if strict and new_len != declared_length(data[pos + 9:pos + 25]):
                raise ValueError(f"damaged log: the length of record type {name!r} does not match its format")
            if new_len >= 3:
                lengths[new_type] = new_len
                names[new_type] = name
        yield pos, kind, length, names.get(kind, "?")
        pos += length


def parm_records(data):
    """Yield (offset, length, time_s, name, value) for every PARM record (TimeUS Q, Name N=char[16], Value f)."""
    for pos, _kind, length, name in records(data):
        if name == "PARM" and length >= 3 + 8 + 16 + 4:
            time_us, raw, value = struct.unpack_from("<Q16sf", data, pos + 3)
            yield pos, length, time_us / 1e6, raw.split(b"\0")[0].decode("ascii", "replace"), value


def is_truth_type(name):
    """Record types that hold simulator truth (SIM, SIM2, ...). A real vehicle log has none of them."""
    return name.startswith("SIM")


# Ground-station link counters. MAV counts the MAVLink packets received on each channel and UART the
# bytes received on each serial port, so both count the fault injector's PARAM_SET packets
# (triage/sitl.py set_param) and show when a fault starts and ends. DSF counts the blocks and bytes the
# logger itself wrote, the removed PARM records included, so written minus remaining records shows the same.
# No scored system reads them.
LINK_TYPES = frozenset({"MAV", "UART", "DSF"})


def blind(data, parm_prefix="SIM_", drop_type=is_truth_type):
    """Return (blinded bytes, {reason: number of dropped records}).

    Drops (1) every PARM record whose name starts with `parm_prefix`: these record the fault
    injection itself; (2) every record of a simulator-truth type, with the FMT and FMTU records
    that declare it; (3) embedded files and simulator ground-contact messages; (4) every record of a
    link-counter type (LINK_TYPES), with the FMT and FMTU records that declare it; (5) every run of bytes
    that is not a whole record of a declared type ("unparsed"), because nothing can show that it holds no
    truth: a raw log usually ends inside a record, and that record can be a SIM2. Every other record is
    copied unchanged. Raises ValueError for a log damaged before its end, where bytes of a truth record could
    pass for a record of another type.
    """
    out = bytearray()
    last = 0
    dropped = {"parm": 0, "truth": 0, "truth_format": 0, "link": 0, "link_format": 0, "unparsed": 0}
    truth_ids = set()
    link_ids = set()
    for pos, kind, length, name in records(data, strict=True):
        dropped["unparsed"] += pos > last
        last = pos + length
        reason = None
        if kind == FMT_TYPE:
            declared = data[pos + 5:pos + 9].split(b"\0")[0].decode("ascii", "replace")
            if declared == "FILE" or drop_type(declared):
                truth_ids.add(data[pos + 3])
                reason = "truth_format"
            elif declared in LINK_TYPES:
                link_ids.add(data[pos + 3])
                reason = "link_format"
        elif kind in truth_ids:
            reason = "truth"
        elif kind in link_ids:
            reason = "link"
        elif name == "FMTU" and length >= 12 and data[pos + 11] in truth_ids:
            reason = "truth_format"
        elif name == "FMTU" and length >= 12 and data[pos + 11] in link_ids:
            reason = "link_format"
        elif name == "MSG" and b"SIM Hit ground" in data[pos + 11:pos + length]:
            reason = "sim_msg"
        elif name == "PARM" and b"FILE" in data[pos + 11:pos + 27]:
            # Omit file-logging configuration as well so the public asset can be byte-scanned.
            reason = "file_config"
        elif name == "PARM" and data[pos + 11:pos + 27].startswith(parm_prefix.encode()):
            reason = "parm"
        if reason:
            dropped[reason] = dropped.get(reason, 0) + 1
        else:
            out += data[pos:last]
    dropped["unparsed"] += len(data) > last
    return bytes(out), dropped


def change_times(data, baseline, after_s=0.0, tolerance=1e-5):
    """Find when any fault parameter left its earlier value and when the last one came back.

    baseline: {name: value before the fault}. Only PARM records later than after_s count (the
    log also lists every parameter once when logging starts). Returns (onset_s, end_s or None):
    the onset is the first record that sets a fault parameter to a value other than its baseline;
    the end is the last record that sets one back to its baseline, and is None while any fault
    parameter is still away from its baseline at the end of the log. Works for a step and for a ramp.
    """
    onset = end = None
    away = set()
    for _pos, _len, time_s, name, value in parm_records(data):
        if name not in baseline or time_s <= after_s:
            continue
        if abs(value - baseline[name]) > tolerance * abs(baseline[name]) + 1e-12:
            away.add(name)
            if onset is None:
                onset = time_s
        elif onset is not None and name in away:
            away.discard(name)
            end = time_s
    return onset, (end if not away else None)


def fault_times(data, params, tolerance=1e-5):
    """Find when the fault parameters took their fault values and when they left them.

    params: {name: fault value}. Returns (onset_s, end_s or None). The onset is the first
    PARM record that sets any fault parameter to its fault value; the end is the last
    PARM record that sets a fault parameter to a different value after the onset.
    """
    onset = end = None
    for _pos, _len, time_s, name, value in parm_records(data):
        if name not in params:
            continue
        # Relative tolerance: a 6 m GPS glitch is 5e-5 degrees, which an absolute tolerance would confuse with 0.
        is_fault = abs(value - params[name]) <= tolerance * abs(params[name])
        if is_fault and onset is None:
            onset = time_s
        elif not is_fault and onset is not None:
            end = time_s
    return onset, end
