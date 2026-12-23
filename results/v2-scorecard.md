# Release 2 unseen-fault scorecard

On 2026-12-04, ArduPilot Copter 4.7.2 SITL produced 40 new DataFlash logs. Each of seven fault classes has four flights. The other 12 flights are clean.

| System | Event macro F1 | Hits | Misses | False reports | Clean FP / 12 | Mean s/log |
|---|---:|---:|---:|---:|---:|---:|
| Frozen rules v1 | 0.376 | 12 | 16 | 74 | 10/12 (83.3%) | 0.72 |
| claude-opus-5-5 | 0.857 | 24 | 4 | 0 | 0/12 (0.0%) | 6.02 |
| gpt-6.2-astra | 0.914 | 25 | 3 | 0 | 0/12 (0.0%) | 6.70 |
| gemini-4-neon-medium | 0.857 | 24 | 4 | 0 | 0/12 (0.0%) | 28.65 |

## Per-class event scores

Cells give precision / recall / F1. Each class has four true events. Precision is undefined when the system made no prediction of that class.

| Fault | Frozen rules v1 | claude-opus-5-5 | gpt-6.2-astra | gemini-4-neon-medium |
|---|---:|---:|---:|---:|
| gps_loss | 0.364 / 1.000 / 0.533 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| gps_glitch | n/a / 0.000 / 0.000 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| baro | 0.000 / 0.000 / 0.000 | n/a / 0.000 / 0.000 | 1.000 / 0.250 / 0.400 | n/a / 0.000 / 0.000 |
| compass | 1.000 / 0.500 / 0.667 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| vibration | 0.016 / 0.250 / 0.029 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| battery_sag | 1.000 / 0.250 / 0.400 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |
| rc_loss | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 |

### What the comparison measures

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

Release 1 repeated 31/42 (class, variant, severity) cells and 18/42 exact parameter maps from pilot and dev. Release 2 repeated 0/28 exact parameter maps across all archived pilot, dev, test and test_ext splits. It reused 6/7 (class, variant) pairs on 24/28 flights. Its 25 distinct maps include one RC switch setting used on four flights.

## Exact failure cases

Each row is a flight on which at least one system missed an event or filed a false report. Times are seconds since autopilot boot. A dash denotes no error for that system.

| Blind ID | Truth and observed interval | Frozen rules v1 | claude-opus-5-5 | gpt-6.2-astra | gemini-4-neon-medium |
|---|---|---|---|---|---|
| f3e45f1a0a9a | clean | false vibration at 86.84, false vibration at 133.74 | - | - | - |
| 9edd09280f55 | battery_sag 97.35 to 102.44 | false vibration at 60.54, false vibration at 78.84, false vibration at 132.54 | - | - | - |
| f968c99569ae | battery_sag 103.05 to 108.45 | miss, false vibration at 81.74, false vibration at 123.64 | - | - | - |
| 8d49a192c80d | baro 97.85 to 104.45 | miss, false vibration at 81.74 | miss | miss | miss |
| 71dffe13a1e8 | compass 94.85 to 101.64 | miss, false vibration at 64.34, false vibration at 117.34 | - | - | - |
| 9ba5dcf6d619 | battery_sag 94.65 to 100.35 | miss | - | - | - |
| f1c0d00a7d21 | clean | false vibration at 89.44 | - | - | - |
| acc8a6eabdea | clean | false vibration at 71.14, false vibration at 82.24, false vibration at 126.34 | - | - | - |
| ad5d617ecea5 | gps_glitch 95.15 to 101.84 | miss, false vibration at 59.04, false baro at 94.94, false vibration at 99.14 | - | - | - |
| bb62c4434829 | clean | false vibration at 111.84 | - | - | - |
| 511040b34c1c | baro 96.64 to 102.66 | miss, false vibration at 97.64 | miss | - | miss |
| 7f48914da1e8 | clean | false vibration at 66.04, false vibration at 108.44 | - | - | - |
| 16e9349910c7 | gps_loss 95.45 to 102.04 | false vibration at 50.34, false vibration at 62.04, false gps_loss at 97.60, false gps_loss at 99.20, false vibration at 105.94, false vibration at 117.34 | - | - | - |
| 3bc33295d690 | vibration 97.15 to 103.10 | false vibration at 60.44 | - | - | - |
| 63c357c1e00f | compass 88.05 to 93.95 | miss, false vibration at 62.24, false vibration at 101.54 | - | - | - |
| c1a63df8bba1 | rc_loss 98.04 to 103.15 | false vibration at 60.44, false vibration at 78.84 | - | - | - |
| 829d826be6cb | gps_glitch 103.95 to 109.74 | miss, false vibration at 65.74, false vibration at 74.94, false baro at 101.44 | - | - | - |
| 4f0f8b3a305c | baro 101.16 to 107.05 | miss, false vibration at 60.54, false vibration at 104.44 | miss | miss | miss |
| d9dcd1a7aeb0 | baro 88.44 to 94.55 | miss | miss | miss | miss |
| 4a82d2883c5e | clean | false vibration at 82.24, false vibration at 126.34 | - | - | - |
| 8608faff2907 | rc_loss 92.25 to 98.64 | false vibration at 90.34 | - | - | - |
| 6cdf670bbeaa | vibration 100.64 to 106.38 | miss, false vibration at 80.34, false vibration at 120.04 | - | - | - |
| 2f1a0ed9ccf6 | clean | false vibration at 103.44 | - | - | - |
| b9398c83b9a9 | gps_loss 91.35 to 98.05 | false gps_loss at 93.80, false gps_loss at 95.80, false vibration at 103.24 | - | - | - |
| 5cbd0289a716 | compass 91.25 to 98.05 | false vibration at 50.34, false vibration at 62.04, false vibration at 102.84 | - | - | - |
| 367db5f8dbad | gps_loss 94.64 to 100.74 | false gps_loss at 98.58, false gps_loss at 98.58 | - | - | - |
| 4e030b8fd8ff | clean | false vibration at 56.54, false vibration at 71.04, false vibration at 106.44 | - | - | - |
| 0d6a6b4a539a | vibration 90.35 to 95.89 | miss, false vibration at 88.04 | - | - | - |
| 9afc94b30d02 | gps_glitch 94.45 to 100.64 | miss, false baro at 94.34, false vibration at 102.14 | - | - | - |
| c606dbabf7d6 | battery_sag 98.15 to 104.04 | miss, false vibration at 59.04, false vibration at 104.54 | - | - | - |
| a5573b0e3518 | gps_glitch 91.55 to 98.15 | miss, false baro at 91.34, false vibration at 103.24 | - | - | - |
| 49839c412e38 | clean | false vibration at 93.24, false vibration at 106.44 | - | - | - |
| 04f6c0710ffd | compass 100.86 to 106.15 | false vibration at 79.74, false vibration at 117.74 | - | - | - |
| 429759a5f883 | gps_loss 96.74 to 103.14 | false vibration at 79.74, false gps_loss at 100.20, false vibration at 117.74, false vibration at 134.54 | - | - | - |
| 3833bbaec866 | clean | false vibration at 108.04 | - | - | - |
| 1376bc11d1d1 | vibration 88.85 to 95.30 | miss, false vibration at 60.84, false vibration at 104.94, false vibration at 119.14 | - | - | - |
| 8e1bb9ab2b3b | rc_loss 98.75 to 104.15 | false vibration at 81.74 | - | - | - |

## Interpretation

An event hit requires the correct class and an onset between two seconds before the measured start and five seconds after the measured end. A duplicate, wrong class or wrong-time report counts as a false report. Event macro F1 is the unweighted mean over seven classes. Clean FP counts distinct clean flights with any report.

The models received identical numeric observations. Each session saw one file's fixed one-second aggregates, GPS sample counts, arm/disarm times and numeric autopilot errors. No filenames, free-text log messages, ground truth or baseline outputs entered the telemetry view. The rules read the full blinded binary at native sample rates. The v1 tool-using agent and these fixed-input model sessions are different systems.

Latency is wall time for reading and reducing the binary plus the model CLI call, or just reading and applying the rules. It excludes generation, integrity scans, CLI version lookup and queue wait. Concurrent sessions can affect latency. An unusable prediction is a failed session. A system with incomplete coverage has no full-cohort score.

Holdout seeds select run configurations. All 28 injection parameter maps are outside the per-parameter absolute-value ranges observed across all archived splits. The RC case uses throttle at 950 instead of no pulses. Its four runs share the same discrete switch setting. The mission remains a square, with distinct sizes, speeds, altitudes, leg periods and lengths. Wind speed, turbulence, direction choices and the planned onset and duration bands also differ from development. Several mechanisms are familiar. The split tests new settings and flight conditions within these seven classes.

These flights used one simulator build, one mission family and at most one temporary injection per flight. The four examples per class and twelve clean flights limit comparisons. The experiment does not measure physical-aircraft performance or model repeatability.

## Reproduction

The text packets, labels, SHA-256 inventory and predictions are in `published/v4/holdout/`. The 40 blinded binaries are [v2.0.2 release assets](https://github.com/CollinCraig/sitl-log-triage/releases/tag/v2.0.2). Earlier releases kept extra records (v2.0.0 kept MAV and UART link counters, and v2.0.0 and v2.0.1 kept DSF logger statistics and cut-off trailing bytes); v2.0.2 strips all of them, and `execution.json` records the changes. No scored system read them, and blinding an older archive again reproduces the v2.0.2 files. The prediction records contain per-log latency, model IDs, CLI versions and input digests. The original release audit is in `results/v1-overlap.md`. From the repository root:

```sh
python3 -m triage.scorecard
python3 -m triage.v1_audit
sha256sum -c results/v2-protocol.sha256
python3 -m pytest -q tests
```


Operator-reported counts and transcript digests are in `published/v4/holdout/execution.json`.

- claude-opus-5-5, medium effort, 2.1.332 (Claude Code). 40 attempts, 0 failed.
- gpt-6.2-astra, medium effort, codex-cli 0.172.0. 40 attempts, 0 failed.
- gemini-4-neon-medium, CLI default effort, Antigravity 1.5.23. 40 attempts, 0 failed.
- The Codex model ID is the requested CLI identifier. Its event stream lacks a separate served-model ID. Claude and Gemini also echoed their selected IDs in session metadata.
- The shared telemetry reducer uses an arithmetic mean for yaw. A one-second bin crossing north can therefore display a misleading heading.
- ArduPilot source `fb773567896014da007bca58358704d4a0d8516f`, binary SHA-256 `1967cf70f01aac255499791d5d85d06ded6790dfb2e1c9ba00c41db259b35475`.
