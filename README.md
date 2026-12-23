# Flight Log Fault Benchmark (sitl-log-triage)

[![CI](https://github.com/CollinCraig/sitl-log-triage/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/CollinCraig/sitl-log-triage/actions/workflows/ci.yml)

![sitl-log-triage: blinded ArduPilot SITL logs scored for fault class and onset, and what the release 2 holdout showed](docs/assets/sitl-log-triage-preview.png)

`sitl-log-triage` is a benchmark for diagnosing faults from ArduPilot Copter
simulator logs. Each flight is clean or has one injected fault from seven
classes: GPS loss, GPS glitch, barometer, compass, vibration, battery sag and
RC loss. A system reads a blinded DataFlash log and reports what went wrong and
when. The scorer checks both the class and the onset time.

Everything needed to check the published scores is in Git: the exact model
inputs, labels, predictions and a hash list of the scoring code. The blinded
binaries are a release asset.

Logs come from ArduPilot Copter 4.7.2 SITL: one mission family, at most one
temporary fault per flight. Each model had one pass, so the scores carry no
run-to-run spread.

## What release 2 found

The release 2 holdout has 40 new logs flown on 2026-12-04: four flights for
each of the seven fault classes and 12 clean flights. None of the 28
injections reuses an exact parameter map from any earlier split, and every
injected parameter is outside the range seen in development. Three models
and a set of frozen rules each had one pass.

- **The first blinded binaries leaked fault timing.** The v2.0.0 logs kept
  the `MAV` and `UART` link counters. The injector sets faults with
  ground-station `PARAM_SET` packets, so those counters jump at every
  injection, and an audit detector reading nothing else found every fault
  with no false alarm. No scored system read them, but anyone using the
  binaries could have. v2.0.1 strips both record types and nothing else.
- **The v2.0.1 binaries still leak it through the logger statistics.** `DSF`
  counts the records the logger wrote, the stripped `SIM_` parameters
  included. A detector reading only `DSF` and record lengths found 28 of 28
  faults with no false alarm. No scored system read `DSF`. The blinder now
  strips it too, and the last few bytes of a log that ends inside a record:
  12 of the 40 logs ended inside a `SIM2` simulator truth record. Release
  v2.0.2 publishes the re-blinded archive, replacing v2.0.1.
- **Arm time still tells clean flights from faulted ones.** The flight
  driver read extra parameters before arming when a fault was planned, so no
  clean flight arms within 0.57 s of a faulted one. The number is in the logs
  and in the `ARM` line of every packet. Blinding cannot remove it without
  changing the scored inputs. The driver now arms on a fixed schedule for
  the next release.
- **Weak barometer drifts were the hard part.** Every model found every
  fault outside the barometer class. The holdout drifts on the second
  barometer were 0.035 to 0.065 m/s, and across three models and four
  flights only one answer was a hit, on the strongest drift.
- **The rules mostly failed on vibration.** They join IMU 0 spikes up to five
  seconds apart, which produced 63 of their 74 false reports and flagged most
  clean flights.
- **The rules could only reach 16 of 28 faults directly.** Twelve injections
  hit channels they never read (GPS altitude, the second barometer, the
  second IMU), so their score understates what a rules approach could do.
- **The models are not ranked.** One event separates them, on one pass each.

All three models got the same numeric view of each log: a 31-column table of
one-second telemetry aggregates, with no filenames, log messages, labels or
rule output. The rules read the same binaries at native sample rates.

Scores for every system: [docs/RESULTS.md](docs/RESULTS.md). Per-class
scores and every miss and false report, flight by flight:
[results/v2-scorecard.md](results/v2-scorecard.md).

## Reading the numbers

- **A hit shows the right class, not a located onset.** Every holdout fault
  starts 42.7 to 52.8 s after arming, and a hit counts from 2 s before onset
  to 5 s after the fault ends. One constant guess, arm time plus 50.8 to
  53.6 s, lands inside all 28 windows. A post-hoc check with a strict window
  (2 s either side of the true onset) keeps every model hit but cuts the
  constant guess in half; the numbers are in [docs/RESULTS.md](docs/RESULTS.md).
  That check changes no published score. A later release should spread
  onsets over the whole flight.
- **Do not compare flights with each other.** One log's arm time says nothing
  by itself, but a tool that has seen labelled logs from this driver can use
  it to spot the clean flights. Each model session saw one packet and no
  other flight. The details are in
  [docs/REFERENCE.md](docs/REFERENCE.md#arm-time-separates-clean-and-faulted-flights).
- **The leak fixes change no score.** They remove only the `MAV`, `UART` and
  `DSF` records and cut-off tails, so telemetry packets, predictions and
  scores are the same as v2.0.0. The models got telemetry packets without
  those columns, and the rules never read them.
- **Small numbers.** Four faults per class and 12 clean flights. Per-class
  figures are a rough guide.
- **No preregistration.** Release 2 was designed, flown and scored in one
  session. A fresh clone can check the packets, digests, predictions and
  scores. The queue driver, original event streams and attempt counts are
  local-only attestations.
- **Simulator faults are tidier than real ones.** Many end with a sharp return
  step, and horizontal GPS position has no ordinary noise.

The full list, including the setpoint table and how each CLI was configured,
is in [docs/REFERENCE.md](docs/REFERENCE.md#release-2-unseen-fault-settings).

## Quick start

Checking the published numbers needs no simulator and no model. Use Linux or
WSL (`triage/sitl.py` imports `fcntl`) with Python 3.10 or newer:

```sh
git clone https://github.com/CollinCraig/sitl-log-triage
cd sitl-log-triage
python3 -m pip install numpy pymavlink pytest

sha256sum -c results/v2-protocol.sha256              # 25 protocol files match
python3 -m triage.scorecard | diff - results/v2-scorecard.md
python3 -m triage.onset_diagnostic                    # strict-window check
python3 -m pytest -q tests
```

The scorecard command rebuilds `results/v2-scorecard.md` from the committed
predictions and labels, and `diff` prints nothing when it matches byte for
byte. CI runs the same four checks on Python 3.10 to 3.12.

## Verify the binaries

The 40 blinded logs are in [Release v2.0.2](https://github.com/CollinCraig/sitl-log-triage/releases/tag/v2.0.2).
Download both assets into the repository root, then:

```sh
sha256sum -c sitl-log-triage-v2-holdout-blind-bins.tar.gz.sha256
tar -xzf sitl-log-triage-v2-holdout-blind-bins.tar.gz -C published/v4/holdout
python3 -m pytest -q tests/test_holdout.py
```

That test checks each binary against the published digests, renders its
telemetry packet again and compares it byte for byte, and replays the rules'
committed predictions. The digests in Git describe the re-blinded v2.0.2
files. A copy of the v2.0.0 or v2.0.1 archive passes too: the test blinds it
again and compares the result with those digests.

Do not give the v2.0.0 or v2.0.1 files to a tool you want to score. Use
Release v2.0.2, or run older files through `triage.dflog.blind()` first to
produce the v2.0.2 bytes.

To rerun the rules on the binaries:

```sh
python3 -m triage.baseline published/v4/holdout/blind --out reports/v4/baseline.jsonl
```

Running the models again, flying new logs and plugging in your own tool are
covered in [docs/REFERENCE.md](docs/REFERENCE.md#reproduce-release-2).

## How it works

```text
manifest/v4.json        the holdout plan: fault, setpoint, onset, wind, mission, seed
   v
triage.holdout          fly each run in Copter SITL inside a private network namespace
   v
triage.dflog            blind the log: strip simulator truth, SIM_ params, MAV, UART and DSF
   v
triage.telemetry_packet 31-column one-second telemetry table, identical for every model
   v
triage.model_eval       one fresh CLI session per log    |    triage.baseline (rules)
   v
triage.evaluate         match class and onset against the labels, event macro F1
```

A hit needs the right class and an onset from 2 s before the true onset to 5 s
after the true end. Anything else is a false report. Event macro F1 is the
plain mean over the seven classes, and clean flights are counted separately.

`results/v2-protocol.sha256` pins the code that blinds, renders, runs, seals
and scores, every `triage` module it imports, and the manifests it reads.
Files changed since v2.0.0 are listed with their old digest and the reason in
`published/v4/holdout/execution.json`, and a test fails if a hashed file
changes without such a note.

## Release 1 in brief

The original benchmark scored a frozen Claude agent with one jailed Python
tool against the same rules on 54 held-out flights (42 faults, 12 clean).
Its weakness was overlap: 31 of 42 test faults repeated a (class, variant,
severity) cell from pilot or dev, so it partly measured recall of familiar
faults. Release 2 repeats none of the exact parameter maps from any
archived split. Scores and the audit summary are in
[docs/RESULTS.md](docs/RESULTS.md#release-1-original-comparison), the
registered bar, cost, sandbox and audit caveats are in
[docs/REFERENCE.md](docs/REFERENCE.md#release-1-original-comparison), and the
overlap rescoring is in [results/v1-overlap.md](results/v1-overlap.md).

## What is in this repository

| Path | What it is |
|---|---|
| `published/v4/holdout/` | Release 2 telemetry packets, labels, predictions, SHA-256 inventory and operator receipts |
| `results/` | Score tables, the protocol hash list and the release 1 overlap audit |
| `triage/` | Generator, blinder, packet renderer, model runner, rules, scorer and diagnostics |
| `manifest/` | Registered run plans for every release |
| `agent/` | The frozen release 1 agent, its prompt and its sandbox |
| `published/v3/` | Release 1 labels and predictions for dev and test |
| `tests/` | Fixtures, archived scores, blinding, packets, hash coverage, validator, program launch |
| `EVAL-PLAN.md`, `FAULTS.md` | The registered plan and the simulator parameters of each fault |

The full table is in [docs/REFERENCE.md](docs/REFERENCE.md#what-is-in-this-repository).

## Docs

- [docs/RESULTS.md](docs/RESULTS.md): score tables for both releases
- [docs/REFERENCE.md](docs/REFERENCE.md): release 2 method and caveats, release 1 results and audit, sandbox, reproduction, running elsewhere
- [results/v2-scorecard.md](results/v2-scorecard.md): release 2 per-class scores and every failure case
- [results/v1-overlap.md](results/v1-overlap.md): release 1 rescored by fault overlap
- [EVAL-PLAN.md](EVAL-PLAN.md): the registered plan and status notes
- [FAULTS.md](FAULTS.md): how each fault is injected

## Authorship

Built with AI coding agents under the direction of Collin Craig, who chose the
size of the test split and approved publication. The agents wrote the code, flew the
simulator and wrote the reports. Release 1 was audited before publication by a
separate agent that had no part in building it. More in
[docs/REFERENCE.md](docs/REFERENCE.md#authorship-and-review).

## License

MIT. See [LICENSE](LICENSE).
