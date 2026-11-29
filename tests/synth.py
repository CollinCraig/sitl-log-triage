"""SYNTHETIC FIXTURES. Nothing here comes from a simulator or a vehicle.

A tiny DataFlash writer that produces .BIN bytes with hand-made signals, so the blinding step,
the log reader and the baseline rules can be tested without SITL. The record layouts follow the
real names but carry only the fields the tools read.
"""
import struct

HEAD = b"\xa3\x95"
# name: (type id, struct format after the header, DataFlash format string, field names)
TYPES = {
    "PARM": (64, "<Q16sf", "QNf", "TimeUS,Name,Value"),
    "FMTU": (65, "<QB16s16s", "QBNN", "TimeUS,FmtType,UnitIds,MultIds"),
    "GPS": (66, "<QBBBfiiff", "QBBBfLLff", "TimeUS,I,Status,NSats,HDop,Lat,Lng,Alt,Spd"),
    "XKF4": (67, "<QBfffffHHIH", "QBfffffHHIH", "TimeUS,C,SV,SP,SH,SM,SVT,FS,TS,SS,GPS"),
    "XKF3": (68, "<QBffffffffff", "QBffffffffff", "TimeUS,C,IVN,IVE,IVD,IPN,IPE,IPD,IMX,IMY,IMZ,IYAW"),
    "BARO": (69, "<QBf", "QBf", "TimeUS,I,Alt"),
    "VIBE": (70, "<QBfffI", "QBfffI", "TimeUS,IMU,VibeX,VibeY,VibeZ,Clip"),
    "BAT": (71, "<QBff", "QBff", "TimeUS,Inst,Volt,Curr"),
    "RCIN": (72, "<QHHHH", "QHHHH", "TimeUS,C1,C2,C3,C4"),
    "MAG": (73, "<QBhhhB", "QBhhhB", "TimeUS,I,MagX,MagY,MagZ,Health"),
    "POS": (74, "<Qiiff", "QLLff", "TimeUS,Lat,Lng,Alt,RelHomeAlt"),
    "CTUN": (75, "<Qfffff", "Qfffff", "TimeUS,ThO,DAlt,Alt,BAlt,CRt"),
    "ATT": (76, "<Qfff", "Qfff", "TimeUS,Roll,Pitch,Yaw"),
    "MODE": (77, "<QBB", "QBB", "TimeUS,ModeNum,Rsn"),
    "ERR": (78, "<QBB", "QBB", "TimeUS,Subsys,ECode"),
    "EV": (79, "<QB", "QB", "TimeUS,Id"),
    "ARM": (80, "<QB", "QB", "TimeUS,ArmState"),
    "MSG": (81, "<Q64s", "QZ", "TimeUS,Message"),
    "SIM": (82, "<Qfff", "Qfff", "TimeUS,Roll,Pitch,Yaw"),
}


def _pad(text, size):
    return text.encode("ascii").ljust(size, b"\0")


class Writer:
    def __init__(self):
        self.out = bytearray()
        self.out += HEAD + bytes([128]) + struct.pack("<BB4s16s64s", 128, 89, b"FMT\0", _pad("BBnNZ", 16),
                                                      _pad("Type,Length,Name,Format,Columns", 64))
        for name, (kind, fmt, df_format, columns) in TYPES.items():
            self.out += HEAD + bytes([128]) + struct.pack("<BB4s16s64s", kind, 3 + struct.calcsize(fmt), _pad(name, 4),
                                                          _pad(df_format, 16), _pad(columns, 64))

    def add(self, name, time_s, *values):
        kind, fmt, _df, _columns = TYPES[name]
        values = [_pad(v, 16 if name != "MSG" else 64) if isinstance(v, str) else v for v in values]
        self.out += HEAD + bytes([kind]) + struct.pack(fmt, int(time_s * 1e6), *values)

    def bytes(self):
        return bytes(self.out)


def flight(arm_s=40.0, end_s=110.0, alter=None, sim_parms=(), truth=True):
    """A plain 10 Hz hover log. `alter(name, time_s, values)` may change the values of any record.

    sim_parms: [(time_s, name, value)] PARM records, as the generator's fault injection would leave.
    """
    w = Writer()
    w.add("FMTU", 0.0, TYPES["SIM"][0], "s---", "F---")
    w.add("PARM", 1.0, "SIM_SPEEDUP", 1.0)
    w.add("PARM", 1.0, "WP_SPD", 5.0)
    for time_s, name, value in sim_parms:
        w.add("PARM", time_s, name, value)

    def emit(name, time_s, *values):
        values = list(values)
        if alter:
            values = alter(name, time_s, values) or values
        w.add(name, time_s, *values)

    w.add("MODE", arm_s - 1, 4, 2)
    w.add("ARM", arm_s, 1)
    w.add("MSG", arm_s, "Arming motors")
    steps = int((end_s - arm_s) * 10)
    for i in range(steps):
        t = arm_s + i / 10.0
        alt = min(15.0, max(0.0, (t - arm_s) * 2.0))
        emit("XKF4", t, 0, 0.05, 0.04, 0.03, 0.02, 0.01, 0, 0, 0, 0)
        emit("XKF3", t, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0, -3.0, 1.0, 0.5)
        emit("BARO", t, 0, alt + 0.1 * ((i * 7) % 5 - 2) / 2)
        emit("VIBE", t, 0, 0.2, 0.2, 0.3, 0)
        emit("CTUN", t, 0.35, alt, alt, alt, 0.0)
        emit("ATT", t, 0.0, 0.0, 90.0)
        if i % 2 == 0:
            emit("GPS", t, 0, 6, 10, 1.2, -353632610, 1491652300, 584.0 + alt, 0.0)
            emit("BAT", t, 0, 12.4, 15.0)
            emit("RCIN", t, 1500, 1500, 1000, 1500)
            emit("POS", t, -353632610, 1491652300, 584.0 + alt, alt)
            emit("MAG", t, 0, 230, 50, -520, 1)
        if truth and i % 5 == 0:
            w.add("SIM", t, 0.0, 0.0, 90.0)
    w.add("ARM", end_s, 0)
    w.add("MSG", end_s, "Disarming motors")
    return w.bytes()
