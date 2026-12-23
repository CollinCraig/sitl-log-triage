"""Rebuild the release-2 scorecard from the saved predictions and labels."""
import json
from pathlib import Path

from . import evaluate, schema
from .faults import CLASSES
from .model_eval import MODELS
from .v1_audit import overlap_summary

ROOT = Path(__file__).resolve().parents[1]
SPLIT = ROOT / "published/v4/holdout"
SYSTEMS = {"baseline": "Frozen rules v1", **MODELS}


DESIGN = """### What the comparison measures

Twelve of the 28 injections target channels the frozen rules never read directly. The GPS glitch rule checks horizontal position, the barometer rule reads BARO instance 0, and the vibration rule reads IMU 0. Four flights each injected GPS altitude, barometer 2 drift and IMU 1 vibration. That leaves a direct-channel ceiling of 16/28. Timing coincidences and effects on other channels can still earn credit.

The flights used wind of 7.2-8.1 m/s, turbulence of 1.6-1.9, cruise speed of 850 cm/s and simulator speedup 8. Across full logs, 0.22-1.86% of IMU 0 samples exceeded 1.5 m/s² on at least one axis. Within the vibration rule's flight window, the range was 0.10-2.46%. The rules join spikes up to five seconds apart, producing 63 vibration false reports and flagging 10/12 clean flights. The largest one-second mean on the model packet's IMU 0 Z channel was 1.31 m/s². On flight `3bc33295d690`, an IMU 0 spike started 4.44 s after the injected IMU 1 fault ended. The scorer's five-second tolerance credited that spike. Direct vibration detections were 0/4. Seven duplicate GPS-loss reports and four vertical GPS steps reported as barometer faults account for the other 11 false reports.

| Rules sensitivity check | Macro F1 | Hits / 28 | False reports | Clean flights flagged |
|---|---:|---:|---:|---:|
| Frozen rules with vibration reports excluded | 0.371 | 11 | 11 | 0/12 |

The table compares absolute setpoints on the injected channel across archived pilot, dev, test and test_ext splits. Duration columns give planned seconds. The four stronger classes account for 16 flights, the two weaker classes for eight, and the RC switch for four.

| Fault and setpoint | Archive | Holdout | Direction | Archive duration (s) | Holdout duration (s) |
|---|---:|---:|---|---:|---:|
| GPS bytes lost (%) | 0.3-1.5 | 1.8-2.7 | Stronger | 8.1-15.0 | 6.16-6.73 |
| GPS altitude step (m) | 1-8 | 9-12 | Stronger | 8.3-14.7 | 5.82-6.71 |
| Second barometer drift (m/s) | 0.08-2.0 | 0.035-0.065 | Weaker | 8.1-14.9 | 5.91-6.58 |
| Compass motor Y (mGauss/A) | 0.5-2.0 | 2.2-2.8 | Stronger | 8.1-15.0 | 5.28-6.80 |
| Second accelerometer noise (m/s²) | 1.2-9.0 | 9.2-9.8 | Stronger amplitude | 8.1-14.0 | 5.46-6.42 |
| Battery setpoint (V) | 10.2-11.5 | 11.8-12.1 | Weaker sag | 8.2-14.9 | 5.11-5.94 |
| RC failure mode | 1 (no pulses) | 2 (950 µs throttle) | Discrete switch | 8.1-14.9 | 5.09-6.43 |

Holdout events lasted about 5.1-6.8 s. Each model hit all 24 non-barometer faults. Across three models and four weak barometer events, only one of the 12 predictions was a hit.

The 31-column one-second telemetry table includes channels selected for these mechanisms, including XKF30.IMY, RCIN.C3, BARO1.Alt, VIBE1.VibeZ and GPS0.Alt. The rules had native-rate samples. Each model received identical flight data in a separate CLI session. Codex and Gemini used their default system prompts. Claude received an explicit system prompt and `--tools ""`. Gemini exposed tools at initialization. The retained event streams showed zero tool calls. Claude and Codex received medium effort settings. Gemini received a model ID ending in `-medium` and no separate effort flag.

Release 2 was designed, flown at speedup 8 and scored in one session. There was no commit-order preregistration. The local operator reconciled 120 accepted answers against one queue run. A fresh clone can check the packets, digests, predictions and scores independently. The queue driver, original event streams and attempt counts are local-only attestations.

""".rstrip()


def fmt(value):
    return "n/a" if value is None else f"{value:.3f}"


def report(split=SPLIT):
    labels = evaluate.load_labels(split / "labels")
    outputs = {k: schema.read_predictions(split / "predictions" / f"{k}.jsonl") for k in SYSTEMS}
    scores = {k: evaluate.evaluate(labels, predictions)[0] for k, predictions in outputs.items()}
    lines = ["# Release 2 unseen-fault scorecard", "",
             "On 2026-12-04, ArduPilot Copter 4.7.2 SITL produced 40 new DataFlash logs. "
             "Each of seven fault classes has four flights. The other 12 flights are clean.", "",
             "| System | Event macro F1 | Hits | Misses | False reports | Clean FP / 12 | Mean s/log |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for k, name in SYSTEMS.items():
        m = scores[k]
        o, c = m["overall"], m["clean_runs"]
        lines.append(f"| {name} | {fmt(o['macro_f1'])} | {o['tp']} | {o['fn']} | {o['fp']} | "
                     f"{c['logs_with_any_prediction']}/{c['logs']} ({100*c['false_alarm_log_rate']:.1f}%) | "
                     f"{m['cost']['wall_s_per_log_mean']:.2f} |")
    lines += ["", "## Per-class event scores", "",
              "Cells give precision / recall / F1. Each class has four true events. "
              "Precision is undefined when the system made no prediction of that class.", "",
              "| Fault | " + " | ".join(SYSTEMS.values()) + " |", "|---|" + "---:|" * len(SYSTEMS)]
    for cls in CLASSES:
        cells = [" / ".join(fmt(m["per_class"][cls][key]) for key in ("precision", "recall", "f1"))
                 for m in scores.values()]
        lines.append("| " + cls + " | " + " | ".join(cells) + " |")
    lines += ["", DESIGN, "", overlap_summary(), "", "## Exact failure cases", "",
              "Each row is a flight on which at least one system missed an event or filed a false report. "
              "Times are seconds since autopilot boot. A dash denotes no error for that system.", "",
              "| Blind ID | Truth and observed interval | " + " | ".join(SYSTEMS.values()) + " |",
              "|---|---|" + "---|" * len(SYSTEMS)]
    for i, label in sorted(labels.items(), key=lambda item: item[1]["run_id"]):
        faults = label["faults"]
        truth = ", ".join(f"{f['fault_class']} {f['onset_s']:.2f} to {f['end_s']:.2f}" for f in faults) or "clean"
        cells = []
        for preds in outputs.values():
            _, missed, false = evaluate.match_log(faults, preds[i]["predictions"], label["flight"]["t_end_s"])
            errors = (["miss"] if missed else []) + [f"false {p['fault_class']} at {p['onset_s']:.2f}" for p in false]
            cells.append(", ".join(errors) or "-")
        if any(c != "-" for c in cells):
            lines.append(f"| {i} | {truth} | " + " | ".join(cells) + " |")
    lines += ["", "## Interpretation", "",
              "An event hit requires the correct class and an onset between two seconds before the measured "
              "start and five seconds after the measured end. A duplicate, wrong class or wrong-time report "
              "counts as a false report. Event macro F1 is the unweighted mean over seven classes. "
              "Clean FP counts distinct clean flights with any report.", "",
              "The models received identical numeric observations. Each session saw one file's fixed one-second "
              "aggregates, GPS sample counts, arm/disarm times and numeric autopilot errors. No filenames, "
              "free-text log messages, ground truth or baseline outputs entered the telemetry view. The rules "
              "read the full blinded binary at native sample rates. The v1 tool-using agent and these fixed-input "
              "model sessions are different systems.", "",
              "Latency is wall time for reading and reducing the binary plus the model CLI call, or just reading "
              "and applying the rules. It excludes generation, integrity scans, CLI version lookup and queue wait. "
              "Concurrent sessions can affect latency. An unusable prediction is a failed session. A system with incomplete coverage has no full-cohort score.", "",
              "Holdout seeds select run configurations. All 28 injection parameter maps are outside the per-parameter "
              "absolute-value ranges observed across all archived splits. The RC case uses throttle at 950 "
              "instead of no pulses. Its four runs share the same discrete switch setting. The mission remains a "
              "square, with distinct sizes, speeds, altitudes, leg periods and lengths. Wind speed, turbulence, "
              "direction choices and the planned onset and duration bands also differ from development. Several "
              "mechanisms are familiar. The split tests new settings and flight conditions within these seven classes.", "",
              "These flights used one simulator build, one mission family and at most one temporary injection per "
              "flight. The four examples per class and twelve clean flights limit comparisons. The experiment does "
              "not measure physical-aircraft performance or model repeatability.", "",
              "## Reproduction", "",
              "The text packets, labels, SHA-256 inventory and predictions are in `published/v4/holdout/`. The 40 blinded binaries are [v2.0.2 release assets](https://github.com/CollinCraig/sitl-log-triage/releases/tag/v2.0.2). "
              "Earlier releases kept extra records (v2.0.0 kept MAV and UART link counters, and v2.0.0 and v2.0.1 kept DSF logger statistics and cut-off trailing bytes); v2.0.2 strips all of them, and `execution.json` records the changes. No scored system read them, and blinding an older archive again reproduces the v2.0.2 files. "
              "The prediction records contain per-log latency, model IDs, CLI versions and input digests. "
              "The original release audit is in `results/v1-overlap.md`. From the repository root:", "",
              "```sh", "python3 -m triage.scorecard", "python3 -m triage.v1_audit",
              "sha256sum -c results/v2-protocol.sha256", "python3 -m pytest -q tests", "```", ""]
    execution = json.loads((split / "execution.json").read_bytes())
    lines += ["", "Operator-reported counts and transcript digests are in `published/v4/holdout/execution.json`.", ""]
    for k in MODELS:
        audit = execution["systems"][k]
        recs = list(outputs[k].values())
        versions = sorted({r["receipt"]["cli"] for r in recs})
        effort = "CLI default effort" if k == "gemini" else "medium effort"
        lines.append(f"- {MODELS[k]}, {effort}, {', '.join(versions)}. {audit['attempted_sessions']} attempts, {audit['failed_sessions']} failed.")
    lines += ["- The Codex model ID is the requested CLI identifier. Its event stream lacks a separate served-model ID. "
              "Claude and Gemini also echoed their selected IDs in session metadata.",
              "- The shared telemetry reducer uses an arithmetic mean for yaw. A one-second bin crossing "
              "north can therefore display a misleading heading."]
    provenance = next(iter(labels.values()))["provenance"]
    lines.append(f"- ArduPilot source `{provenance['sitl_src_commit']}`, binary SHA-256 `{provenance['sitl_bin_sha256']}`.")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(report(), end="")
