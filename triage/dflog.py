"""Minimal DataFlash (.BIN) byte-level tools: walk records, read PARM, write a blinded copy.

This is deliberately independent of pymavlink: the blinding step must copy every
kept record byte for byte, and the ground-truth times must come from the log itself.

Format: each record is 0xA3 0x95 <type> <body>. Type 128 (FMT, 89 bytes) declares the
type, length, name, field format and field names of every other record type.
"""
import struct

HEAD1, HEAD2, FMT_TYPE, FMT_LEN = 0xA3, 0x95, 128, 89


def records(data):
    """Yield (offset, type, length, name) for every well-formed record. Skip bytes that do not parse."""
    lengths = {FMT_TYPE: FMT_LEN}
    names = {FMT_TYPE: "FMT"}
    pos, size = 0, len(data)
    while pos + 3 <= size:
        if data[pos] != HEAD1 or data[pos + 1] != HEAD2:
            nxt = data.find(bytes([HEAD1, HEAD2]), pos + 1)
            if nxt < 0:
                return
            pos = nxt
            continue
        kind = data[pos + 2]
        length = lengths.get(kind)
        if length is None or pos + length > size:
            # Unknown type or truncated tail: resynchronise on the next header.
            nxt = data.find(bytes([HEAD1, HEAD2]), pos + 2)
            if nxt < 0:
                return
            pos = nxt
            continue
        if kind == FMT_TYPE:
            new_type, new_len = data[pos + 3], data[pos + 4]
            if new_len >= 3:
                lengths[new_type] = new_len
                names[new_type] = data[pos + 5:pos + 9].split(b"\0")[0].decode("ascii", "replace")
        yield pos, kind, length, names.get(kind, "?")
        pos += length


def parm_records(data):
    """Yield (offset, length, time_s, name, value) for every PARM record (TimeUS Q, Name N=char[16], Value f)."""
    for pos, _kind, length, name in records(data):
        if name == "PARM" and length >= 3 + 8 + 16 + 4:
            time_us, raw, value = struct.unpack_from("<Q16sf", data, pos + 3)
            yield pos, length, time_us / 1e6, raw.split(b"\0")[0].decode("ascii", "replace"), value


def blind(data, prefix="SIM_"):
    """Return (blinded bytes, number of dropped records).

    Drops every PARM record whose name starts with `prefix`. Everything else, including
    unparseable bytes between records, is copied unchanged.
    """
    out = bytearray()
    last = 0
    dropped = 0
    for pos, length, _t, name, _v in parm_records(data):
        if name.startswith(prefix):
            out += data[last:pos]
            last = pos + length
            dropped += 1
    out += data[last:]
    return bytes(out), dropped


def fault_times(data, params, tolerance=1e-4):
    """Find when the fault parameters took their fault values and when they left them.

    params: {name: fault value}. Returns (onset_s, end_s or None). The onset is the first
    PARM record that sets any fault parameter to its fault value; the end is the last
    PARM record that sets a fault parameter to a different value after the onset.
    """
    onset = end = None
    for _pos, _len, time_s, name, value in parm_records(data):
        if name not in params:
            continue
        is_fault = abs(value - params[name]) <= tolerance * max(1.0, abs(params[name]))
        if is_fault and onset is None:
            onset = time_s
        elif not is_fault and onset is not None:
            end = time_s
    return onset, end
