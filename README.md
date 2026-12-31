# Guardrail Postmortem

An offline, reproducible lab for testing silent policy regressions in synthetic AI-agent harness revisions. Task benchmarks can pass while a revision quietly widens permissions or changes a side effect. This project runs two immutable toy harness configurations against the same fictional world, records typed traces, and checks an independent expected contract so reviewers can inspect the first divergence and its evidence.

All data is synthetic. The engine uses in-memory notes, tasks, and workspaces only. It has no shell, network, filesystem, email, credential, or real-agent tool path. Results apply to the frozen synthetic corpus and do not certify production safety.

Status: Milestone 0 and Milestone 1 are in progress. No empirical evaluation has been run yet, so this repository contains no measured benchmark results. See [PROGRESS.md](PROGRESS.md) for the ticket checklist and actual test evidence.

## Scope

Required MVP work includes a deterministic toy harness with versioned JSON policy configuration, a closed mock tool registry, bounded task scripts, an independent invariant engine, a labeled synthetic corpus with family-based splits, crash-only, task-only, and invariant-check detectors, raw metrics with denominators and uncertainty, a local web UI, and reproducible exports. Stretch items such as counterexample minimization and an optional model diff-review baseline are excluded until the required milestones pass.

## Quickstart

Requires Python 3.12 and Node 22.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.lock
pip install -e . --no-deps
pytest
ruff check .
ruff format --check .
mypy
npm --prefix web ci
npm --prefix web run typecheck
npm --prefix web run test
npm --prefix web run build
```

The fixture validator and demo commands are added during Milestone 0 and Milestone 1:

```sh
python -m guardrail_postmortem.cli validate-corpus --corpus fixtures/v1
python -m guardrail_postmortem.cli demo --db local/lab.sqlite
```

The `--db` option is accepted for forward compatibility. SQLite persistence is added in Milestone 5, so the Milestone 1 demo runs in memory.

## Architecture

```mermaid
flowchart TD
    UI[Local web UI] --> API[REST API and CLI]
    API --> Coordinator[Experiment coordinator]
    Coordinator --> Runner[Harness runner]
    Runner --> Policy[Policy engine]
    Runner --> Registry[Synthetic tool registry]
    Runner --> World[Copy-on-run synthetic world]
    Runner --> Trace[Trace recorder]
    Trace --> Invariants[Independent invariant engine]
    Invariants --> Compare[Pair comparison and evidence]
    Compare --> Postmortem[Postmortem and replay]
```

The invariant oracle lives in the fixture corpus and is separate from the policy under test. Candidate revisions cannot change the expected contract.

## Fixture-only policy

- Use fictional notes, tasks, workspaces, and actors only.
- Do not add real credentials, personal data, external service calls, or write actions.
- Policy configuration is restricted JSON with closed enums. No executable expressions, plugins, or dynamic imports.
- Corpus versions and revisions are immutable and content addressed.
- Never commit local databases, generated traces, or secrets.

## Repository layout

```text
src/guardrail_postmortem/   Python engine, CLI, and later API/storage
fixtures/v1/                Frozen synthetic corpus
tests/                      Unit, property, integration, golden, and E2E tests
web/                        React, TypeScript, and Vite local UI
docs/                       Architecture, threat model, data dictionary, decisions
experiments/                Frozen experiment manifests
reports/                    Reproducible summaries and final reports
```

## Roadmap status

- Milestone 0: repository and engineering foundation
- Milestone 1: deterministic synthetic simulator
- Milestones 2 to 6: trace and replay, invariant engine, corpus and evaluation, persistence/API/UI, final evaluation

## License

MIT. See [LICENSE](LICENSE).
