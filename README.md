# sitl-log-triage

An evaluation of flight-log triage. It injects labelled faults into short ArduPilot Copter SITL flights, keeps the
ground truth away from the tool under test, and scores how well a tool names the fault and its start time. A simple
rule-based baseline is included, so a later agent-assisted tool can be measured against it.

This repository is tooling only. It contains no flight-control code and it never talks to a real vehicle.

Read `EVAL-PLAN.md` for the question, the splits, the metrics, the leakage rules and what counts as beating the
baseline. Read `FAULTS.md` for the simulator parameters of each fault.

## What is here

| Path | What it is |
|---|---|
| `manifest/v2.json` | The registered plan: every run of every split with its seed, fault, wind and mission. `v1.json` is the first plan, kept for the record (see `EVAL-PLAN.md`). |
| `triage/faults.py`, `triage/manifest.py` | The fault catalogue and the code that builds the manifest from one master seed. |
| `triage/faults_v3.py`, `triage/manifest_v3.py`, `manifest/v3*.json` | Version 3, the harder dataset: weaker, gradual and partial faults, GPS and battery noise. `v3-calN.json` are the calibration rounds, `v3.json` is the frozen plan. See `EVAL-PLAN.md`. |
| `triage/sitl.py`, `triage/generate.py` | Fly a run in SITL, inject the fault, write the raw log, the blinded log and the label. |
| `triage/dflog.py` | Byte-level log tools: read the fault times from the raw log, write the blinded copy. |
| `triage/schema.py` | The fixed prediction format every tool writes. |
| `triage/baseline.py`, `triage/logread.py` | The rule-based baseline and its log reader. |
| `triage/selfreport.py` | A second reference tool. It repeats only the errors that the autopilot itself logged. |
| `triage/evaluate.py`, `triage/compare.py` | Scoring, the failure report, and the paired comparison of two tools. |
| `agent/` | The LLM triage agent (Stage 3) and its sandbox: `run_agent.py` (driver, Windows Python), `sandbox.py` (builds and checks the blinded copy outside the repository), `jail.sh` and `jail_probe.py` (the bubblewrap jail in WSL and its self-test), `server.py` and `dfl.py` (the model's one tool: Python over one log), `prompt.md`, `FROZEN.json` (the frozen hash). |
| `results/` | The committed score tables: `2026-11-29-first-scores.md` (version 2), `2026-11-29-v3-scores.md` (version 3 baseline), `2026-11-29-stage3-dev.md` and `2026-11-29-stage3-test.md` (the LLM agent). |
| `scripts/netns-run.sh` | Runs a command in a private network namespace. Every version 3 simulator run uses it. |
| `tests/` | Tests on synthetic fixtures (`tests/synth.py` writes hand-made logs; nothing in it is simulator data). |
| `data/` (not committed) | `data/<split>/raw`, `data/<split>/blind`, `data/<split>/labels`. |
| `reports/` (not committed) | Predictions, metrics tables and failure reports. |

## Requirements

- WSL Ubuntu 22.04 with Python 3.10, `pymavlink`, `numpy`, `pytest`.
- ArduPilot at `~/src/ardupilot`, commit `fb773567` (Copter 4.7.2), with a built `build/sitl/bin/arducopter`.
- `precision-landing-lab` at `~/sitl-triage-deps/precision-landing-lab`, commit `a206125b`, with no local changes.
  This project uses its pinned launcher `scripts/sitl-up` and its wall-power check `lab/power.py`. It does not copy
  them. `PLL_DIR` and `SITL_SRC_DIR` override the two paths.

## Use

All commands run in WSL from the repository directory (`/mnt/c/sitl-log-triage`).

Generate a split (the one command; it resumes after an interruption):

```
scripts/gen-dataset.sh pilot
```

On StarkPC run the same command through the job gate, from Git Bash:

```
MSYS_NO_PATHCONV=1 python 'D:\studio\bin\job_gate.py' run --kind cpu --class P3 --max-minutes 120 \
  --owner sitl-triage --wait -- wsl.exe -d Ubuntu-22.04 -- bash /mnt/c/sitl-log-triage/scripts/gen-dataset.sh pilot
```

Version 3 uses its own script. It flies each run in a private network namespace and refuses to start when the
manifest or `triage/` is not committed. Data goes to `data/<tag>/<split>`, where the tag is `v3-calN` or `v3`:

```
scripts/gen-dataset-v3.sh pilot
scripts/run-eval.sh pilot baseline v3-cal1     # third argument: the tag
```

Run the baseline on a split and score it:

```
scripts/run-eval.sh pilot
scripts/run-eval.sh pilot selfreport      # the same for the autopilot self-report tool
```

This writes `reports/pilot/baseline.jsonl` (predictions), `baseline.metrics.md` (the table), `baseline.metrics.json`
and `baseline.failures.md` (worst misses and false alarms with log excerpts).

Other commands:

```
python3 -m pytest -q tests                      # the tests (synthetic fixtures only)
python3 -m triage.manifest --check              # the manifest file equals what the code builds
python3 -m triage.manifest_v3 --check           # the same for manifest/v3.json
python3 -m triage.baseline data/pilot/blind/<id>.BIN     # predictions for one log
python3 -m triage.evaluate --split dev --predictions my-tool.jsonl      # score any tool's predictions
python3 -m triage.compare --split dev --baseline a.jsonl --candidate b.jsonl
python3 -m triage.compare --data data/v3 --split test,test_ext --baseline a.jsonl --candidate b.jsonl   # doubled test split
python3 -m triage.generate --split pilot --reblind       # rewrite blinded logs after a change to the blinding rules
bash scripts/ps-sitl.sh                         # list running simulators (read-only)
```

A run takes about 35 s at the default simulator speed-up of 4 (`SITL_TRIAGE_SPEEDUP=1` flies in real time).

## The LLM agent

From Git Bash on StarkPC, in the repository directory. It uses the subscription login of the `claude` command line
tool and refuses to run when an API key is set.

```
python agent/run_agent.py --require-frozen --blind data/v3/dev/blind --name dev --variant plain     --out reports/v3/dev/agent-plain.jsonl
python agent/run_agent.py --require-frozen --blind data/v3/dev/blind --name dev --variant baseline     --baseline reports/v3/dev/baseline.jsonl --out reports/v3/dev/agent-baseline.jsonl
python agent/freeze.py --check          # the code still equals agent/FROZEN.json
```

Each run builds a new directory under `D:	riage-sandbox` with a copy of the blinded logs and the tool code, checks
it, runs the jail self-test, and then starts one model session for each log. The model has no built-in tool. Its only
tool runs in a jail that holds one log and has no network. The driver refuses to overwrite a predictions file: a
split is scored once. `EVAL-PLAN.md` ("Stage 3") has the rules.

## How a triage tool plugs in

1. Give the tool a copy of `data/<split>/blind/` and nothing else from this repository.
2. The tool writes one JSON line for each log in the format of `triage/schema.py`.
3. Score the file with `python3 -m triage.evaluate`.

The tool must never see `data/<split>/labels`, `data/<split>/raw`, `manifest/` or `reports/`. See "What a tool
receives, and what it must never see" in `EVAL-PLAN.md`.

## Safety notes for the simulator

- The generator starts the simulator on a private loopback UDP port (14650 to 14699) that it first proves is unused.
  It takes the pinned command from `sitl-up --print`, which runs every pin check, and changes only the port.
  Reason: `sitl-up` itself always uses port 14550. On 2026-11-29 an early test of this generator on port 14550
  sent its commands to another job's simulator that was live on the same port. The private port and a check that
  only one MAVLink peer ever appears prevent that.
- The generator stops only the simulator process that it started.
- The WSL build of the simulator has a different binary hash from the pinned one, so the generator passes its hash to
  `sitl-up`, which prints a warning. The source commit and the defaults file are still checked. Each label records
  the hash.
- The generator does not start when the precision-landing-lab power check cannot confirm wall power.
