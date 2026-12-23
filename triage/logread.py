"""Read the DataFlash records that triage needs into numpy arrays, and print log excerpts.

Times are seconds since autopilot boot (TimeUS / 1e6).
"""
import tempfile
from pathlib import Path

import numpy as np
from pymavlink import DFReader

from . import dflog

# record type -> numeric fields to keep
FIELDS = {
    "XKF3": ["C", "IVN", "IVE", "IVD", "IPN", "IPE", "IPD", "IMX", "IMY", "IMZ", "IYAW"],
    "XKF4": ["C", "SV", "SP", "SH", "SM", "SVT", "FS", "TS", "SS", "GPS"],
    "GPS": ["I", "Status", "NSats", "HDop", "Lat", "Lng", "Alt", "Spd"],
    "BARO": ["I", "Alt"],
    "VIBE": ["IMU", "VibeX", "VibeY", "VibeZ", "Clip"],
    "BAT": ["Inst", "Volt", "Curr"],
    "RCIN": ["C1", "C2", "C3", "C4"],
    "MAG": ["I", "MagX", "MagY", "MagZ", "Health"],
    "POS": ["Lat", "Lng", "Alt", "RelHomeAlt"],
    "CTUN": ["ThO", "DAlt", "Alt", "BAlt", "CRt"],
    "ATT": ["Roll", "Pitch", "Yaw"],
    "MODE": ["ModeNum", "Rsn"],
    "ERR": ["Subsys", "ECode"],
    "EV": ["Id"],
    "ARM": ["ArmState"],
}
HEADER_ONLY = bytes([dflog.HEAD1, dflog.HEAD2, 0])  # stands in for a file without one good record: no data, no error
MODES = {0: "STABILIZE", 2: "ALT_HOLD", 3: "AUTO", 4: "GUIDED", 5: "LOITER", 6: "RTL", 9: "LAND", 17: "BRAKE",
         21: "SMART_RTL"}


class Log:
    def __init__(self, t, v, msgs):
        self.t, self.v, self.msgs = t, v, msgs

    def has(self, kind):
        return kind in self.t and len(self.t[kind]) > 0

    def series(self, kind, field, **where):
        """Return (times, values) of one field, filtered by equality on other fields, e.g. I=0."""
        if not self.has(kind):
            return np.array([]), np.array([])
        mask = np.ones(len(self.t[kind]), dtype=bool)
        for key, value in where.items():
            mask &= self.v[kind][key] == value
        return self.t[kind][mask], self.v[kind][field][mask]

    def at(self, kind, field, when, **where):
        """Last value of a field at or before `when`, or None."""
        times, values = self.series(kind, field, **where)
        index = np.searchsorted(times, when, side="right") - 1
        return None if index < 0 else float(values[index])

    def span(self):
        ends = [(times[0], times[-1]) for times in self.t.values() if len(times)]
        return (min(e[0] for e in ends), max(e[1] for e in ends)) if ends else (0.0, 0.0)

    def flight_span(self):
        """(arm time, disarm time) of the first armed period, else the whole log."""
        times, state = self.series("ARM", "ArmState")
        start, end = self.span()
        armed = times[state > 0]
        if len(armed):
            start = float(armed[0])
            later = times[(state == 0) & (times > start)]
            if len(later):
                end = float(later[0])
        return start, end

    def armed_spans(self):
        """[(arm time, disarm time)] of every armed period in the log, else the whole log as one period.

        One log can hold several flights: with the ArduPilot default LOG_FILE_DSRMROT = 0 the autopilot keeps
        writing the same file after a disarm.
        """
        times, state = self.series("ARM", "ArmState")
        last = self.span()[1]
        spans, start = [], None
        for when, armed in zip(times, state > 0):
            if armed and start is None:
                start = float(when)
            elif not armed and start is not None:
                spans.append((start, float(when)))
                start = None
        if start is not None:
            spans.append((start, last))
        return spans or [self.span()]


def load(path):
    """Read one log. pymavlink stops at the first record of an undeclared type and reports no error, so one damaged
    byte would hide the rest of the flight. dflog.records skips such bytes: read a damaged log from its good records."""
    data = Path(path).read_bytes()
    good = b"".join(data[pos:pos + length] for pos, _kind, length, _name in dflog.records(data))
    if good and good == data:
        return read(path)
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "good.BIN"
        copy.write_bytes(good or HEADER_ONLY)
        return read(copy)


def read(path):
    reader = DFReader.DFReader_binary(str(Path(path)))
    rows = {kind: [] for kind in FIELDS}
    msgs = []
    wanted = list(FIELDS) + ["MSG"]
    while True:
        m = reader.recv_match(type=wanted)
        if m is None:
            break
        kind = m.get_type()
        if kind == "MSG":
            msgs.append((m.TimeUS / 1e6, str(m.Message)))
            continue
        try:
            rows[kind].append((m.TimeUS / 1e6, *[float(getattr(m, f)) for f in FIELDS[kind]]))
        except (AttributeError, TypeError, ValueError):
            continue  # a field this firmware does not log; the rules treat a missing series as "no evidence"
    reader.close()
    t, v = {}, {}
    for kind, data in rows.items():
        array = np.array(data, dtype=float).reshape(len(data), 1 + len(FIELDS[kind]))
        t[kind] = array[:, 0]
        v[kind] = {field: array[:, i + 1] for i, field in enumerate(FIELDS[kind])}
    return Log(t, v, msgs)


def excerpt(log, start, end, step=1.0):
    """A plain-text table of the main signals between two times, plus the autopilot's own messages."""
    def cell(kind, field, when, fmt, **where):
        value = log.at(kind, field, when, **where)
        return "-" if value is None else format(value, fmt)

    header = ("t_s", "mode", "gps", "sats", "velVar", "posVar", "hgtVar", "magVar", "baroAlt", "gpsAlt", "vibeZ",
              "volt", "rc3")
    lines = ["  ".join(f"{h:>7}" for h in header)]
    when = start
    while when <= end + 1e-9:
        mode = log.at("MODE", "ModeNum", when)
        row = (
            f"{when:.1f}", "-" if mode is None else MODES.get(int(mode), str(int(mode))),
            cell("GPS", "Status", when, ".0f", I=0), cell("GPS", "NSats", when, ".0f", I=0),
            cell("XKF4", "SV", when, ".2f", C=0), cell("XKF4", "SP", when, ".2f", C=0),
            cell("XKF4", "SH", when, ".2f", C=0), cell("XKF4", "SM", when, ".2f", C=0),
            cell("BARO", "Alt", when, ".1f", I=0), cell("GPS", "Alt", when, ".1f", I=0),
            cell("VIBE", "VibeZ", when, ".1f", IMU=0), cell("BAT", "Volt", when, ".2f", Inst=0),
            cell("RCIN", "C3", when, ".0f"),
        )
        lines.append("  ".join(f"{c:>7}" for c in row))
        when += step
    for time_s, text in log.msgs:
        if start <= time_s <= end:
            lines.append(f"  MSG {time_s:7.1f}  {text}")
    times, subsys = log.series("ERR", "Subsys")
    _, code = log.series("ERR", "ECode")
    for time_s, s, c in zip(times, subsys, code):
        if start <= time_s <= end:
            lines.append(f"  ERR {time_s:7.1f}  subsystem {int(s)} code {int(c)}")
    return "\n".join(lines)
