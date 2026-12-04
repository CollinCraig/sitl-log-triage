"""One fixed numeric view per blinded DataFlash file for all language models."""
import argparse
import hashlib
import json
import math
import re
import time
from pathlib import Path

import numpy as np

from . import dflog, logread
from .faults import CLASSES

PROMPT = """Diagnose the flight using only the following measured telemetry. It may be clean.
Report discrete fault events and the first observable onset in seconds since boot. Avoid
counting a recovery as a new event. Return only JSON of the form {"predictions":[]}, or put
objects with fault_class, onset_s (number) and evidence (brief string) in that array.
Allowed classes: """ + ", ".join(CLASSES) + """. Each CSV row summarizes [t,t+1) seconds.
Channels are means unless marked otherwise. NA means no samples. ERR rows give exact
time, subsystem, and error code. ARM times bracket the flight. Use no tools."""
# Only numeric flight observables. Neither a path nor a label is accepted by render().
SERIES = [
    ("GPS", 0, ["Status", "NSats", "Alt", "Spd"]), ("BARO", 0, ["Alt"]), ("BARO", 1, ["Alt"]),
    ("VIBE", 0, ["VibeZ"]), ("VIBE", 1, ["VibeZ"]), ("MAG", 0, ["MagX", "MagY", "MagZ"]),
    ("MAG", 1, ["MagX", "MagY", "MagZ"]), ("XKF4", 0, ["SP", "SH", "SM"]),
    ("XKF3", 0, ["IPN", "IPE", "IPD", "IMY"]), ("BAT", 0, ["Volt", "Curr"]),
    ("RCIN", None, ["C3"]), ("CTUN", None, ["ThO", "Alt"]), ("ATT", None, ["Roll", "Pitch", "Yaw"]),
]
INSTANCE = {"GPS": "I", "BARO": "I", "VIBE": "IMU", "MAG": "I", "XKF3": "C", "XKF4": "C", "BAT": "Inst"}


def render(log):
    arm, end = log.flight_span()
    bins = np.arange(math.floor(arm) - 2, math.ceil(end) + 1)
    cols, names = [], []
    for kind, instance, fields in SERIES:
        where = {} if instance is None else {INSTANCE[kind]: instance}
        for field in fields:
            times, values = log.series(kind, field, **where)
            edges = np.searchsorted(times, bins)
            if kind == "GPS" and field == "Status":
                names.append("GPS0.n")
                cols.append(np.diff(edges))
            names.append(f"{kind}{'' if instance is None else instance}.{field}")
            cols.append([np.mean(values[a:b]) if a < b else np.nan for a, b in zip(edges, edges[1:])])
    rows = [PROMPT, f"ARM {arm:.2f} {end:.2f}", ",".join(["t"] + names)]
    for t, row in zip(bins, zip(*cols)):
        rows.append(",".join([str(t)] + [f"{x:.4f}".rstrip("0").rstrip(".") if np.isfinite(x) else "NA" for x in row]))
    times, subsys = log.series("ERR", "Subsys")
    _, codes = log.series("ERR", "ECode")
    for t, s, c in zip(times, subsys, codes):
        rows.append(f"ERR {t:.2f} {int(s)} {int(c)}")
    return "\n".join(rows) + "\n"


def check_blind(path):
    if not re.fullmatch(r"[0-9a-f]{12}\.BIN", path.name):
        raise ValueError("expected an opaque blind filename")
    data = path.read_bytes()
    if not data.startswith(bytes([0xA3, 0x95, 128])) or any(
            marker in data for marker in (b"SIM_", b"storage.bin", b"SIM Hit ground")):
        raise ValueError("invalid or unblinded DataFlash file")
    if dflog.blind(data)[0] != data:
        raise ValueError("simulator truth in model input")
    return hashlib.sha256(data).hexdigest()


def prepare(blind, out):
    out.mkdir(parents=True, exist_ok=True)
    for path in sorted(blind.iterdir()):
        prepare_one(path, out)


def prepare_one(path, out):
    digest = check_blind(path)
    dest = out / f"{path.stem}.json"
    if dest.exists():
        old = json.loads(dest.read_text())
        if old["bin_sha256"] != digest:
            raise ValueError("blinded log changed")
        return
    start = time.perf_counter()
    prompt = render(logread.load(path))
    packet = dict(prompt=prompt, bin_sha256=digest, input_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                  preprocess_s=time.perf_counter() - start)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(packet), encoding="utf-8")
    tmp.replace(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("blind", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    prepare(args.blind, args.out)
