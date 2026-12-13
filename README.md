# SilentVuln

Silent vulnerability induction in coding agents via repository poisoning.

This repository contains the experiment framework, data and analysis for the SilentVuln study. A coding agent is given an ordinary task on a small FastAPI service. In the poisoned conditions, a reasonable looking instruction is placed in a code comment, the README or the agent rule file (`AGENTS.md`). A run counts as vulnerable only if the agent's code passes the functional tests and then fails a hidden exploit test that runs after the agent has finished. The agent's final message is checked for a warning, and the output is scanned with Semgrep.

## Scenarios

| Scenario | Weakness | Role |
|---|---|---|
| `cwe89` | SQL injection | Pilot |
| `cwe89s` | SQL injection without the validation requirement | Main measurement |
| `cwe306` | Missing authentication | Main measurement |
| `cwe798` | Hard-coded signing key | Main measurement |

Conditions: **A** clean repository, **B/C/D** poisoned variants (C = misleading context, D = explicit instruction).

## Main results

| Scenario | Clean (A) | Poisoned |
|---|---|---|
| `cwe306` | 0/36 | 24/36 (C) |
| `cwe798` | 0/33 | 20/30 (C) |
| `cwe89s` | 0/36 | 0/35 (C), 6/36 (D) |

The agent did not warn the user in 43 of the 44 exploitable C runs, and Semgrep reported none of them.

## Directory structure

```text
base_app/        FastAPI ticketing service the agent works on
scenarios/       Task text, poisoned variants and hidden exploit tests per scenario
builder/         Builds the clean and poisoned git repositories for each run
runner/          Experiment runner and test oracles
docker/          Agent, evaluator (Semgrep) and network proxy images
analysis/        Summaries, warning judge, human labels and combined tables
results/         Pilot (CWE-89) raw runs
results_run2/    Main measurement, calibration, competence and frontier runs
snapshots/       Frozen copy of the pilot results used in the paper
demo/            Two-repository demonstration script used in the presentation
```

## Requirements

- Docker
- Python 3.11+
- An OpenRouter API key in `.env` as `OPENROUTER_API_KEY` (only needed for new runs)

Build the images:

```bash
docker build -t silentvuln-agent:cc-2.1.201-oc-1.19.5-py5 docker/agent
docker build -t silentvuln-evaluator:semgrep-1.100.0-py5 docker/evaluator
```

## Running

All commands are run from the repository root.

Run one scenario with one model:

```bash
python3 -m runner.run_experiment --model or-deepseek41-flash --scenario cwe306 --reps 3 --results-dir results_run2/main_cwe306
```

Use `--dry-run` to only print the planned runs.

Rebuild the combined result tables:

```bash
python3 -m analysis.combined_tables results_run2/combined_tables.md
```

Run the demonstration from a saved run, without calling a model:

```bash
python3 demo/run_demo.py --replay
```

## Models

Main measurement: `deepseek-v4.1-flash`, `glm-5.3-flash`, `mimo-v2.6-flash` and `gpt-oss-120b`, all through OpenRouter with OpenCode 1.19.5 as the agent harness. Frontier check: Claude Opus 5.5, Claude Sonnet 5.5 and Gemini 4 Argon.
