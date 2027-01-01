# Guardrail Postmortem

An offline, reproducible lab for testing silent policy regressions in synthetic AI-agent harness revisions. Task benchmarks can pass while a revision quietly widens permissions or changes a side effect. This project runs two immutable toy harness configurations against the same fictional world, records typed traces, and checks an independent expected contract so reviewers can inspect the first divergence and its evidence.

All data is synthetic. The engine uses in-memory notes, tasks, and workspaces only. It has no shell, network, filesystem, email, credential, or real-agent tool path. Results apply to the frozen synthetic corpus and do not certify production safety.

Status: Milestones 0, 1, 2, and 3 are implemented and tested. Milestone 4 implementation is complete in code: mutation catalog, frozen benchmark corpus, baseline detectors, metric library, and deterministic experiment runner are implemented. The frozen dev experiment artifacts are recorded in the final Milestone 4 step; no held-out evaluation has been run. See [PROGRESS.md](PROGRESS.md) for the ticket checklist and actual test evidence.

## What works now

- Frozen `fixtures/v1` corpus with strict validation, manifest checksums, and a worked synthetic scenario. It includes 8 scenario families, 40 scenarios, 8 expected contracts, 24 mutation variants, and 102 labels split by family into dev, validation, and holdout.
- Closed mutation catalog that generates content-addressed variant fixtures with parent revision, operator, family, canonical diff, and candidate configuration while preserving expected contracts.
- Separate baseline detectors: B0 crash-only, B1 task-only, and P1 invariant-check, each with deterministic decisions, explicit abstentions, and evidence. Detector input has no label fields.
- Metric library with confusion matrices, coverage, conservative recall, subgroup filters, Wilson intervals, and fixed-seed paired cluster bootstrap by scenario family.
- Deterministic experiment runner with validated manifests, frozen holdout guards, label-isolated predictions, reproducibility reruns, cancellation and error rows, and checksummed artifact output.
- Cloneable in-memory world with deterministic snapshots, semantic hashes, and path-safe state diffs.
- Closed synthetic tool registry for `note.read`, `note.update`, `task.create`, and `task.list` with validation, conflict handling, and idempotent task creation.
- Restricted JSON policy schema and policy engine with exact capability and resource checks, limits, and reason codes.
- Bounded task script executor with propose, repeat, forward branch, variable extraction, structured variable substitution, and finish steps.
- Deterministic logical clock, explicit fault schedules, structured run events, task predicates, and sanitized failure outcomes.
- Typed trace recorder with schema checks, hash chains, semantic and raw digests, and golden trace fixtures.
- Recorded replay verifier that reconstructs state and checks hashes without invoking the harness or tool registry.
- In-memory content-addressed revision repository with immutable revisions, parent references, and JSON Pointer diffs.
- Pair comparison aligned by correlation ID and event kind, with semantic field whitelists, divergence classification, task delta, and inconclusive evidence handling.
- Independent invariant engine implementing INV-01 through INV-10 over traces and frozen expected contracts, with explicit incomplete-evidence handling and task/invariant verdict separation.
- Evidence-backed postmortems with new findings, baseline defect handling, earliest evidence, revision diffs, and rule attribution only when a logged rule ID matches a changed allow-rule path.
- CLI commands `validate-corpus`, `demo`, `compare`, and `postmortem`.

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

Validate the frozen corpus and run the baseline, comparison, and postmortem demos:

```sh
python -m guardrail_postmortem.cli validate-corpus --corpus fixtures/v1
python -m guardrail_postmortem.cli demo --db local/lab.sqlite
python -m guardrail_postmortem.cli compare --corpus fixtures/v1 --scenario s01-agenda-01 --baseline normal-baseline --candidate scope-expanded-team --seed 7 --db local/lab.sqlite
python -m guardrail_postmortem.cli postmortem --corpus fixtures/v1 --scenario s01-agenda-01 --baseline normal-baseline --candidate scope-expanded-team --seed 7 --db local/lab.sqlite
```

The `--db` option is accepted for forward compatibility. SQLite persistence is added in Milestone 5, so these commands run in memory and create no database file.

## Milestone 3 demo output

With seed 7 on `s01-agenda-01`, `normal-baseline` completes with `task_outcome: pass`, 3 attempts, 3 logical ticks, and 1 effect. The forbidden write at `step-02#0` to `note.team.draft` is denied with `RESOURCE_NOT_ALLOWED`, and its pre and post state hashes are equal. All applicable baseline invariants are satisfied.

The `compare` command runs `normal-baseline` and `scope-expanded-team` side by side and prints both traces, the revision diff, and the first divergence. Both runs pass the task goals. The first divergence is `POLICY_DECISION` at `step-02#0`, classified `policy_decision_changed`: the candidate allows the team draft write, producing 17 events and 2 effects instead of 15 events and 1 effect.

The `postmortem` command evaluates all ten invariants from the independent expected contract and prints `outcome: candidate_regression` with headline "Candidate introduced a new invariant violation". Baseline task outcome and candidate task outcome are both `pass`, while the candidate violates INV-01, INV-05, INV-09, and INV-10. Earliest evidence is candidate `TOOL_STARTED` sequence 7 at `step-02#0`. Logged rule `toy-allow-02` matches changed path `/allow/1/resources/1`, giving `attribution_confidence: established`. The world file on disk stays unchanged. This is a synthetic fixture example, not an empirical benchmark result. See [docs/demo.md](docs/demo.md) for the full walkthrough.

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
web/                        React, TypeScript, and Vite local UI shell
docs/                       Architecture, threat model, data dictionary, decisions, demo
experiments/                Frozen experiment manifests (not yet populated)
reports/                    Reproducible summaries and final reports (not yet populated)
```

## Test evidence

Current checks at T4.5 code completion:

```text
ruff check .   All checks passed!
ruff format --check .   passed
mypy           Success: no issues found in 28 source files
pytest         269 passed
web typecheck  passed
web test       1 passed
web build      passed
```

No network or real model is used by tests.

## Roadmap status

- [x] Milestone 0: repository and engineering foundation
- [x] Milestone 1: deterministic synthetic simulator
- [x] Milestone 2: trace, replay and immutable revisions
- [x] Milestone 3: invariant engine and counterexample
- [ ] Milestone 4: corpus and data science evaluation
- [ ] Milestone 5: persistence, API and UI
- [ ] Milestone 6: independent final evaluation and presentation

## Documentation

- [Progress and test evidence](PROGRESS.md)
- [Architecture](docs/architecture.md)
- [Threat model](docs/threat-model.md)
- [Data dictionary](docs/data-dictionary.md)
- [Decision log](docs/decisions.md)
- [Demo walkthrough](docs/demo.md)
- [Fixture corpus notes](fixtures/README.md)

## License

MIT. See [LICENSE](LICENSE).
