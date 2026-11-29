"""Read one DataFlash log into numpy arrays. This module runs inside the agent's jail.

It is a generic reader. It holds no thresholds and no fault rules. The agent's `python` tool
starts with one object, `log`, built by `load()`.
"""
import numpy as np
from pymavlink import DFReader

# Field names that mark the instance of a redundant sensor or of an EKF core.
INSTANCE_FIELDS = ("I", "C", "IMU", "Inst", "Instance")
# Record types that are bulky and carry nothing for triage. They are counted but not kept.
SKIP = ("FMT", "FMTU", "UNIT", "MULT", "FILE")


class Log:
    def __init__(self, data, texts, counts):
        self._data, self.texts, self.counts = data, texts, counts

    def types(self):
        """Record types that were kept, in alphabetical order."""
        return sorted(self._data)

    def fields(self, kind):
        return [name for name in self._data[kind] if name != "t"]

    def get(self, kind, **where):
        """Return {field: array} of one record type, with "t" in seconds since boot.
        Filter by equality on any field, for example get("BARO", I=1) or get("XKF4", C=0)."""
        if kind not in self._data:
            raise KeyError(f"no record type {kind}; see log.types()")
        table = self._data[kind]
        mask = np.ones(len(table["t"]), dtype=bool)
        for key, value in where.items():
            mask &= table[key] == value
        return {name: column[mask] for name, column in table.items()}

    def instances(self, kind):
        """{instance field: sorted values} of one record type, or {} when it has none."""
        table = self._data[kind]
        found = {}
        for name in INSTANCE_FIELDS:
            if name in table:
                values = np.unique(table[name])
                if len(values) <= 16 and np.all(values == np.round(values)):
                    found[name] = [int(v) for v in values]
        return found

    def messages(self, kind="MSG"):
        """[(t, text)] of a text record type (MSG by default)."""
        return list(self.texts.get(kind, []))

    def summary(self):
        """Text: time span, then one line for each record type with count, rate, instances and fields."""
        ends = [(t["t"][0], t["t"][-1]) for t in self._data.values() if len(t["t"])]
        lines = [f"time span {min(e[0] for e in ends):.2f} s to {max(e[1] for e in ends):.2f} s since boot"]
        for kind in self.types():
            table = self._data[kind]
            t = table["t"]
            span = t[-1] - t[0] if len(t) > 1 else 0.0
            rate = f"{(len(t) - 1) / span:.1f} Hz" if span > 0 else "-"
            inst = "".join(f" {k}={v}" for k, v in self.instances(kind).items())
            lines.append(f"{kind:5s} n={len(t):6d} {rate:>9s}{inst}  fields: {' '.join(self.fields(kind))}")
        skipped = {k: n for k, n in self.counts.items() if k not in self._data and k not in self.texts}
        lines.append(f"text records: { {k: len(v) for k, v in self.texts.items()} }; counted only: {skipped}")
        return "\n".join(lines)

    def show(self, kind, fields, t0=None, t1=None, step=1.0, how="mean", **where):
        """Text table of some fields of one record type, one row for each `step` seconds.
        how: mean, min, max, last, std, or n (the number of records in the bin)."""
        table = self.get(kind, **where)
        t = table["t"]
        if not len(t):
            return "(no records)"
        t0 = float(t[0]) if t0 is None else float(t0)
        t1 = float(t[-1]) if t1 is None else float(t1)
        funcs = {"mean": np.mean, "min": np.min, "max": np.max, "std": np.std, "last": lambda a: a[-1], "n": len}
        func = funcs[how]
        rows = ["  ".join([f"{'t_s':>8}"] + [f"{name:>10}" for name in fields])]
        start = t0
        while start < t1 and len(rows) < 400:
            mask = (t >= start) & (t < start + step)
            cells = [f"{func(table[name][mask]):10.4g}" if mask.any() else f"{'-':>10}" for name in fields]
            rows.append("  ".join([f"{start:8.2f}"] + cells))
            start += step
        return "\n".join(rows)


def load(path):
    reader = DFReader.DFReader_binary(str(path))
    rows, names, texts, counts = {}, {}, {}, {}
    while True:
        m = reader.recv_msg()
        if m is None:
            break
        kind = m.get_type()
        counts[kind] = counts.get(kind, 0) + 1
        if kind in SKIP:
            continue
        record = m.to_dict()
        record.pop("mavpackettype", None)
        if "TimeUS" not in record:
            continue
        if any(isinstance(v, (str, bytes)) for v in record.values()):
            text = " ".join(f"{k}={v}" for k, v in record.items() if k != "TimeUS")
            texts.setdefault(kind, []).append((record["TimeUS"] / 1e6, text))
            continue
        if kind not in names:
            names[kind] = [k for k, v in record.items() if isinstance(v, (int, float))]
            rows[kind] = []
        try:
            rows[kind].append([float(record[k]) for k in names[kind]])
        except (KeyError, TypeError, ValueError):
            continue
    data = {}
    for kind, values in rows.items():
        array = np.array(values, dtype=float).reshape(len(values), len(names[kind]))
        table = {name: array[:, i] for i, name in enumerate(names[kind])}
        table["t"] = table.pop("TimeUS") / 1e6
        data[kind] = table
    return Log(data, texts, counts)
