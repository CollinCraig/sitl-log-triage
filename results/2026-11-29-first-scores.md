# First scores, 2026-11-29

Real SITL logs from manifest version 2, flown on one Windows workstation (WSL, Copter 4.7.2, simulator speed-up 4).
The baseline is version 1, frozen at commit `b7c72b0` before the dev split was generated.

- The **pilot** scores are in-sample for `baseline-rules`: its thresholds were set with pilot logs and labels open.
- The **dev** scores are the first out-of-sample scores. No threshold was changed after they were seen.
- The test split has not been generated.

## baseline-rules on the dev split (36 logs)

Logs: 36 (8 clean, 28 with one fault). A hit needs the right class and an onset from 2 s before the true onset to 5 s after the true end.

| Fault class | Faults | Hits | Misses | False alarms | Precision | Recall | Recall 95 % CI | F1 | Median onset error (s) |
|---|---|---|---|---|---|---|---|---|---|
| gps_loss | 4 | 4 | 0 | 0 | 1.00 | 1.00 | 0.51-1.00 | 1.00 | 0.31 |
| gps_glitch | 4 | 4 | 0 | 0 | 1.00 | 1.00 | 0.51-1.00 | 1.00 | 0.15 |
| baro | 4 | 4 | 0 | 0 | 1.00 | 1.00 | 0.51-1.00 | 1.00 | 0.40 |
| compass | 4 | 4 | 0 | 1 | 0.80 | 1.00 | 0.51-1.00 | 0.89 | 0.10 |
| vibration | 4 | 2 | 2 | 0 | 1.00 | 0.50 | 0.15-0.85 | 0.67 | 0.09 |
| battery_sag | 4 | 4 | 0 | 0 | 1.00 | 1.00 | 0.51-1.00 | 1.00 | 0.09 |
| rc_loss | 4 | 4 | 0 | 0 | 1.00 | 1.00 | 0.51-1.00 | 1.00 | 1.00 |
| **all classes** | 28 | 26 | 2 | 1 | 0.96 | 0.93 | 0.77-0.98 | 0.95 | 0.18 |

- Macro F1 (mean of the per-class F1 values): 0.94
- Faults flagged inside their window with any class: 26 of 28
- Clean runs with at least one prediction: 0 of 8 (0 false alarms, 0.00 per flight minute)
- Cost per log: 0.61 s wall time (max 1.04 s); LLM cost: n/a USD per log, n/a input and n/a output tokens

Confusion (true class: what was predicted inside the fault window):

- gps_loss: gps_loss x4
- gps_glitch: gps_glitch x4
- baro: baro x4
- compass: compass x4
- vibration: nothing x2, vibration x2
- battery_sag: battery_sag x4
- rc_loss: rc_loss x4

## autopilot-self-report on the dev split (36 logs)

Logs: 36 (8 clean, 28 with one fault). A hit needs the right class and an onset from 2 s before the true onset to 5 s after the true end.

| Fault class | Faults | Hits | Misses | False alarms | Precision | Recall | Recall 95 % CI | F1 | Median onset error (s) |
|---|---|---|---|---|---|---|---|---|---|
| gps_loss | 4 | 0 | 4 | 0 | n/a | 0.00 | 0.00-0.49 | 0.00 | n/a |
| gps_glitch | 4 | 4 | 0 | 0 | 1.00 | 1.00 | 0.51-1.00 | 1.00 | 1.30 |
| baro | 4 | 0 | 4 | 0 | n/a | 0.00 | 0.00-0.49 | 0.00 | n/a |
| compass | 4 | 0 | 4 | 0 | n/a | 0.00 | 0.00-0.49 | 0.00 | n/a |
| vibration | 4 | 0 | 4 | 0 | n/a | 0.00 | 0.00-0.49 | 0.00 | n/a |
| battery_sag | 4 | 1 | 3 | 0 | 1.00 | 0.25 | 0.05-0.70 | 0.40 | 10.19 |
| rc_loss | 4 | 4 | 0 | 0 | 1.00 | 1.00 | 0.51-1.00 | 1.00 | 1.00 |
| **all classes** | 28 | 9 | 19 | 0 | 1.00 | 0.32 | 0.18-0.51 | 0.49 | 1.09 |

- Macro F1 (mean of the per-class F1 values): 0.34
- Faults flagged inside their window with any class: 9 of 28
- Clean runs with at least one prediction: 0 of 8 (0 false alarms, 0.00 per flight minute)
- Cost per log: 0.65 s wall time (max 1.27 s); LLM cost: n/a USD per log, n/a input and n/a output tokens

Confusion (true class: what was predicted inside the fault window):

- gps_loss: nothing x4
- gps_glitch: gps_glitch x4
- baro: nothing x4
- compass: nothing x4
- vibration: nothing x4
- battery_sag: battery_sag x1, nothing x3
- rc_loss: rc_loss x4

## baseline-rules on the pilot split (12 logs)

Logs: 12 (2 clean, 10 with one fault). A hit needs the right class and an onset from 2 s before the true onset to 5 s after the true end.

| Fault class | Faults | Hits | Misses | False alarms | Precision | Recall | Recall 95 % CI | F1 | Median onset error (s) |
|---|---|---|---|---|---|---|---|---|---|
| gps_loss | 1 | 1 | 0 | 0 | 1.00 | 1.00 | 0.21-1.00 | 1.00 | 0.36 |
| gps_glitch | 1 | 1 | 0 | 0 | 1.00 | 1.00 | 0.21-1.00 | 1.00 | 0.16 |
| baro | 3 | 3 | 0 | 0 | 1.00 | 1.00 | 0.44-1.00 | 1.00 | 0.20 |
| compass | 2 | 2 | 0 | 0 | 1.00 | 1.00 | 0.34-1.00 | 1.00 | 0.10 |
| vibration | 1 | 1 | 0 | 0 | 1.00 | 1.00 | 0.21-1.00 | 1.00 | 0.09 |
| battery_sag | 1 | 1 | 0 | 0 | 1.00 | 1.00 | 0.21-1.00 | 1.00 | 0.10 |
| rc_loss | 1 | 1 | 0 | 0 | 1.00 | 1.00 | 0.21-1.00 | 1.00 | 0.99 |
| **all classes** | 10 | 10 | 0 | 0 | 1.00 | 1.00 | 0.72-1.00 | 1.00 | 0.17 |

- Macro F1 (mean of the per-class F1 values): 1.00
- Faults flagged inside their window with any class: 10 of 10
- Clean runs with at least one prediction: 0 of 2 (0 false alarms, 0.00 per flight minute)
- Cost per log: 0.50 s wall time (max 0.58 s); LLM cost: n/a USD per log, n/a input and n/a output tokens

Confusion (true class: what was predicted inside the fault window):

- gps_loss: gps_loss x1
- gps_glitch: gps_glitch x1
- baro: baro x3
- compass: compass x2
- vibration: vibration x1
- battery_sag: battery_sag x1
- rc_loss: rc_loss x1

## autopilot-self-report on the pilot split (12 logs)

Logs: 12 (2 clean, 10 with one fault). A hit needs the right class and an onset from 2 s before the true onset to 5 s after the true end.

| Fault class | Faults | Hits | Misses | False alarms | Precision | Recall | Recall 95 % CI | F1 | Median onset error (s) |
|---|---|---|---|---|---|---|---|---|---|
| gps_loss | 1 | 0 | 1 | 0 | n/a | 0.00 | 0.00-0.79 | 0.00 | n/a |
| gps_glitch | 1 | 1 | 0 | 0 | 1.00 | 1.00 | 0.21-1.00 | 1.00 | 1.39 |
| baro | 3 | 0 | 3 | 0 | n/a | 0.00 | 0.00-0.56 | 0.00 | n/a |
| compass | 2 | 0 | 2 | 0 | n/a | 0.00 | 0.00-0.66 | 0.00 | n/a |
| vibration | 1 | 0 | 1 | 0 | n/a | 0.00 | 0.00-0.79 | 0.00 | n/a |
| battery_sag | 1 | 0 | 1 | 0 | n/a | 0.00 | 0.00-0.79 | 0.00 | n/a |
| rc_loss | 1 | 1 | 0 | 0 | 1.00 | 1.00 | 0.21-1.00 | 1.00 | 0.99 |
| **all classes** | 10 | 2 | 8 | 0 | 1.00 | 0.20 | 0.06-0.51 | 0.33 | 1.19 |

- Macro F1 (mean of the per-class F1 values): 0.29
- Faults flagged inside their window with any class: 2 of 10
- Clean runs with at least one prediction: 0 of 2 (0 false alarms, 0.00 per flight minute)
- Cost per log: 0.49 s wall time (max 0.58 s); LLM cost: n/a USD per log, n/a input and n/a output tokens

Confusion (true class: what was predicted inside the fault window):

- gps_loss: nothing x1
- gps_glitch: gps_glitch x1
- baro: nothing x3
- compass: nothing x2
- vibration: nothing x1
- battery_sag: nothing x1
- rc_loss: rc_loss x1

## What the dev failures were (baseline-rules)

- **Two misses, both vibration at severity 1** (dev-025, dev-030). The injected vibration raised `VIBE` to about
  1.0 m/s/s. The rule's threshold is 1.5 m/s/s. Flight without a fault reached 0.7 m/s/s in the pilot logs, so a
  lower threshold has little margin. The threshold was not changed, because that would be tuning on the dev split.
- **One false alarm, a double report** (dev-023, compass severity 1). The rule reported the same compass fault twice,
  10 s apart, because the signal fell under the threshold in between. The first report is the hit. The second counts as
  a false alarm.
- **No false alarm on the 8 clean runs.**

## What this means

The baseline almost saturates this dataset: macro F1 0.94 on dev. The plan asks an agent tool for a gain of 0.10, and
only 0.06 is left. See "Status after the first dev score" in `EVAL-PLAN.md`.
