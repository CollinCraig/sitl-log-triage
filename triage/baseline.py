"""Rule-based baseline: a short list of fixed thresholds on signals of one DataFlash log.

Usage: python3 -m triage.baseline LOG_DIR --out predictions.jsonl
       python3 -m triage.baseline one.BIN            (prints the predictions of one log)

The rules read only the log they are given. They never read labels. Every threshold is a
named constant below. The thresholds were chosen with the 12 pilot logs and their labels open
(see README), so results on the pilot split are in-sample.

Rules, all applied while the vehicle is armed:

  gps_loss     GPS fix status below 3D for GPS_LOSS_MIN_S, or no GPS record for GPS_GAP_S,
               also between arming and the first record and between the last record and disarming.
  gps_glitch   The GPS position moves between two fixes by GPS_JUMP_M more than its own
               reported speed allows.
  baro         (drift) Barometer altitude minus GPS altitude leaves its take-off value by
               BARO_DRIFT_M for BARO_DRIFT_MIN_S. (freeze) The barometer altitude repeats
               exactly the same value for BARO_FREEZE_S.
  compass      The measured field strength leaves its take-off value by MAG_FIELD_MGAUSS, or
               the EKF magnetometer test ratio (XKF4.SM) exceeds MAG_RATIO, for MAG_MIN_S.
  vibration    Any axis of VIBE exceeds VIBE_MS2 for VIBE_MIN_S, outside take-off and landing.
  battery_sag  The pack voltage falls by BATT_DROP_V within BATT_DROP_WINDOW_S.
  rc_loss      The autopilot logs a radio failsafe (ERR subsystem 5, code 1).

"Take-off value" means the median over REFERENCE_S seconds that start REFERENCE_DELAY_S after
arming. The rules assume the sensors are healthy then. Every armed period of the log is checked.
A log without any record that the rules read is refused: it is not evidence of a clean flight.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from . import logread, schema

TOOL = "baseline-rules"
TOOL_VERSION = "1"

REFERENCE_DELAY_S = 3.0
REFERENCE_S = 10.0
GPS_FIX_3D = 3
GPS_LOSS_MIN_S = 0.3
GPS_GAP_S = 1.0
GPS_JUMP_M = 2.0
BARO_DRIFT_M = 1.5
BARO_DRIFT_MIN_S = 1.0
BARO_DRIFT_ONSET_M = 0.6
BARO_SMOOTH_S = 1.0
BARO_FREEZE_S = 1.0
MAG_FIELD_MGAUSS = 30.0
MAG_RATIO = 0.5
MAG_MIN_S = 0.5
VIBE_MS2 = 1.5
VIBE_MIN_S = 1.0
VIBE_SKIP_AFTER_ARM_S = 3.0
VIBE_SKIP_BEFORE_DISARM_S = 4.0
BATT_DROP_V = 0.5
BATT_DROP_WINDOW_S = 1.0
MERGE_GAP_S = 5.0
ERR_FAILSAFE_RADIO = 5
METRES_PER_DEG = 111_320.0


def intervals(times, mask, min_s, merge_gap_s=MERGE_GAP_S):
    """Return [(start, end)] where `mask` holds for at least min_s. Intervals closer than merge_gap_s are joined."""
    found = []
    start = None
    for i, flag in enumerate(mask):
        if flag and start is None:
            start = i
        if start is not None and (not flag or i == len(mask) - 1):
            last = i if flag else i - 1
            found.append((float(times[start]), float(times[last])))
            start = None
    merged = []
    for a, b in found:
        if merged and a - merged[-1][1] <= merge_gap_s:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    return [(a, b) for a, b in merged if b - a >= min_s]


def window(times, values, start, end):
    mask = (times >= start) & (times <= end)
    return times[mask], values[mask]


def reference(times, values, arm):
    _, ref = window(times, values, arm + REFERENCE_DELAY_S, arm + REFERENCE_DELAY_S + REFERENCE_S)
    ref = ref[np.isfinite(ref)]  # one NaN sample would make every comparison with the reference false
    return float(np.median(ref)) if len(ref) else None


def running_median(times, values, span_s):
    if len(times) < 3:
        return values
    step = float(np.median(np.diff(times)))
    half = max(1, int(round(span_s / max(step, 1e-3) / 2)))
    padded = np.pad(values, half, mode="edge")
    windows = [padded[i:i + 2 * half + 1] for i in range(len(values))]
    return np.array([np.median(w[np.isfinite(w)]) if np.isfinite(w).any() else np.nan for w in windows])


def rule_gps_loss(log, arm, end):
    t, status = window(*log.series("GPS", "Status", I=0), arm, end)
    found = [(a, b, f"GPS fix status below 3D from {a:.1f} s to {b:.1f} s")
             for a, b in intervals(t, status < GPS_FIX_3D, GPS_LOSS_MIN_S)]
    if len(t):
        edges = np.concatenate([[arm], t, [end]])
        gaps = np.diff(edges)
        for i in np.nonzero(gaps > GPS_GAP_S)[0]:
            found.append((float(edges[i]), float(edges[i + 1]), f"no GPS record for {gaps[i]:.1f} s"))
    elif end - arm > GPS_GAP_S:
        found.append((arm, end, "no GPS record while armed"))
    return found


def rule_gps_glitch(log, arm, end):
    t, lat = window(*log.series("GPS", "Lat", I=0), arm, end)
    _, lng = window(*log.series("GPS", "Lng", I=0), arm, end)
    _, speed = window(*log.series("GPS", "Spd", I=0), arm, end)
    _, status = window(*log.series("GPS", "Status", I=0), arm, end)
    if len(t) < 3:
        return []
    north = (lat - lat[0]) * METRES_PER_DEG
    east = (lng - lng[0]) * METRES_PER_DEG * np.cos(np.radians(lat[0]))
    dt = np.diff(t)
    excess = np.hypot(np.diff(north), np.diff(east)) - np.maximum(speed[1:], speed[:-1]) * dt
    jump = (excess > GPS_JUMP_M) & (status[1:] >= GPS_FIX_3D) & (status[:-1] >= GPS_FIX_3D) & (dt <= GPS_GAP_S)
    times = t[1:][jump]
    sizes = excess[jump]
    # A glitch is one jump out and, if it ends, one jump back. Pair them when they are less than 60 s apart.
    found, i = [], 0
    while i < len(times):
        if i + 1 < len(times) and times[i + 1] - times[i] <= 60.0:
            found.append((float(times[i]), float(times[i + 1]),
                          f"GPS position jumped {sizes[i]:.1f} m beyond its speed at {times[i]:.1f} s "
                          f"and {sizes[i + 1]:.1f} m at {times[i + 1]:.1f} s"))
            i += 2
        else:
            found.append((float(times[i]), None, f"GPS position jumped {sizes[i]:.1f} m beyond its speed at {times[i]:.1f} s"))
            i += 1
    return found


def rule_baro(log, arm, end, gps_bad):
    t, baro = window(*log.series("BARO", "Alt", I=0), arm, end)
    found = []
    if len(t) < 3:
        return found
    # Freeze: exactly repeated values. A working barometer has noise in the last digits.
    same = np.concatenate([[False], np.diff(baro) == 0.0])
    for a, b in intervals(t, same, BARO_FREEZE_S, merge_gap_s=0.0):
        found.append((a, b, f"barometer altitude repeated the same value from {a:.1f} s to {b:.1f} s"))
    # Drift: compare with GPS altitude where the GPS has a 3D fix.
    tg, gps_alt = log.series("GPS", "Alt", I=0)
    _, status = log.series("GPS", "Status", I=0)
    good = status >= GPS_FIX_3D
    if good.sum() >= 3:
        difference = baro - np.interp(t, tg[good], gps_alt[good])
        ref = reference(t, difference, arm)
        if ref is not None:
            deviation = running_median(t, difference - ref, BARO_SMOOTH_S)
            usable = np.ones(len(t), dtype=bool)
            for a, b, _ in gps_bad:  # GPS altitude is stale during a GPS outage
                usable &= ~((t >= a - 1.0) & (t <= (b if b is not None else end) + 3.0))
            frozen = np.zeros(len(t), dtype=bool)
            for a, b, _ in found:
                frozen |= (t >= a) & (t <= b + 1.0)
            for a, b in intervals(t, (np.abs(deviation) > BARO_DRIFT_M) & usable & ~frozen, BARO_DRIFT_MIN_S):
                # The alarm comes late on a slow drift. Walk back to where the deviation was still small.
                before = np.nonzero((t < a) & (np.abs(deviation) < BARO_DRIFT_ONSET_M))[0]
                onset = float(t[before[-1]]) if len(before) else a
                peak = float(np.max(np.abs(window(t, deviation, a, b)[1])))
                found.append((onset, b, f"barometer altitude left GPS altitude by up to {peak:.1f} m from {onset:.1f} s"))
    return found


def rule_compass(log, arm, end):
    t, mx = window(*log.series("MAG", "MagX", I=0), arm, end)
    _, my = window(*log.series("MAG", "MagY", I=0), arm, end)
    _, mz = window(*log.series("MAG", "MagZ", I=0), arm, end)
    spans = []
    if len(t) >= 3:
        field = np.sqrt(mx ** 2 + my ** 2 + mz ** 2)
        ref = reference(t, field, arm)
        if ref is not None:
            spans += intervals(t, np.abs(field - ref) > MAG_FIELD_MGAUSS, MAG_MIN_S)
    tr, ratio = window(*log.series("XKF4", "SM", C=0), arm, end)
    if len(tr) >= 3:
        spans += intervals(tr, ratio > MAG_RATIO, MAG_MIN_S)
    spans.sort()
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1] + MERGE_GAP_S:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return [(a, b, f"compass field strength or EKF magnetometer test ratio out of range from {a:.1f} s to {b:.1f} s")
            for a, b in merged]


def rule_vibration(log, arm, end):
    start, stop = arm + VIBE_SKIP_AFTER_ARM_S, end - VIBE_SKIP_BEFORE_DISARM_S
    t, x = window(*log.series("VIBE", "VibeX", IMU=0), start, stop)
    _, y = window(*log.series("VIBE", "VibeY", IMU=0), start, stop)
    _, z = window(*log.series("VIBE", "VibeZ", IMU=0), start, stop)
    if len(t) < 3:
        return []
    worst = np.fmax(np.fmax(x, y), z)  # fmax: a NaN axis must not hide the other two
    return [(a, b, f"vibration up to {float(np.max(window(t, worst, a, b)[1])):.1f} m/s/s from {a:.1f} s to {b:.1f} s")
            for a, b in intervals(t, worst > VIBE_MS2, VIBE_MIN_S)]


def rule_battery_sag(log, arm, end):
    t, volt = window(*log.series("BAT", "Volt", Inst=0), arm, end)
    if len(t) < 3:
        return []
    step = float(np.median(np.diff(t)))
    lag = max(1, int(round(BATT_DROP_WINDOW_S / max(step, 1e-3))))
    drop = np.zeros(len(volt))
    drop[lag:] = volt[:-lag] - volt[lag:]
    found = []
    for a, b in intervals(t, drop > BATT_DROP_V, 0.0):
        first = np.nonzero((t >= a - BATT_DROP_WINDOW_S) & (np.concatenate([[0.0], -np.diff(volt)]) > BATT_DROP_V / 2))[0]
        onset = float(t[first[0]]) if len(first) else a
        later = np.nonzero((t > onset) & (volt >= volt[max(0, np.searchsorted(t, onset) - 1)] - BATT_DROP_V / 2))[0]
        found.append((onset, float(t[later[0]]) if len(later) else None,
                      f"pack voltage fell by {float(np.max(window(t, drop, a, b)[1])):.1f} V at {onset:.1f} s"))
    return found


def rule_rc_loss(log, arm, end):
    t, subsystem = log.series("ERR", "Subsys")
    _, code = log.series("ERR", "ECode")
    found = []
    for when, s, c in zip(t, subsystem, code):
        if int(s) == ERR_FAILSAFE_RADIO and arm <= when <= end:
            if int(c) != 0:
                found.append((float(when), None, f"autopilot logged a radio failsafe at {when:.1f} s"))
            elif found and found[-1][1] is None:
                found[-1] = (found[-1][0], float(when), found[-1][2])
    return found


def triage(log):
    """Return the list of predictions for one loaded log, over all its armed periods."""
    if not any(log.has(kind) for kind in ("GPS", "BARO", "MAG", "XKF4", "VIBE", "BAT", "ERR")):
        raise ValueError("no sensor record in the log: cannot tell a clean flight from a damaged file")
    predictions = [p for arm, end in log.armed_spans() for p in triage_period(log, arm, end)]
    return sorted(predictions, key=lambda p: p["onset_s"])


def triage_period(log, arm, end):
    """Return the predictions for one armed period."""
    gps_loss = rule_gps_loss(log, arm, end)
    results = {
        "gps_loss": gps_loss,
        "gps_glitch": rule_gps_glitch(log, arm, end),
        "baro": rule_baro(log, arm, end, gps_loss),
        "compass": rule_compass(log, arm, end),
        "vibration": rule_vibration(log, arm, end),
        "battery_sag": rule_battery_sag(log, arm, end),
        "rc_loss": rule_rc_loss(log, arm, end),
    }
    predictions = []
    for fault_class, found in results.items():
        for onset, stop, evidence in found:
            predictions.append({"fault_class": fault_class, "onset_s": round(onset, 2),
                                "end_s": None if stop is None else round(stop, 2), "evidence": evidence})
    return predictions


def triage_file(path):
    started = time.perf_counter()
    predictions = triage(logread.load(path))
    return {"schema": schema.PREDICTION_SCHEMA, "log_id": Path(path).stem, "tool": TOOL, "tool_version": TOOL_VERSION,
            "predictions": predictions,
            "cost": {"wall_s": round(time.perf_counter() - started, 3), "llm_input_tokens": None,
                     "llm_output_tokens": None, "llm_usd": None}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", type=Path, help="one .BIN file, or a directory of blinded .BIN files")
    parser.add_argument("--out", type=Path, help="predictions file (JSON Lines); default: print")
    args = parser.parse_args(argv)
    paths = sorted(args.path.glob("*.BIN")) if args.path.is_dir() else [args.path]
    if not paths:
        print(f"no .BIN files in {args.path}", file=sys.stderr)
        return 2
    lines = [json.dumps(schema.validate(triage_file(path))) for path in paths]
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {len(lines)} predictions to {args.out}")
    else:
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
