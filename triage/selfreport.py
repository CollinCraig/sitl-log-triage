"""Second reference tool: report only what the autopilot itself logged as an error.

Usage: python3 -m triage.selfreport LOG_DIR --out predictions.jsonl

It reads the ERR records of a log and nothing else. It shows how much of the triage task the
flight controller already solves, so the gain of any other tool can be read against it.

ERR subsystem numbers are ArduPilot's LogErrorSubsystem (libraries/AP_Logger/AP_Logger.h).
A record with code 0 means "resolved" and ends the event.
"""
import argparse
import json
import sys
import time
from pathlib import Path

from . import logread, schema

TOOL = "autopilot-self-report"
TOOL_VERSION = "1"

# subsystem -> (fault class, codes that count; None = every non-zero code)
SUBSYSTEMS = {
    3: ("compass", None),        # COMPASS
    5: ("rc_loss", None),        # FAILSAFE_RADIO
    6: ("battery_sag", None),    # FAILSAFE_BATT
    7: ("gps_loss", None),       # FAILSAFE_GPS
    11: ("gps_glitch", {2}),     # GPS, code 2 = glitch
    18: ("baro", None),          # BARO
    29: ("vibration", None),     # FAILSAFE_VIBE
}


def triage(log):
    spans = log.armed_spans()
    times, subsystem = log.series("ERR", "Subsys")
    _, code = log.series("ERR", "ECode")
    open_events, predictions, current = {}, [], None
    for when, s, c in zip(times, subsystem, code):
        entry = SUBSYSTEMS.get(int(s))
        period = next((span for span in spans if span[0] <= when <= span[1]), None)
        if entry is None or period is None:
            continue
        if period != current:  # an event left open by one flight must not hide the next flight's fault
            open_events, current = {}, period
        fault_class, codes = entry
        if int(c) == 0:
            if fault_class in open_events:
                open_events.pop(fault_class)["end_s"] = round(float(when), 2)
        elif (codes is None or int(c) in codes) and fault_class not in open_events:
            prediction = {"fault_class": fault_class, "onset_s": round(float(when), 2), "end_s": None,
                          "evidence": f"ERR subsystem {int(s)} code {int(c)} at {when:.1f} s"}
            open_events[fault_class] = prediction
            predictions.append(prediction)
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
