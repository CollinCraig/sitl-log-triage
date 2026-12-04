# Evaluation plan

## Release 2 execution record

Manifest v4 specifies 40 flights at simulator speedup 8, with four injections per class and twelve clean flights. Design, generation and scoring took place in one session. Commit order does not establish preregistration for Release 2. Each model saw the same one-second telemetry packet for each flight. The original event window and frozen rules were retained. The [scorecard](results/v2-scorecard.md) records overlap definitions, channel coverage and local-only session evidence.

## Release 1 registered question

A flight log comes in after a flight that had a problem, or had none. Can a triage tool say **which fault happened and
when**? And is an agent-assisted tool (a language model that reads the log with tools) better at this than a short list
of fixed rules, by enough to pay for its cost?

"Better" here means measured on logs that neither tool has seen, with ground truth that neither tool can read.

## The dataset

- **Source.** ArduPilot Copter 4.7.2 SITL, a quadcopter at the CMAC test site. The simulator runs at speed-up 4. Each run is a short scripted flight:
  arm in GUIDED, take off, fly a square, land. About 60 s to 95 s in the air.
- **Faults.** A faulted run has exactly one fault from seven classes: `gps_loss`, `gps_glitch`, `baro`, `compass`,
  `vibration`, `battery_sag`, `rc_loss`. Each fault has a severity from 1 to 3, an onset and a duration. `FAULTS.md`
  gives the simulator parameters for each.
- **Clean runs.** Some runs have no fault. They measure false alarms.
- **Nuisance.** Every run, clean or not, has wind and turbulence from its seed, and its own altitude, speed and square
  size. A tool cannot treat "something unusual" as a fault.
- **Labels.** One file for each log: fault class, variant, severity, onset time, end time, seed. The times come from the
  raw log itself (see `FAULTS.md`). All times are seconds since autopilot boot.
- **Two manifest versions.** Version 1 was flown once for the pilot split, before any scorer existed. Its logs showed
  that with the simulator's test default of zero barometer noise, a frozen barometer in level flight looks exactly
  like a healthy one. Version 2 adds the simulator's own default barometer noise (0.2 m) to every run. Seeds, faults,
  wind and missions are the same. All data and scores are from version 2. `manifest/v1.json` is kept for the record.
- **Seeds.** `manifest/v2.json` lists every run of every split with its seed and its fault. It is built from one
  master seed by `triage/manifest.py`. It was committed before any scorer existed. The git history shows the order.
  The generator refuses to run when the manifest file differs from what the code builds.
- **Not reproducible bit for bit.** A seed fixes the plan of a run, not the physics. Two flights of the same run differ
  slightly.

## The splits

| Split | Runs | Clean | Faulted | Use |
|---|---|---|---|---|
| `pilot` | 12 | 2 | 10 | The baseline rules were written with these logs and their labels open. Results on this split are in-sample for the baseline. They prove the pipeline works. They are not evidence of quality. |
| `dev` | 36 | 8 | 28 (4 for each class) | For work on any tool. A tool builder may look at these labels. |
| `test` | 54 | 12 | 42 (6 for each class) | Held out. See the rules below. |

Rules for the test split:

1. The generator refuses the test split without `--allow-test`.
2. Before the test split is generated, each tool is frozen: one commit for the baseline, one fixed version, prompt and
   model for the agent tool. Write both down.
3. Each frozen tool gets one scored run on the test split. No tool is changed after its test score is seen. If a tool
   must change, generate a new split from a new master seed and report both results.
4. Nobody tunes on test labels. The failure report of a test run contains ground truth and goes to people only.

## What a tool receives, and what it must never see

A tool receives a directory of blinded logs (`data/<split>/blind/*.BIN`), the list of fault classes, and the
prediction format (`triage/schema.py`). It writes one JSON line for each log.

A tool must never see:

- `data/<split>/labels/` (the ground truth) and `data/<split>/raw/` (logs that still contain the fault injection),
- everything in `manifest/`, and `triage/manifest.py`, `triage/manifest_v3.py` and `triage/faults_v3.py`, which list
  every planned fault with its timing,
- any metrics or failure report of the split it is scored on,
- this repository's `reports/` directory.

How the leakage is controlled:

- **Blinding.** The blinded log has no `SIM_*` parameter records and no simulator-truth records. The generator checks
  this for each log.
- **Opaque names.** A blinded log is named by a random id. The id has no link to the run number, the seed or the fault.
- **Sandbox.** An agent tool runs in a working directory that holds only a copy of the blinded logs. It must have no
  read access to this repository's `data/`, `manifest/` and `reports/`. This is the one control that the repository
  cannot enforce. The person who runs the agent must set it up and state how in the result. A proposal is at the
  end of the version 3 section. It is not built.
- **Prompt.** The prompt of an agent tool may contain the class list and the output format. It must not contain the
  number of faulted runs, the onset range, the duration range, or any example from the scored split.
- **Scoring is separate.** `triage.evaluate` is the only code that reads labels. A tool never calls it.

Leaks that remain, and that apply to every tool in the same way:

- Every log is a simulator log of the same vehicle. A tool can tell that from the log.
- In this dataset a fault always starts 20 s to 38 s after arming and lasts 8 s to 15 s. A tool built on the dev split
  can learn that. The baseline does not use it. An agent tool should not be told it.
- Each faulted log has exactly one fault. No tool should rely on that.

## The metrics

A prediction is a **hit** when the class is right and the predicted onset lies between 2 s before the true onset and
5 s after the true end. One fault takes at most one prediction. Every other prediction is a **false alarm**. A fault
with no hit is a **miss**.

Reported for each fault class and for all classes together:

- hits, misses, false alarms, precision, recall, F1, and a 95 % interval for recall,
- macro F1 (the mean of the per-class F1 values), which is the headline number,
- onset-time error for the hits: median absolute error, mean signed error, largest error,
- clean runs with any prediction, and false alarms on clean runs for each flight minute,
- faults that were flagged in the right time window with the wrong class (the confusion list),
- cost for each log: wall time, and for an agent tool the input tokens, output tokens and money,
- a failure report: the worst misses and the false alarms, each with a table of the log's signals around that time.

## The two reference tools

- **`baseline-rules`** (`triage/baseline.py`): fixed thresholds on the log's signals. This is the baseline that an
  agent tool must beat.
- **`autopilot-self-report`** (`triage/selfreport.py`): repeats only the errors that the autopilot itself logged.
  It is a floor. It shows how much of the task the flight controller already solves. A tool that does no better
  than this adds nothing.

## When does an agent-assisted tool beat the baseline?

All four conditions must hold on the test split, with both tools frozen first:

1. **Better at the main job.** Macro F1 is higher by at least 0.10, and a paired bootstrap over logs (10 000 resamples)
   gives a 95 % interval for the difference that does not include zero.
2. **No more false alarms.** The number of clean runs with any prediction is not higher than the baseline's.
3. **Timing not worse.** The median absolute onset error is at most 2 s larger than the baseline's.
4. **Cost stated.** Wall time and money for each log are reported next to the result. There is no pass mark for cost.
   Collin decides whether the gain is worth the price.

If only some conditions hold, the honest result is "no clear win", with the table.

`python3 -m triage.compare` computes condition 1 to 3 from two prediction files on the same split.

## Order of work

1. Register the manifest. Done.
2. Generate `pilot`. Write the baseline rules with the pilot labels open. Done.
3. Freeze the baseline. Generate `dev`. Score the baseline once on `dev`: the first numbers that are not in-sample. Done.
4. Build the agent tool on `dev`.
5. Freeze both tools. Generate `test` with `--allow-test`. Score both once. Apply the four conditions.

## Status after the first dev score (2026-11-29)

Steps 1 to 3 are done. `results/2026-11-29-first-scores.md` has the tables.

- `baseline-rules` on dev (36 logs it was not built on): macro F1 0.94, 26 of 28 faults found, no false alarm on the
  8 clean runs, median onset error 0.2 s, 0.6 s of wall time for each log.
- `autopilot-self-report` on dev: macro F1 0.34, 9 of 28 faults found.

**The dataset is too easy for the question.** Condition 1 asks for a gain of 0.10 in macro F1. The baseline leaves
0.06. As registered, no agent tool can pass on this dataset, however good it is. The cause is the kind of fault:
each one is a sharp step on a quiet signal, and one threshold finds it.

Do not generate the test split of manifest version 2 for the agent comparison. First decide between:

1. **A harder manifest (version 3), recommended.** Add severities below the baseline's thresholds, gradual faults
   (a slow GPS drift, a battery that sags under load), partial faults (one sensor of several), and realistic noise on
   GPS and battery. Aim for a baseline macro F1 between 0.5 and 0.7 on the new pilot split, so both a gain and a loss
   can be seen. Then freeze and go on from step 3.
2. **Keep version 2 and change the question** to "does the agent tool match the baseline at what cost, and does it
   explain the fault better?". That needs a new measure for the quality of the explanation, which this plan does
   not have.

Manifest version 2 stays useful as a regression set: any tool should find these faults.

## Version 3: the harder dataset (registered 2026-11-29)

Option 1 above was taken. These are decisions made for Collin as defaults. He can override any of them.

1. **Harder faults.** Manifest version 3 adds severities under the baseline's thresholds, gradual faults (slow GPS
   drift, a pack that sags under load, slow barometer drift), partial faults (one compass of three, one barometer of
   two, one IMU of two), and GPS and battery noise in every run. `FAULTS.md` has the table. The target is a baseline
   macro F1 of 0.5 to 0.7 on the version 3 pilot split.
2. **Weights.** GPS and compass faults get the most runs and the finest steps: 16 of the 28 dev faults. The trivially
   found cells (GPS switched off, battery step) are thinned to one dev run each and not dropped.
3. **Sizes.** 12 / 36 / 54 as before. Whether to double the test split is decided after calibration and written
   here before any test run.
4. **Speed-up.** One matched pair (same seed, same fault) is flown at speed-up 1 and 4 and compared.
5. **The repository stays local.**
6. **The bar is unchanged** (the four conditions above). It is frozen before any test score.
7. **The agent sandbox stays open.** A short proposal is written. Nothing is built.

Rules for version 3:

- **The baseline is not retuned.** `triage/baseline.py` stays at version 1 with the thresholds frozen at commit
  `b7c72b0`. It is the comparator. It was built on the easy data and that is part of what is measured.
- **Register before flying.** The generator refuses a version 3 manifest that is not committed, and refuses to run
  when `triage/` has uncommitted changes.
- **Calibration.** A calibration manifest (`manifest/v3-calN.json`) allows only its pilot split. Between rounds only
  the magnitudes in `faults_v3.SEVERITY` may change. Seeds, the plan of cells, onsets, durations, sensors, signs and
  nuisance stay the same. At most three rounds. If the pilot score is not in 0.5 to 0.7 after three rounds, stop and
  report.
- **Freeze.** After calibration, `manifest/v3.json` is registered with `FROZEN = True`. Then the dev split is
  generated and each reference tool is scored on it once. Nothing changes after that score.
- **Test is not generated.** `--allow-test` stays unused until the agent tool is frozen.
- **Network.** Every version 3 run flies in a private network namespace with its own loopback. Port 14550 is never
  used.

What the pilot score can and cannot say: the pilot has 10 faults in seven classes, so five classes have one fault
and a class F1 of 0 or 1. The pilot macro F1 moves in coarse steps. It is a rough dial for the calibration, not a
measurement. The dev score is the first measurement.

Before registration, a mechanism probe flew 14 ad hoc runs (10 landed, 4 did not arm) to check that each new
simulator parameter is accepted and does what the source code says. The probe used seeds outside the manifest and the
strongest severity of each new mechanism. No tool was run on the probe logs. It found that the first choice of GPS
byte-loss noise (up to 0.5 %) blocked arming, so the registered noise is at most 0.06 %. It also set the first
byte-loss fault levels: 70 % was a total loss, so the levels became 0.3 % to 1.5 %. The probe logs are in
`data/_probe-v3`.

### Status of version 3 (2026-11-29)

`results/2026-11-29-v3-scores.md` has the tables.

- **Calibration** took two of the three rounds. Round 1: baseline pilot macro F1 0.76. Round 2 lowered one magnitude
  (vibration on both IMUs, severity 2, from 2.6 to 2.1 m/s/s): 0.62, inside the target.
- **Frozen.** `manifest/v3.json`, commit `e6e703a`.
- **Dev, scored once.** `baseline-rules`: macro F1 **0.63**, 13 of 28 faults found, 3 false alarms, no clean run
  flagged. `autopilot-self-report`: macro F1 0.18, 3 of 28. The baseline now leaves 0.37 of macro F1, against 0.06
  on version 2.
- **Every fault the baseline missed leaves a trace** in the blinded log (the results file lists each). So the room
  is real, not a set of faults nobody could find.
- **Speed-up.** Two matched runs at speed-up 1 and 4: the same fault size, the same EKF reaction, the same baseline
  verdict. The flight path differs by centimetres to 0.8 m, about ten times the difference between two speed-up 4
  flights. Speed-up 4 stays the default.

### Test split size (decided 2026-11-29, before any test run)

**The test split is doubled: `test` plus `test_ext`, 108 logs, 24 clean, 84 faults.** This is an FD default that Collin
can override before the test split is generated. **Overridden: see "Test split size, final" below.**

- Why: with 54 logs the GPS and compass classes have 15 and 9 faults, and a class with 9 faults cannot carry a
  per-class statement. Doubling gives 30 and 18. The 95 % interval of the macro F1 difference narrows from about
  0.10 to about 0.06 in a rough estimate that is kind to both sizes.
- What it costs: about 35 more minutes through the job gate, and the agent tool's token cost on 54 more logs. The
  second cost is the real one. If it is too high, fly `test` alone and say so in the result.
- How: `test_ext` is registered in `manifest/v3.json` with its own seeds and the same weights. No registered file
  changes. Generate both with `--allow-test`. Score them together: `--split test,test_ext`.
- No test run exists. The decision can still change. After the first test run it cannot.

### Test split size, final: 54 logs (chosen by Collin 2026-11-29, before any test run)

**54 chosen by Collin 11-29.** The held-out test set is the registered `test` block alone: 54 logs, 12 clean, 42
faults. This overrides the doubled split above. `test_ext` stays registered and is **not** generated. Score with
`--split test`. The cost is the wider interval described above: with 54 logs a true gain of about 0.13 passes
condition 1 roughly three times in four. No test run existed when this was written.

### Stage 3: the agent tool (rules written 2026-11-29, before any agent dev or test score)

- **The tool.** `agent/` holds an LLM agent: one model session for each log, through the subscription command line
  tool `claude -p` (no API key, no per-token charge). The model has no built-in tool. Its only tool is a Python
  session inside a jail that holds that one blinded log (`agent/jail.sh`, `agent/server.py`, `agent/dfl.py`).
- **Two variants.** `llm-agent` (without the baseline) and `llm-agent+baseline-tool` (the same agent, plus a tool
  that returns the frozen baseline's output for that log). **The primary comparison for the four conditions is
  `llm-agent` against `baseline-rules`.** The second variant is reported next to it and gets its own verdict. It
  answers a different question: does the agent add anything on top of the rules?
- **Order.** Prompt and tools are developed on the version 3 pilot split only (`data/v3-cal2/pilot`, labels open).
  Then the agent is frozen: `agent/FROZEN.json` holds a SHA-256 over the prompt, the tool code and the driver (which
  holds the model id, the effort setting and every command line flag). Then each variant is scored on dev once.
  Then `test` is generated and each variant is scored on it once. The driver refuses to write a predictions file
  that already exists and, with `--require-frozen`, refuses to run when the code differs from the frozen hash.
- **Nothing is retuned** after the dev score or after the test score, whatever the scores are.
- **One session for each log, one answer.** A second session for a log is allowed only when the first did not
  finish (command line error, timeout, rate limit, tool server not connected). An answer that finished but cannot
  be read as the prediction format counts as "no fault reported" and is listed in the result.
- **Sandbox.** `agent/sandbox.py` builds the copy outside the repository and checks it. `agent/jail_probe.py` runs
  inside the jail before every run and aborts the run if it can reach anything it should not.
  `tests/test_agent_sandbox.py` proves both on fixtures. This replaces the proposal below.
- **What the builder saw.** The builder of the agent read this plan, `FAULTS.md` and the version 3 results file,
  which describes what the baseline missed on dev. So the agent's prompt was written with knowledge of the fault
  mechanisms and of the baseline's weak points on dev. The prompt itself holds no counts, no time ranges, no
  magnitudes and no example from any split (a test checks the wording). The dev score is therefore a little less
  clean than the test score. The test score is the one that counts.

### Stage 3 result (2026-11-29)

`results/2026-11-29-stage3-dev.md` and `results/2026-11-29-stage3-test.md` have the tables.

- **Frozen agent:** commit `58ad4a9`, agent hash `fca1aed942b67f4f15a249c325a704892f247212355efb1ef295c9a0e17c1765`,
  model `claude-opus-5-5`, effort medium.
- **Dev, scored once:** baseline-rules 0.63, llm-agent 0.91, llm-agent+baseline-tool 1.00 (macro F1).
- **Test (54 logs), scored once:** autopilot-self-report 0.17, baseline-rules 0.61, llm-agent 0.97,
  llm-agent+baseline-tool 1.00. llm-agent against baseline-rules: +0.36, 95 % interval +0.24 to +0.54. Clean runs
  flagged 0 of 12 for both. Median onset error 0.08 s against 0.36 s. 40.6 s of wall time for each log against 0.5 s.
- **Verdict: the agent beats the baseline under the four conditions.** The baseline tool adds no clear gain on top
  (+0.03, interval 0.00 to +0.10).
- **The test split is used up.** No tool may be changed and scored on it again. A changed tool needs a new split
  from a new master seed (`test_ext` is registered and unflown, and can serve once).

### The bar for version 3 (unchanged, frozen before any test score)

The four conditions in "When does an agent-assisted tool beat the baseline?" apply to version 3 as written: macro F1
higher by at least 0.10 with a paired bootstrap interval that excludes zero, no more clean runs flagged than the
baseline, median onset error at most 2 s worse, cost reported. They were not changed after the dev score.

The remaining steps for version 3: build the agent tool on the pilot split; freeze it; score it on dev once;
generate `test` (54 logs); score every tool on it once; apply the four conditions.

### Proposal: a sandbox for the agent tool (superseded by Stage 3 above; kept for the record)

The goal is that the agent can read the blinded logs and nothing that reveals the truth.

1. **A blinded copy outside the repository.** A script copies `data/v3/<split>/blind/*.BIN` into a new directory with
   no path link to the repository, for example `D:\triage-sandbox\<split>-<date>\logs`. The script also writes the
   class list and the prediction format there, and a file of SHA-256 hashes so the copy can be proven unchanged.
2. **No read access to the truth.** The agent runs as its own low-privilege user (a separate WSL user, or a
   container) whose only mounts are the sandbox directory (read-only logs, one writable output directory) and its
   tools. `C:\sitl-log-triage` is not mounted: no `data/*/labels`, `data/*/raw`, `manifest/`, `reports/`, `results/`,
   `triage/manifest*.py`, `triage/faults*.py` and no git history. A check at the start of every agent run tries to
   read a label path and aborts the run if it can.
3. **No network path to the truth.** The agent process has network access to the model API only. No access to the
   host file shares.
4. **Scoring stays outside.** The agent writes `predictions.jsonl`. A person or a separate job copies that one file
   back and runs `triage.evaluate`. The agent never sees a score of the split it is scored on.
5. **Proof in the result.** Each scored result records the sandbox path, the hash file, the user the agent ran as,
   and the output of the label-read check.
6. **Open points.** Which isolation to use on the build machine (a WSL user is the smallest step, a container is stronger),
   and whether the agent may see the dev labels while it is being built (the plan allows it, a second sandbox
   profile would be needed).

## Limits of this design

- **Small numbers.** Six test faults for each class gives a wide interval: 6 hits of 6 still has a 95 % interval of
  about 0.61 to 1.00. Per-class results are a rough guide. Only the overall numbers carry weight. A larger test split
  is the direct fix.
- **Simulator faults are clean.** Each fault is a sharp step on an otherwise quiet sensor. The default barometer noise
  is zero. Real faults are slower, noisier and often partial. A rule that works here can fail on real logs, and the
  gap between the tools can change.
- **One vehicle, one flight shape, one fault at a time.** No fault combinations, no faults before take-off, no long
  missions.
- **Some faults leave almost no trace.** A frozen barometer in level flight and a small compass offset change the log
  very little. A miss there may be the right answer to "is there evidence in this log?".
- **The autopilot reports some faults itself.** RC loss appears in the log as a failsafe message. Finding it is
  reading, not triage.

## Ideas that would make the evaluation stronger

- **Give the agent the baseline's output** as one of its tools, and also run it without. This separates "the agent
  reasons better" from "the agent has better detectors".
- **Add realistic sensor noise** (for example `SIM_BARO_RND 0.2`) to all runs of a new manifest version.
- **Add hard negatives**: clean runs with aggressive manoeuvres, a hard landing, or a mode change by the pilot.
- **Add gradual and partial faults**: a slow GPS drift, one compass of three, a fault that starts before take-off.
- **Add a small set of real logs** with known causes as a qualitative check. They cannot be scored the same way, but
  they show whether the ranking of the tools holds outside the simulator.
- **Report recall by severity.** With more runs for each severity this gives a detection threshold for each tool,
  which is more useful than one recall number.
