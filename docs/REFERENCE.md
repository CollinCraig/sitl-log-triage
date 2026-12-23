# sitl-log-triage reference

The full record behind the [README](../README.md): release 2 methodology and caveats, release 1 results and its
audit, the agent sandbox, reproduction steps and the repository layout. This text moved here from the README
unchanged, except for link paths and two words that named the README itself.

## Contents

- [Release 2: unseen fault settings](#release-2-unseen-fault-settings)
  - [What the comparison measures](#what-the-comparison-measures)
  - [Blinding fix in v2.0.1](#blinding-fix-in-v201)
  - [Second blinding fix, v2.0.2](#second-blinding-fix-v202)
  - [Arm time separates clean and faulted flights](#arm-time-separates-clean-and-faulted-flights)
  - [Onset timing on the holdout](#onset-timing-on-the-holdout)
  - [Reproduce release 2](#reproduce-release-2)
- [Release 1: original comparison](#release-1-original-comparison)
- [Results on the test split](#results-on-the-test-split)
  - [The bar, fixed before any test score](#the-bar-fixed-before-any-test-score)
  - [Cost](#cost)
- [Caveats](#caveats)
- [What is in this repository](#what-is-in-this-repository)
  - [Release 1 material held back](#release-1-material-held-back)
- [The agent design and the sandbox](#the-agent-design-and-the-sandbox)
- [How to reproduce](#how-to-reproduce)
  - [Requirements](#requirements)
  - [Check the published numbers without a simulator or a model](#check-the-published-numbers-without-a-simulator-or-a-model)
  - [Generate the logs](#generate-the-logs)
  - [Run the reference tools and score them](#run-the-reference-tools-and-score-them)
  - [Run the agent](#run-the-agent)
  - [Score the agent](#score-the-agent)
  - [Plug in another tool](#plug-in-another-tool)
- [Running it elsewhere](#running-it-elsewhere)
- [Safety notes for the simulator](#safety-notes-for-the-simulator)
- [Authorship and review](#authorship-and-review)

## Release 2: unseen fault settings

The new holdout contains 28 single-fault flights (four per class) and 12 clean flights. None of the 28 injections reuses an exact parameter map from any archived split. Every injected parameter is outside its observed development magnitude range. The holdout also changes the onset band, duration, wind, mission settings and run seeds. All three models received the same numeric telemetry view of each blinded DataFlash log. The frozen rules read the same binaries at native sample rates.

| System | Event macro F1 | Hits / 28 | Clean flights flagged / 12 | Mean s/log |
|---|---:|---:|---:|---:|
| Frozen rules v1 | 0.376 | 12 | 10 | 0.72 |
| Claude Opus 5.5 | 0.857 | 24 | 0 | 6.02 |
| GPT-6.2 Astra | 0.914 | 25 | 0 | 6.70 |
| Gemini 4 Neon Medium | 0.857 | 24 | 0 | 28.65 |

All three models found all 24 non-barometer events and made zero false reports. Only Astra detected a barometer event: the strongest of four slow drifts on the second barometer (0.065 m/s). Vibration accounted for 63 of the rules' 74 false reports. Each model contributed one pass. The one-event difference between models is too small to establish a general ranking.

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

[Read the release 2 scorecard, per-class scores and exact failure cases](../results/v2-scorecard.md). Git contains the [exact input packets, labels and predictions](../published/v4/holdout/). Download the binary archive and checksum from [Release v2.0.2](https://github.com/CollinCraig/sitl-log-triage/releases/tag/v2.0.2). Release 2 uses manifest version 4. The original benchmark below used manifest version 3.

### Blinding fix in v2.0.1

The v2.0.0 blinded binaries kept two autopilot record types, `MAV` and `UART`. They count every MAVLink packet and byte the autopilot received. The fault injector sets each fault with ground-station `PARAM_SET` packets, so these counters show when a fault starts and ends, and how many parameters it sets, without any sensor data. An audit detector that read only these counters found 28 of 28 holdout faults with no false alarm and every onset inside the scoring window.

No scored system read them. The release 2 models received only the telemetry packets, which have no `MAV` or `UART` column, and the rules do not read them. The release 1 agent could load every record type; the audit's scan of the retained release 1 transcripts (72 dev and 108 test sessions, and the pilot) found no session that read them. v2.0.1 removes both record types and changes nothing else in the binaries, so packets, predictions and scores are unchanged. `evaluated_bin_sha256` in `published/v4/holdout/inventory.json` still names the bytes that were scored, and `execution.json` keeps the v2.0.0 digests.

### Second blinding fix, v2.0.2

The v2.0.1 binaries still leak the fault times. ArduPilot logs its own logger statistics once a second in `DSF`, and they count every record written, the `SIM_` parameter records that blinding removes included. Records written minus records left in the file jumps in the second of each injection. A red-team detector that reads only `DSF` and record lengths found 28 of 28 holdout faults, 26 with onset and end inside a one-second interval, and flagged 0 of 12 clean logs.

No release 2 system read `DSF`: the packets have no such column and the rules do not read it. The release 1 agent could load every record type. Its transcripts have not been scanned for `DSF`.

The blinder now removes `DSF` as well. The same detector finds 0 of 28 faults on the re-blinded files, because its input is gone.

The blinder also used to copy bytes that are not a whole record. A raw log usually ends inside a record, and 12 of the 40 holdout logs ended inside a `SIM2` simulator truth record: at most 50 bytes, written after landing, with no fault time in them. The blinder now keeps only whole records of declared types. That removes the last 1 to 50 bytes of 39 logs, 862 bytes in all. It refuses a log that is damaged before its end, because bytes inside a truth record could then pass for a record of another type. None of the 40 logs is.

Blinding the v2.0.0 and the v2.0.1 binaries again gives identical bytes for all 40 logs. Packets, rules predictions and scores are unchanged. The inventory and the labels list the v2.0.2 digests, and `execution.json` keeps those of v2.0.0 and v2.0.1.

[Release v2.0.2](https://github.com/CollinCraig/sitl-log-triage/releases/tag/v2.0.2) publishes the re-blinded archive (SHA-256 `33423186c6151d3fd40a341e6089efdaaea48b0810f036f46a86909816b218bb`), replacing v2.0.1.

### Arm time separates clean and faulted flights

Every version of the binaries still shows which flights have a fault, and so does the `ARM` line of every packet. Before arming, the flight driver read back the parameters it was about to change. A clean flight had none to read, so its first arming attempt came at a different moment. Attempts repeat about every 3 s until the autopilot accepts one, so arm times fall on two grids: 43.3, 46.3 and 49.4 s for faulted flights, 44.2, 47.3, 50.3 and 56.5 s for clean ones. The four vibration flights read four parameters and arm 0.3 s after the other faulted flights. No clean arm time is within 0.57 s of a faulted one. In the binaries the log itself also starts at 5.45 to 5.50 s in clean flights and 4.45 to 4.50 s in faulted ones. The release 1 flights have the same split: no clean flight arms within 0.27 s of a faulted flight of the same split.

This shows whether a flight has a fault, and for vibration which one. It does not show when the fault starts. Using it takes labelled flights from this driver to compare with. The release 2 models had one packet for each session and no other flight, the rules do not use the absolute arm time, and none of the 73 evidence texts in the model predictions mentions arming. The scores stand as a record of those runs. A tool that is tuned on labelled logs from this driver must not see absolute times.

Blinding does not fix this. Removing it would mean shifting every time in the logs, the packets and the labels, and those are the scored inputs. The driver now starts its arming loop at a fixed boot time in every flight (`ARM_FROM_S` in `triage/sitl.py`). The loop asks for GUIDED first and sends the arm command at least 1 s later. The restore values are still read only for a faulted flight, but the reads must end before that time or the run is refused. In six check flights with the fixed driver, two missions flown with and without their fault, the arm times were 45.631 s five times and 45.606 s once, a faulted flight. New flights need the new driver.

The clock leaks the run order as well. The logs keep the GPS time, and sorting the 40 files by it gives exactly the order of `manifest/v4.json`, which lists the planned fault of each run. Give a tool one log at a time and never the manifest.

### Onset timing on the holdout

Every holdout fault starts 42.7 to 52.8 s after arming, and the scoring window runs to 5 s after the event ends. One constant answer, arm time plus 50.8 to 53.6 s, therefore falls inside all 28 windows. Under the published window a hit shows the right class for the flight. It does not show that the onset was located.

`python3 -m triage.onset_diagnostic` scores the committed predictions again with a stricter window, from 2 s before the true onset to 2 s after it. Each model keeps every hit (24, 25 and 24 of 28, largest onset error 1.36 s). The rules drop from 12 hits to 10. The constant onset with the true class drops from 28 hits to 14. This check was added after release 2 was scored. It is a post-hoc diagnostic, not a registered criterion, and it changes no published score: the scorecard regenerates byte for byte, and the diagnostic is outside the protocol hash list. A later release should spread onsets over the whole flight.

### Reproduce release 2

From Linux or WSL with the dependencies listed below:

```sh
python3 -m triage.holdout
sha256sum -c results/v2-protocol.sha256
python3 -m triage.scorecard
python3 -m triage.onset_diagnostic
python3 -m pytest -q tests
```

`results/v2-protocol.sha256` covers the code that blinds, renders, runs, seals and scores, every `triage` module that code imports, and the manifests it reads. Eleven files changed after v2.0.0: the prediction validator, the blinder, the error handling of the generator and of the holdout runner, the rules, the log reader, the model runner, the flight driver, the scorer's failure report and split check, the package start-up file and the scorecard's asset paragraph. `published/v4/holdout/execution.json` lists each one with its v2.0.0 digest and the reason, and a test fails if a hashed file changes without such a note.

For binary replay, download both assets into the repository root, then run:

```sh
sha256sum -c sitl-log-triage-v2-holdout-blind-bins.tar.gz.sha256
tar -xzf sitl-log-triage-v2-holdout-blind-bins.tar.gz -C published/v4/holdout
python3 -m pytest -q tests/test_holdout.py
```

A copy of the v2.0.0 or v2.0.1 archive passes too: the test blinds it again and checks the result against the v2.0.2 digests in the inventory.

To prepare the identical model observations, run `python3 -m triage.telemetry_packet published/v4/holdout/blind reports/v4/packets`. On Windows with an authenticated CLI, run `python -m triage.model_eval VENDOR reports/v4/packets reports/v4/VENDOR`, substituting `codex`, `claude` or `gemini` for VENDOR in both places. Gemini uses the Google Antigravity CLI selected by `TRIAGE_GEMINI_CLI`, which must be a fully qualified path outside the working directory to an existing program file. On Windows its name must end in `.exe`, `.com`, `.bat` or `.cmd`, because Windows adds `.exe` to a name without an extension and would start a different file. The runner looks for each CLI only in fully qualified `PATH` directories and under `%APPDATA%`. On Windows that means a drive letter with a root or a UNC share, so `\tools`, `/tools` and `C:tools` are refused, and a `\\?\` prefix is accepted only before one of those (`\\?\C:\` or `\\?\UNC\server\share`), never on its own or before another device such as `\\?\UNC` or `\\.\pipe`. It resolves links, `..` and other names for each location and refuses any that is the working directory or a folder under it, so start it from the repository root, not from a folder that contains `%APPDATA%`. The runner checks each program again just before it starts it and hands Windows that exact file, so no search or added extension changes which file runs. Importing `triage` also sets `NoDefaultCurrentDirectoryInExePath` so Windows does not start programs from the working directory either. The driver retains successful CLI transcripts locally for audit and parser replay. The input contains only numeric flight observations and the common task instruction. CLI sessions start in fresh temporary directories, and retained predictions must pass tool-activity checks.

To join new per-flight model records, run `python3 -m triage.collect_predictions published/v4/holdout reports/v4 reports/v4/rescore/predictions`. It checks complete coverage and matching binary and input digests before writing JSONL. For example, rescore Codex with `python3 -m triage.evaluate --data published/v4 --split holdout --predictions reports/v4/rescore/predictions/codex.jsonl --out reports/v4/rescore/codex`. For freshly generated flights, prepare packets from their blind directory, then archive the verified files with `python3 -m triage.seal data/v4/holdout reports/v4/fresh-packets reports/v4/fresh-archive`. Use that archive and its own packets for subsequent model runs.

To rerun the rules, use `python3 -m triage.baseline published/v4/holdout/blind --out reports/v4/baseline.jsonl`. To fly the plan again with the pinned generator dependencies, use `bash scripts/netns-run.sh python3 -m triage.holdout --fly`. New flights receive fresh opaque IDs and can differ in recorded timing. The published inventory identifies the exact bytes scored here.

## Release 1: original comparison

The [release 1 overlap audit](../results/v1-overlap.md) rescores all four archived tools on the original 54 flights, the 31 repeated fault cases and the 11 unseen fault cases. Those 11 cover six classes. The rest of this reference describes release 1, including its original audit, tooling and publication limits.

This is the wording of the independent audit, unchanged:

> On 54 held-out ArduPilot simulator logs with 42 single injected faults and 12 clean flights, a frozen Claude agent
> with one blinded-log Python tool scored 0.971 seven-fault-class event macro F1 against 0.606 for the frozen rules, a
> gain of 0.365 (paired log-bootstrap 95% interval 0.243 to 0.536), and neither flagged a clean flight.

The audit verdict was "sound with caveats". Read the [Caveats](#caveats) section before you quote the number. The
caveats are part of the result.

## Results on the test split

54 logs: 12 clean, 42 with one fault. There is one retained pass per frozen tool. A prediction is a hit when the
class is right and the predicted onset lies between 2 s before the true onset and 5 s after the true end. Every
other prediction is a false report.

| Tool | Macro F1 (seven fault classes) | Hits | Misses | False reports | Clean flights flagged | Median onset error | Wall time per log |
|---|---|---|---|---|---|---|---|
| Autopilot self-report (floor) | 0.17 | 4 | 38 | 0 | 0 of 12 | 0.99 s | 0.5 s |
| Rule baseline | 0.61 | 21 | 21 | 8 | 0 of 12 | 0.36 s | 0.5 s |
| LLM agent (primary) | 0.97 | 40 | 2 | 0 | 0 of 12 | 0.08 s | 40.6 s |
| LLM agent with the baseline's output as a second tool (secondary) | 1.00 | 42 | 0 | 0 | 0 of 12 | 0.10 s | 43.6 s |

Per class. Each cell is hits / false reports / F1.

| Fault class | Faults | Self-report (floor) | Rule baseline | LLM agent |
|---|---|---|---|---|
| `gps_loss` | 5 | 0 / 0 / 0.00 | 3 / 5 / 0.46 | 4 / 0 / 0.89 |
| `gps_glitch` | 10 | 1 / 0 / 0.18 | 2 / 0 / 0.33 | 10 / 0 / 1.00 |
| `baro` | 6 | 0 / 0 / 0.00 | 6 / 3 / 0.80 | 5 / 0 / 0.91 |
| `compass` | 9 | 0 / 0 / 0.00 | 3 / 0 / 0.50 | 9 / 0 / 1.00 |
| `vibration` | 5 | 0 / 0 / 0.00 | 3 / 0 / 0.75 | 5 / 0 / 1.00 |
| `battery_sag` | 4 | 0 / 0 / 0.00 | 1 / 0 / 0.40 | 4 / 0 / 1.00 |
| `rc_loss` | 3 | 3 / 0 / 1.00 | 3 / 0 / 1.00 | 3 / 0 / 1.00 |
| All | 42 | 4 / 0 | 21 / 8 | 40 / 0 |
| Macro F1 | | 0.17 | 0.61 | 0.97 |

Paired bootstrap over logs, 10,000 resamples, test split:

| Comparison | Difference in macro F1 | 95% interval |
|---|---|---|
| LLM agent against rule baseline (the registered comparison) | +0.365 | 0.243 to 0.536 |
| LLM agent with baseline tool against rule baseline | +0.394 | 0.277 to 0.567 |
| With the baseline tool against without | +0.029 | 0.000 to 0.097 |

The last row does not show that the two agent variants are equal, and it does not measure how repeatable the model
is.

The two faults the primary agent missed were both the weakest level of their kind: a drift of 0.08 m/s on both
barometers, and a GPS byte loss of 0.3%.

The dev split (36 logs: 8 clean, 28 faults) gave macro F1 0.18 for the floor, 0.63 for the rules, 0.91 for the agent
and 1.00 for the agent with the baseline tool. The agent's gain over the rules on dev was 0.28 (95% interval 0.14 to
0.50). Dev is development evidence, not a held-out result. See the caveats.

Full tables: `results/2026-11-29-stage3-test.md` and `results/2026-11-29-stage3-dev.md`. Earlier stages:
`results/2026-11-29-first-scores.md` (manifest version 2) and `results/2026-11-29-v3-scores.md` (version 3, rule
baseline). Those four files are the records written at the time. Where they disagree with this reference, this reference
has the wording corrected by the audit.

### The bar, fixed before any test score

`EVAL-PLAN.md` registered four conditions for "the agent beats the baseline" before the baseline was scored:

1. Macro F1 higher by at least 0.10, with a paired bootstrap 95% interval that excludes zero. Result: +0.365,
   interval 0.243 to 0.536.
2. No more clean flights flagged than the baseline. Result: 0 of 12 against 0 of 12.
3. Median onset error at most 2 s worse. Result: 0.08 s against 0.36 s.
4. Cost stated next to the result. There is no pass mark for cost. Result: see the next section.

### Cost

| Per log, test split | LLM agent | Rule baseline |
|---|---|---|
| Wall time, mean | 40.6 s | 0.5 s |
| Input tokens, all kinds | 77,255 (63,065 read from cache, 14,178 written to cache, 13 uncached) | none |
| Output tokens | 3,155 | none |
| Tool calls, mean | 5.9 | none |

That is about 41 s and about 80,000 tokens for each log. The runs went through the Claude Code command line tool, and
its output recorded subscription use, not metered API use. There is no billing evidence either way, so this
repository makes no statement about what was charged. The tool reported a list-price equivalent of about 0.19 USD
for each log.

## Caveats

These come from the independent audit and from the limits recorded during the work.

1. **A simulator benchmark, not real flights.** One vehicle (an ArduPilot Copter 4.7.2 SITL quadcopter) flew a
   short square mission. Each log has zero or one temporary fault, injected in a narrow time window. The clean
   flights contain few difficult manoeuvres. Performance on real flights, on simultaneous faults and on faults that
   persist was not measured.
2. **Simulator faults are tidy.** Many faults end with a sharp return step. The weak-pack battery fault resets the
   charge, which steps the voltage at its start and end. Horizontal GPS position has no ordinary noise. These
   signatures make diagnosis easier than it would be on a real vehicle.
3. **The comparator is a specific, older rule set.** The rules were written and frozen on the earlier, easier
   manifest version 2. Version 3 fault difficulty was then calibrated against those rules, with a target of rule
   baseline macro F1 between 0.5 and 0.7 on the pilot split. The result shows a gain against that implementation on
   fresh flights from a known generator. A rule set retuned for version 3 would close some of the gap. That
   comparison was not run.
4. **Dev was development-informed.** Before the agent prompt was written, its builder had seen 15 labelled dev
   misses of the baseline, with run ids, magnitudes, signal traces and three false reports. The prompt asks for
   checks that address those known failure modes (GPS position against speed, stale redundant readings, onset
   against return steps). The pilot split also supplied direct examples. How much dev exposure contributed cannot be
   measured. The dev score is descriptive only.
5. **Test faults overlap pilot and dev in kind.** 31 of the 42 test faults reuse a combination of class, variant and
   severity that also appears in pilot or dev. The planned test design was in the repository while the agent was
   built. The test flights and model sessions were held out, and the audit found no evidence that test answers
   entered the prompt. Shared fault mechanisms still limit any claim of independent replication or of
   generalisation to new kinds of failure.
6. **What the headline number measures.** Macro F1 is the mean F1 over the seven fault classes. It does not include
   a "none" class. Clean flights are measured separately: 0 of 12 were flagged. That is an observation on 12
   flights, and the Wilson 95% upper bound on the false alarm rate is about 24%. As a sensitivity check, the audit
   added an eighth "no fault" class: agent 0.965 against rules 0.600, gain 0.365 (95% interval 0.248 to 0.522).
7. **Small numbers.** There are 3 to 10 test faults in a class. Per-class numbers are a rough guide. Only the
   overall numbers carry weight.
8. **Onset error.** The median absolute onset error of 0.08 s (0.0795 s) covers the 40 matched events only, under
   the registered window, which is permissive (from 2 s before the true onset to 5 s after the true end). The
   largest error on a matched event was 4.46 s.
9. **Cost and billing.** About 41 s and about 80,000 tokens for each log (77,255 input tokens including cache reads
   and writes, 3,155 output), against 0.5 s for the rules. The usage is recorded as command line subscription use.
   The earlier results files say that no money was charged, and so does the `cost.billing` field in each line of
   the published agent prediction files. That goes beyond the billing evidence available.
10. **The interval holds the model's answers fixed.** The bootstrap resamples the 54 flights and reuses each saved
    answer. It does not cover a rerun of the model, another simulator or real vehicles. There is one retained pass
    for each frozen variant on each split. Run-to-run spread was not measured.
11. **"Nothing was changed after any score" needs three qualifications.** No committed change to the agent, the
    model setting, the rule thresholds, the scorer or the manifest follows the agent freeze. Before the freeze:
    the scorer and the comparison command were changed once after baseline scores existed, to load joined splits
    (the audit found matching, F1 and bootstrap arithmetic unchanged in that diff); version 3 was calibrated in two
    pilot rounds; and the agent prompt went through two pilot rounds.
12. **Redundant sensors are not identical in the simulator.** An earlier results file says they are, and
    `FAULTS.md` said so too ("the redundant sensors log the same values") until it was corrected after review.
    The audit measured the 12 clean test flights: magnetometer X matched on all 10,690 sample pairs, but barometer
    altitude differed on 10,653 of 10,690 pairs and IMU acceleration X on all 26,718. A nonzero difference is
    normal for those channels. Small, regular differences can still make a partial fault stand out.
13. **One correction to the leakage account.** In one dev session of the secondary variant, the model searched the
    parameter records for a battery parameter. The search was not empty, as first reported: it returned the
    ordinary `BATT_CAPACITY=3300` and a battery series. It returned no simulator parameter, and the same capacity
    value is in all 90 dev and test logs. No test session made such a search.
14. **What the model could see.** Each session saw the split name, the variant name and its own opaque log id in
    its working directory path. Every tool can tell that a log comes from a simulator.
15. **Limits of the provenance.** The freeze hash pins the local prompt, tool code and driver, and the requested
    model id. It does not pin the provider's model weights. The command line tool ran as the normal Windows user:
    the isolation rests on the model having no tool except the jailed one, not on a separate account. The audit
    checked the retained session transcripts and found one first-attempt session for each log and variant, with no
    retry. Those local records are mutable. They cannot certify how many times a deterministic scorer was run, or
    rule out a run that left no record.
16. **What is not in this repository.** The raw logs, the blinded logs and the session transcripts are held back
    (see below). A reader can rescore the saved predictions against the labels, and can check the commit order,
    but cannot repeat the audit's transcript and byte-level blinding checks from this repository alone.

## What is in this repository

| Path | What it is |
|---|---|
| `EVAL-PLAN.md` | The registered plan: question, splits, metrics, leakage rules, the bar, and the status notes written at each stage. |
| `FAULTS.md` | The simulator parameters of each fault. |
| `manifest/v4.json` | Release 2 holdout plan. Earlier manifests are reference splits for the overlap check. |
| `published/v4/holdout/` | Forty byte-exact telemetry packets, labels, predictions, per-file SHA-256 inventory and operator receipts. |
| `manifest/` | Release 1 registered run lists. `v3.json` is the frozen plan for the result above (pilot, dev, test and an unflown reserve block `test_ext`). `v3-cal1.json` and `v3-cal2.json` are the calibration rounds. `v1.json` and `v2.json` are the earlier, easier versions. |
| `triage/faults*.py`, `triage/manifest*.py` | The fault catalogue and the code that builds each manifest from one master seed. |
| `triage/sitl.py`, `triage/generate.py`, `triage/dflog.py` | The generator: fly a run in SITL, inject the fault, write the raw log, the blinded log and the label. |
| `triage/baseline.py`, `triage/logread.py` | The rule baseline and its log reader. Thresholds unchanged since commit `b7c72b0`. |
| `triage/selfreport.py` | The floor: repeats only the errors the autopilot logged. |
| `triage/schema.py` | The prediction format every tool writes, and its validator. |
| `triage/evaluate.py`, `triage/compare.py` | The scorer, the failure report and the paired bootstrap comparison. |
| `triage/onset_diagnostic.py` | A check beside the scorer: the best constant onset for a split, and every system scored again under a stricter onset window. |
| `.github/workflows/ci.yml` | Runs the tests, the protocol hash check, the scorecard regeneration and the onset diagnostic on every push. |
| `agent/` | The LLM agent and its sandbox: prompt, tool code, driver, and `FROZEN.json`. |
| `published/v3/dev`, `published/v3/test` | For each split: `labels/` (ground truth, one file for each log) and `predictions/` (one JSON Lines file for each of the four tools, one line for each log). |
| `results/` | The score tables as written at each stage. |
| `scripts/` | Shell entry points for generation and scoring, and the private network namespace wrapper. |
| `tests/` | 299 tests covering synthetic fixtures, archived scores, blinding (link counters, logger statistics and damaged logs included), the flight driver's arming schedule, the agent freeze record, the CI steps, holdout packets, protocol hash coverage, the prediction validator, the onset diagnostic and program lookup and launch. One binary replay test requires a binary archive (a v2.0.0 or v2.0.1 copy is blinded again and checked against the v2.0.2 digests). Three program-lookup tests run only on Windows. |

### Release 1 material held back

- **Raw and blinded `.BIN` logs.** Each log is about 6 MB to 10 MB. The blinded dev and test logs alone are about
  530 MB. They are not in the repository. The regeneration commands are below. A seed fixes the plan of a run, not
  the physics, so a regenerated flight is close to the original but not identical, and it gets a new opaque id.
- **Model session transcripts and sandbox run records.** About 1.4 GB, with local paths in them. Not published.
- **Failure reports** (`*.failures.md`). They need the blinded logs. `python3 -m triage.evaluate` rebuilds them when
  the logs are present.

The published prediction files are the saved ones with two fields replaced in each agent line:
`agent.context.cwd` keeps the run directory name but not the local sandbox root, and
`agent.context.memory_paths` (a path under the local user profile) is redacted. Nothing else differs. Scoring the
published files reproduces the saved metrics exactly.

Some files still name local defaults, for example `D:/triage-sandbox` in `agent/sandbox.py`. The eight files under
the freeze hash are byte-identical to what was run, so they were not edited for publication. See
[Running it elsewhere](#running-it-elsewhere) for what they assume about the machine.

For Release 1, commit order records which artifacts were registered before scoring. `EVAL-PLAN.md` is the registered plan and keeps its original wording, including one internal label, "FD
default". That label means a default chosen by the AI agent that coordinated the project (not the triage agent
under test). Collin could override it.

## The agent design and the sandbox

- **One model session for each log.** The driver (`agent/run_agent.py`) starts the Claude Code command line tool
  once for each blinded log (`claude -p`) and reads one JSON answer in the prediction format.
- **One tool.** The model has no built-in tool: no file reading, no shell, no web. Its only tool is `python`, a
  Python session with that one log already loaded as arrays (`agent/server.py`, `agent/dfl.py`). The reader is
  generic. It holds no thresholds and no fault rules. The model writes its own analysis code, about 6 tool calls for
  each log.
- **The prompt** (`agent/prompt.md`) has the seven class names with a one-line meaning each, the rule that a false
  alarm is as bad as a miss, a screening list of sensor groups, and two physics notes added after the first pilot
  round. Its builder had already seen the labelled dev misses of the baseline (see caveat 4). It has no counts, no
  time ranges, no magnitudes and no example from any split. A test checks the wording.
- **The secondary variant** adds a second tool, `baseline_report`, which returns what the rule baseline said about
  that log, and one prompt paragraph (`agent/prompt-baseline-addendum.md`).
- **Model.** `claude-opus-5-5`, effort medium, through Claude Code 2.1.332.
- **Frozen hash.** `fca1aed942b67f4f15a249c325a704892f247212355efb1ef295c9a0e17c1765`, in `agent/FROZEN.json`,
  committed in `58ad4a9` before any dev or test score. It is a SHA-256 over the two prompt files, `dfl.py`,
  `server.py`, `jail.sh`, `jail_probe.py`, `run_agent.py` and `sandbox.py`. The driver holds the model id, the
  effort setting and every command line flag, so a change to any of them changes the hash. Every dev and test
  prediction carries the first 16 characters. `python agent/freeze.py --check` compares the code with the record.

The sandbox, layer by layer:

| Layer | What it does |
|---|---|
| A copy outside the repository | `agent/sandbox.py` copies the blinded logs of one split to a new directory outside the repository, with the tool code and a file of SHA-256 hashes, and checks that nothing else is there. |
| No built-in tools | The command line tool runs with `--tools ""`, `--strict-mcp-config`, `--setting-sources ""`, `--disable-slash-commands` and permission mode `dontAsk`. |
| A jail for the one tool | The Python tool runs in WSL inside bubblewrap (`agent/jail.sh`). The jail holds the system `/usr` (read-only), the tool code and one blinded log. It has no Windows drive mount, no repository, no labels, no home directory, and its own empty network namespace. Two limits: a network namespace does not cover `AF_VSOCK`, so a process in the jail can still connect to the Windows host's WSL service ports, and the probe does not test that. The read-only `/usr` also shows the WSL copy of the Windows driver store. Neither holds labels. |
| An empty working directory | Each session starts in a new empty directory, so no project instruction file or memory loads. |
| A probe before every run | `agent/jail_probe.py` runs inside the jail first. It tries paths that hold the truth, lists every file it can see, tries to write to the log, and tries network connections. The run aborts if anything is reachable. |
| Scoring outside | Only `triage.evaluate` reads labels. It runs after the agent has finished. |

`tests/test_agent_sandbox.py` (16 tests) checks the sandbox copy and the jail on fixtures. Blinding removes the
simulator-truth records and every `SIM_` parameter record from a log. The release 1 logs also kept the `MAV` and
`UART` link counters, which carry the injection times. No retained session read them (see
[Blinding fix in v2.0.1](#blinding-fix-in-v201)). They also kept the `DSF` logger statistics, and the transcripts have not
been scanned for those (see [Second blinding fix, v2.0.2](#second-blinding-fix-v202)). The blinder now removes all three. Blinded logs are named by a random 12-hex id
that says nothing about the run, the seed or the fault. The times inside a log do: see
[Arm time separates clean and faulted flights](#arm-time-separates-clean-and-faulted-flights).

## How to reproduce

### Requirements

- Linux or WSL (the work used Ubuntu 22.04) with Python 3.10, `pymavlink`, `numpy` and `pytest`.
- For generation: ArduPilot (<https://github.com/ArduPilot/ardupilot>) at `~/src/ardupilot`, commit `fb773567`
  (Copter 4.7.2), with a built `build/sitl/bin/arducopter`; and the separate `precision-landing-lab` repository
  (<https://github.com/CollinCraig/precision-landing-lab>) at `~/sitl-triage-deps/precision-landing-lab`, commit
  `a206125b`, with no local changes. The generator uses that repository's pinned simulator launcher
  (`scripts/sitl-up`) and its wall-power check (`lab/power.py`) and does not copy them. `SITL_SRC_DIR` and
  `PLL_DIR` override the two paths. Without that repository the generator does not run.
- For the agent: Windows with WSL and bubblewrap, and the Claude Code command line tool logged in with a
  subscription. The driver refuses to run when an API key is set. The frozen driver assumes more than that about
  the machine. See [Running it elsewhere](#running-it-elsewhere).

To fetch the two generation dependencies at the pinned commits:

```
git clone https://github.com/ArduPilot/ardupilot ~/src/ardupilot
git -C ~/src/ardupilot checkout fb773567
git -C ~/src/ardupilot submodule update --init --recursive
git clone https://github.com/CollinCraig/precision-landing-lab ~/sitl-triage-deps/precision-landing-lab
git -C ~/sitl-triage-deps/precision-landing-lab checkout a206125b
```

Then build the Copter SITL binary in `~/src/ardupilot` (`./waf configure --board sitl`, then `./waf copter`).

### Check the published numbers without a simulator or a model

From Linux or WSL, in the repository directory:

```
python3 -m pytest -q tests
python3 -m triage.manifest_v3 --check
python3 agent/freeze.py --check
python3 -m triage.evaluate --data published/v3 --split test --predictions published/v3/test/predictions/agent-plain.jsonl --out /tmp/agent-plain
python3 -m triage.evaluate --data published/v3 --split test --predictions published/v3/test/predictions/baseline.jsonl --out /tmp/baseline
python3 -m triage.compare --data published/v3 --split test --baseline published/v3/test/predictions/baseline.jsonl --candidate published/v3/test/predictions/agent-plain.jsonl
```

The other prediction files are `selfreport.jsonl` and `agent-baseline.jsonl`. For the dev split, keep
`--data published/v3`, pass `--split dev` and take the prediction files from `published/v3/dev/predictions/`:

```
python3 -m triage.evaluate --data published/v3 --split dev --predictions published/v3/dev/predictions/agent-plain.jsonl --out /tmp/dev-agent-plain
python3 -m triage.evaluate --data published/v3 --split dev --predictions published/v3/dev/predictions/baseline.jsonl --out /tmp/dev-baseline
python3 -m triage.compare --data published/v3 --split dev --baseline published/v3/dev/predictions/baseline.jsonl --candidate published/v3/dev/predictions/agent-plain.jsonl
```

Without the blinded logs the failure report says "(log file not found)" in place of each log excerpt. The metrics
are not affected.

### Generate the logs

```
scripts/gen-dataset-v3.sh pilot
scripts/gen-dataset-v3.sh dev
scripts/gen-dataset-v3.sh test --allow-test
```

Each command flies the registered runs of that split in a private network namespace (`scripts/netns-run.sh`) and
resumes after an interruption. A run takes about 35 s at the default simulator speed-up of 4. Output goes to
`data/v3/<split>/raw`, `data/v3/<split>/blind` and `data/v3/<split>/labels`. The generator refuses to run when the
manifest or `triage/` has uncommitted changes, and refuses the test split without `--allow-test`.

The registered test split has been used once as a held-out set. Flying it again gives new flights of the same
plan, not a new held-out set. For a fresh held-out score, use the reserve block `test_ext` (registered, never
flown) or a manifest from a new master seed.

### Run the reference tools and score them

```
scripts/run-eval.sh test baseline v3
scripts/run-eval.sh test selfreport v3
```

This writes predictions, a metrics table, a metrics JSON file and a failure report to `reports/v3/test/`.

### Run the agent

From Git Bash on Windows, in the repository directory:

```
export NoDefaultCurrentDirectoryInExePath=1
python agent/run_agent.py --require-frozen --blind data/v3/test/blind --name test --variant plain --out reports/v3/test/agent-plain.jsonl
python agent/run_agent.py --require-frozen --blind data/v3/test/blind --name test --variant baseline --baseline reports/v3/test/baseline.jsonl --out reports/v3/test/agent-baseline.jsonl
```

Each run builds a new sandbox directory, checks it, runs the jail probe, and then starts one model session for each
log. The driver refuses to overwrite a predictions file. A rerun uses whatever the provider serves under the same
model id, so it will not reproduce the saved answers exactly.

### Score the agent

```
python3 -m triage.evaluate --data data/v3 --split test --predictions reports/v3/test/agent-plain.jsonl
python3 -m triage.compare --data data/v3 --split test --baseline reports/v3/test/baseline.jsonl --candidate reports/v3/test/agent-plain.jsonl
```

### Plug in another tool

1. Give the tool a copy of `data/<tag>/<split>/blind/` and nothing else from this repository. Blind directories
   written before the `DSF` fix still hold the `DSF` logger statistics, and those from before v2.0.1 also the `MAV`
   and `UART` link counters. Rewrite them from the raw logs first with
   `python3 -m triage.generate --manifest v3 --split <split> --reblind`.
2. The tool writes one JSON line for each log in the format of `triage/schema.py`. The validator rejects a line with its line number when a number is not finite, `onset_s` or a cost is negative, `end_s` is before `onset_s`, or `confidence` is outside 0 to 1.
3. Score the file with `python3 -m triage.evaluate`.

The tool must never see labels, raw logs, `manifest/`, `published/`, `results/` or `reports/`.

## Running it elsewhere

Release 2 can be rescored from the compact packets and published predictions in a fresh clone. Load the [v2.0.1 binary asset](https://github.com/CollinCraig/sitl-log-triage/releases/tag/v2.0.1) to re-render the packets and replay the rules. The following driver constraints concern Release 1.

The work ran on one Windows machine with WSL. Some of its assumptions sit in the eight frozen agent files, which
cannot be edited without changing the hash that every prediction carries. `--require-frozen` refuses to run when
the hash differs. On another machine, either meet the constraints below, or edit the files and drop
`--require-frozen`, which makes it a different agent from the one scored here.

- **Linux or WSL for everything except the agent driver.** `triage/sitl.py` imports `fcntl`, which Windows Python
  does not have, so the tests, the generator and the scoring commands run under Linux or WSL. The scoring examples
  write to `/tmp`.
- **WSL distro name.** `agent/run_agent.py` starts the jail with `wsl.exe -d Ubuntu-22.04`. The distro must have
  exactly that name.
- **Path of `claude.exe`.** The driver runs
  `%APPDATA%\npm\node_modules\@anthropic-ai\claude-code\bin\claude.exe`, where a global npm install of Claude Code
  puts it on Windows. Another install location is not found. The saved runs used version 2.1.332.
- **Working directory on Windows.** The frozen `agent/run_agent.py` and `agent/sandbox.py` start `git` and
  `wsl.exe` by bare name, and the driver builds the `claude.exe` path from `%APPDATA%`, which becomes a path
  relative to the working directory when `APPDATA` is unset. Windows looks for a bare program name in the working
  directory before `PATH`. Start the driver from the repository root with `APPDATA` set, after
  `export NoDefaultCurrentDirectoryInExePath=1` in Git Bash. The driver does not import `triage`, so the guard in
  `triage/__init__.py` does not cover it, and both files stay as frozen because `agent/FROZEN.json` pins them.
- **System `pymavlink` and `numpy`.** The jail (`agent/jail.sh`) mounts `/usr` read-only and nothing else from the
  distro: no home directory and no virtual environment. `python3` and both packages must be importable from under
  `/usr` in the WSL distro (for example `/usr/lib/python3/dist-packages` or `/usr/local`). A `pip install --user`
  or a virtual environment is invisible inside the jail. `bwrap` must be installed in the distro.
- **Sandbox location.** `agent/sandbox.py` copies each split to `D:/triage-sandbox` by default. On a machine with
  no `D:` drive, set `TRIAGE_SANDBOX_ROOT` to a writable Windows directory outside the repository before starting
  the driver, for example `export TRIAGE_SANDBOX_ROOT=C:/triage-sandbox` in Git Bash.
- **Generation.** `scripts/netns-run.sh` needs `unshare` and `ip` (packages `util-linux` and `iproute2`) and
  unprivileged user namespaces. The generator writes a lock file in `~/.cache` and expects that directory to
  exist.

None of this is needed to check the published numbers. That takes Python with `pymavlink`, `numpy` and `pytest`
on Linux or WSL.

## Safety notes for the simulator

- Every version 3 run flies in a private network namespace with its own loopback. Nothing outside it can reach the
  simulator. The generator also uses a private loopback UDP port (14650 to 14699) that it first proves unused.
  Reason: the pinned launcher always uses port 14550, and an early test of this generator on that port sent its
  commands to another simulator that was live on the same machine.
- The generator stops only the simulator process that it started.
- The generator does not start when the wall-power check cannot confirm wall power.

## Authorship and review

- This project was built with AI coding agents under the direction of Collin Craig. He directed the work, chose the
  size of the test split and approved the publication. The agents wrote the code, ran the simulator, wrote the
  prompt and wrote the reports.
- The model evaluated as the triage agent is `claude-opus-5-5`.
- The evaluation was independently audited before publication by a separate AI agent (Codex) that had no part in
  building it. It rescored the saved predictions with its own code, recomputed the freeze hashes, checked the
  blinding of all 90 dev and test logs at byte level, and read the retained session records. Its verdict was
  "sound with caveats". The one-sentence result and the caveats above follow that audit.
