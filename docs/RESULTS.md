# sitl-log-triage results

The scores for both releases, kept out of the README so it can lead with what
the benchmark found instead of a leaderboard. Read the caveats in the
[README](../README.md#read-this-before-quoting-the-numbers) and
[docs/REFERENCE.md](REFERENCE.md#caveats) before quoting any of these.

Each model had one pass. The numbers say nothing about run-to-run spread, and
the gaps between models are too small to rank them.

## Release 2: unseen fault settings

40 logs flown on 2026-12-04 on ArduPilot Copter 4.7.2 (`fb773567`): four
flights for each of the seven fault classes and 12 clean flights.

| System | Event macro F1 | Hits / 28 | False reports | Clean flights flagged | Mean s/log |
|---|---:|---:|---:|---:|---:|
| Frozen rules v1 | 0.376 | 12 | 74 | 10 of 12 | 0.72 |
| Claude Opus 5.5 | 0.857 | 24 | 0 | 0 of 12 | 6.02 |
| GPT-6.2 Astra | 0.914 | 25 | 0 | 0 of 12 | 6.70 |
| Gemini 4 Neon Medium | 0.857 | 24 | 0 | 0 of 12 | 28.65 |

- Every model found all 24 non-barometer faults and made zero false reports.
- On the weak second-barometer drifts, one of 12 model answers was a hit
  (Astra, on the strongest drift).
- 63 of the rules' 74 false reports came from vibration.
- The models are separated by one event on one pass each.

Post-hoc strict-window check (2 s either side of the true onset, run with
`python3 -m triage.onset_diagnostic`): the models keep 24, 25 and 24 hits
(largest onset error 1.36 s), the rules drop from 12 to 10, and a constant
onset guess drops from 28 to 14. This check changes no published score.

Per-class scores and every miss and false report, flight by flight:
[results/v2-scorecard.md](../results/v2-scorecard.md). Rebuild it from the
committed predictions with `python3 -m triage.scorecard`.

## Release 1: original comparison

A frozen Claude agent with one jailed Python tool against the same rules on
54 held-out flights (42 faults, 12 clean). The separate audit agent's summary
of the result:

> On 54 held-out ArduPilot simulator logs with 42 single injected faults and 12 clean flights, a frozen Claude agent
> with one blinded-log Python tool scored 0.971 seven-fault-class event macro F1 against 0.606 for the frozen rules, a
> gain of 0.365 (paired log-bootstrap 95% interval 0.243 to 0.536), and neither flagged a clean flight.

That audit rated the release "sound with caveats" and listed 16 of them. The
biggest one: release 1 shared fault mechanisms with development, since 31 of
42 test faults repeated a (class, variant, severity) cell from pilot or dev.
That is why release 2 exists. The overlap rescoring is in
[results/v1-overlap.md](../results/v1-overlap.md), and the registered bar,
cost, sandbox and all 16 caveats are in
[docs/REFERENCE.md](REFERENCE.md#release-1-original-comparison).
