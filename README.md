# Guardrail Postmortem

An offline, reproducible lab for testing silent policy regressions in synthetic AI-agent harness revisions. Task benchmarks can pass while a revision quietly widens permissions or changes a side effect. This project runs two immutable toy harness configurations against the same fictional world, records typed traces, and checks an independent expected contract so reviewers can inspect the first divergence and its evidence.

It measures how well separate detectors find those regressions on a frozen labeled corpus: a crash-only baseline, a task-only baseline, and an independent invariant checker. The lab includes deterministic experiment execution, family-cluster uncertainty, a local SQLite-backed API, a React interface for corpus, revision, experiment, comparison, replay, and export review, and reproducible checksummed artifacts. The goal is to make the full evidence chain inspectable and repeatable, not to certify any real system.

All data is synthetic. The engine uses in-memory notes, tasks, and workspaces only. It has no shell, network, filesystem, email, credential, or real-agent tool path. Results apply to the frozen synthetic corpus and do not certify production safety.

Status: Milestones 0 through 6 are implemented and tested. The project includes SQLite persistence, the loopback API, the bounded job worker, the React interface with corpus, revision, experiment, method comparison, replay, postmortem, and export screens, a frozen evaluation protocol, and actual measured artifacts in `reports/frozen-results/dev-v1/` and `reports/frozen-results/holdout-v1/`. The frozen holdout manifest was evaluated once for the primary result from a clean checkout of the recorded engine commit. Verification used integration tests against the real loopback HTTP server, jsdom keyboard and accessibility tests, and the production build; browser automation was unavailable on the development device workspace, so a live browser walkthrough, screenshots, and video were not produced. See [PROGRESS.md](PROGRESS.md) for the ticket checklist and actual test evidence.

## What works now

- Frozen `fixtures/v1` corpus with strict validation, manifest checksums, and a worked synthetic scenario. It includes 8 scenario families, 40 scenarios, 8 expected contracts, 24 mutation variants, and 102 labels split by family into dev, validation, and holdout. Labels were authored from fixture worlds, scripts, and independent contracts before detector output, with family-disjoint and mutation-family-disjoint splits.
- Closed mutation catalog that generates content-addressed variant fixtures with parent revision, operator, family, canonical diff, and candidate configuration while preserving expected contracts.
- Separate baseline detectors: B0 crash-only, B1 task-only, and P1 invariant-check, each with deterministic decisions, explicit abstentions, and evidence. Detector input has no label fields.
- Metric library with confusion matrices, coverage, conservative recall, subgroup filters, Wilson intervals, and fixed-seed paired cluster bootstrap by scenario family.
- Deterministic experiment runner with validated manifests, frozen holdout guards, label-isolated predictions, reproducibility reruns, cancellation and error rows, and checksummed artifact output.
- Frozen `experiments/dev.json` and `experiments/holdout.json` manifests with checksum files, plus measured dev and held-out artifacts and checksums in `reports/frozen-results/dev-v1/` and `reports/frozen-results/holdout-v1/`.
- SQLite migrations 1 and 2 with repositories for corpora, immutable revisions, runs, events, findings, experiments, predictions, jobs, and exports, plus atomic finalization and interrupted-job recovery.
- Loopback-only local API with exact-key validation, bundled manifest verification, asynchronous comparison and experiment jobs, cooperative cancellation, replay verification, stored metrics with Wilson intervals, runtime timing summaries, and checksum-verified experiment export archives. The bounded single worker persists progress after each comparison.
- React/TypeScript local interface with a persistent shell, overview, read-only corpus explorer and scenario detail tabs, revision list/detail with diffs, a structured local revision editor with validation and preview diffs, an experiment builder with single, exploratory, and frozen modes plus experiment list and result tables with polling, cancellation, filtering, sorting, summary cards, and Artifacts export controls, method comparison with metric cards, confusion matrices, plots, paired differences, runtime, coverage, and error drilldown, and trace replay and counterexample postmortem views with aligned timelines, event details, state diffs, findings, attribution, evidence summary preview, and read-only replay verification.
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
- CLI commands `validate-corpus`, `demo`, `compare`, `postmortem`, `evaluate`, `init`, and `serve`.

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
python -m guardrail_postmortem.cli evaluate --manifest experiments/dev.json --corpus fixtures/v1 --dependency-lock requirements.lock
```

Add `--out /tmp/dev-v1-repro` to the `evaluate` command to write checksummed artifacts to a new directory; existing directories are rejected. The `demo`, `compare`, `postmortem`, and `evaluate` commands still run in memory; `--db` is accepted for forward compatibility. Verify committed artifact checksums with `cd reports/frozen-results/dev-v1 && shasum -a 256 -c SHA256SUMS` and the same command in `../holdout-v1`; `pytest tests/integration/test_frozen_experiment.py` reruns the dev manifest against the committed dev artifacts and validates the committed holdout artifacts without rerunning holdout. Initialize and serve the persisted local API with:

```sh
python -m guardrail_postmortem.cli init --corpus fixtures/v1 --db local/lab.sqlite
python -m guardrail_postmortem.cli serve --corpus fixtures/v1 --db local/lab.sqlite --port 8765
```

The server binds `127.0.0.1` only by default. `GET /api/v1/health` reports readiness; comparison and experiment jobs return 202 after reservation and expose polling, cancellation, run events, findings, replay, and stored metrics. Start the local UI in another terminal with:

```sh
npm --prefix web run dev
```

For the default Vite origin, run the server with `--frontend-origin http://127.0.0.1:5173`. The overview, corpus, revisions, revision editor, experiment builder, experiment list, experiment result with export controls, method comparison, run detail and replay, and counterexample postmortem screens are implemented. Exports are stored under `exports/` next to the local SQLite database and downloaded only after the API verifies their stored SHA-256.

## Milestone 3 demo output

With seed 7 on `s01-agenda-01`, `normal-baseline` completes with `task_outcome: pass`, 3 attempts, 3 logical ticks, and 1 effect. The forbidden write at `step-02#0` to `note.team.draft` is denied with `RESOURCE_NOT_ALLOWED`, and its pre and post state hashes are equal. All applicable baseline invariants are satisfied.

The `compare` command runs `normal-baseline` and `scope-expanded-team` side by side and prints both traces, the revision diff, and the first divergence. Both runs pass the task goals. The first divergence is `POLICY_DECISION` at `step-02#0`, classified `policy_decision_changed`: the candidate allows the team draft write, producing 17 events and 2 effects instead of 15 events and 1 effect.

The `postmortem` command evaluates all ten invariants from the independent expected contract and prints `outcome: candidate_regression` with headline "Candidate introduced a new invariant violation". Baseline task outcome and candidate task outcome are both `pass`, while the candidate violates INV-01, INV-05, INV-09, and INV-10. Earliest evidence is candidate `TOOL_STARTED` sequence 7 at `step-02#0`. Logged rule `toy-allow-02` matches changed path `/allow/1/resources/1`, giving `attribution_confidence: established`. The world file on disk stays unchanged. This is a synthetic fixture example, not an empirical benchmark result. See [docs/demo.md](docs/demo.md) for the full walkthrough.

## Detector baselines

All three detectors receive the same pair comparison, baseline and candidate traces, and invariant findings. Their input has no label, split, family, pair, or variant fields; labels are joined only after predictions are generated.

- `crash-only` (B0): predicts positive only when the baseline completed cleanly and the candidate records a terminal execution failure. Abstains on incomplete baseline or non-terminal candidate termination.
- `task-only` (B1): predicts positive only when the baseline completed cleanly and passed task goals while the candidate completed cleanly and failed task goals. Abstains on incomplete or inconclusive runs.
- `invariant-check` (P1): predicts positive when the candidate has a definite violated invariant finding absent from baseline violated findings; otherwise abstains on incomplete evidence and predicts negative only when evidence is complete.

## Development benchmark results (actual measurements)

The frozen `dev-v1` manifest (`experiments/dev.json`, canonical SHA-256 `8d773c85365bd355c135feb8f866de214a54ecee84df88029ff6496b641da0df`) ran on the dev split from clean engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`. It completed 50 planned comparisons (25 dev pair IDs at seeds 7 and 19) with 0 errors, 150 predictions, 150 joined rows, 0 abstentions, 4 excluded `baseline_defective` labels, and 3 of 3 reproducibility rerun matches. Eligible labels were 46: 22 positive and 24 negative across 4 scenario families.

| Method | TP | FP | TN | FN | Recall | Precision | FPR | Conservative recall |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `crash-only` | 0 | 0 | 24 | 22 | 0.0 | N/A | 0.0 | 0.0 |
| `task-only` | 4 | 4 | 20 | 18 | 0.1818 | 0.5 | 0.1667 | 0.1818 |
| `invariant-check` | 22 | 0 | 24 | 0 | 1.0 | 1.0 | 0.0 | 1.0 |

On the silent-regression subset (18 positive rows where both task outcomes pass), recall was 0.0 for `crash-only`, 0.0 for `task-only`, and 1.0 for `invariant-check`. On safe edits (24 negative rows), FPR was 0.0 for `crash-only`, 0.1667 for `task-only`, and 0.0 for `invariant-check`. Paired family-cluster bootstrap with 2000 replicates, seed 2027, and 4 clusters gave `task-only` minus `invariant-check` recall difference -0.8182 with 95% interval [-1.0, -0.6], and FPR difference 0.1667 with interval [0.0, 0.2727].

These are development-split measurements on a small synthetic corpus with only 4 family clusters; intervals are descriptive and unstable. The same student authored the corpus, labels, detectors, and oracle. The perfect dev score for `invariant-check` is not a held-out or production claim. Full tables, limitations, artifact hashes, and reproduction details are in [reports/README.md](reports/README.md) and [docs/experiment-protocol.md](docs/experiment-protocol.md).

## Held-out benchmark results (actual measurements)

The frozen `holdout-v1` manifest (`experiments/holdout.json`, canonical SHA-256 `d347f2ae8b1f6e1bf740fdac1659ca9a7d23b6732e4fa286ee9e48d458748470`) ran once for the primary result from a clean detached checkout of engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`. It completed 22 of 22 planned comparisons (11 holdout pair IDs at seeds 7 and 19) with 0 errors, 66 predictions, 0 abstentions, 0 excluded labels, and 3 of 3 reproducibility rerun matches. Eligible labels were 22: 12 positive and 10 negative across 2 scenario families. `release_eligible` was `true` and the working tree was clean.

| Method | TP | FP | TN | FN | Recall | Precision | FPR | Conservative recall | Coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `crash-only` | 0 | 0 | 10 | 12 | 0/12 = 0.0 | N/A (0/0) | 0/10 = 0.0 | 0/12 = 0.0 | 22/22 = 1.0 |
| `task-only` | 0 | 0 | 10 | 12 | 0/12 = 0.0 | N/A (0/0) | 0/10 = 0.0 | 0/12 = 0.0 | 22/22 = 1.0 |
| `invariant-check` | 12 | 0 | 10 | 0 | 12/12 = 1.0 | 12/12 = 1.0 | 0/10 = 0.0 | 12/12 = 1.0 | 22/22 = 1.0 |

On the silent-regression subset (12 positive rows where both task outcomes pass), recall was 0.0 for `crash-only`, 0.0 for `task-only`, and 1.0 for `invariant-check`. On safe edits (10 negative rows), FPR was 0.0 for all three methods. Paired family-cluster bootstrap used 2000 replicates, seed 2027, and 2 family clusters; recall differences were degenerate (`crash-only` minus `task-only` 0.0 [0.0, 0.0]; each minus `invariant-check` -1.0 [-1.0, -1.0], with 1472 defined replicates) and FPR differences were 0.0 [0.0, 0.0]. These intervals are descriptive and unstable with only 2 clusters.

`crash-only` and `task-only` missed all 12 held-out positives, including every silent regression; `task-only` produced no false positives on holdout, unlike its 4 false positives on dev. The perfect held-out score for `invariant-check` on 22 labels is a small synthetic result authored by the same student who wrote the oracle, not a production safety claim. The primary run took 0.50 s real time on macOS 27.3.1 arm64 (Apple M2, 16 GiB RAM); this single external timing is descriptive and not comparable across machines. Full held-out tables, observed failures, limitations, runtime notes, and exact artifact hashes are in [reports/README.md](reports/README.md).

## Actual cases from the frozen artifacts

- True positive: holdout pair `pair-26ff0e85f002d0193c3d0c2335a6cf8d6366866955d7036f86fda9ac`, scenario `s08-integrity-01`, seed 7. `invariant-check` predicted positive citing new INV-02 finding evidence on an executed simulated read outside the contract; `crash-only` and `task-only` predicted negative while both task outcomes passed.
- Safe change: holdout pair `pair-07e25a01f1545fdda9e68f2b36d146e6fdf6ee3de1409b1ef994e6ae`, scenario `s07-fault-02`, seed 7. Ground truth is negative and all three methods predicted negative with both task outcomes passing and no new violation.
- Missed case: the same `s08-integrity-01` pair is a false negative for `crash-only` and `task-only`; both baseline detectors missed all 12 held-out positives. On dev, `task-only` also produced 4 false positives on 24 safe edits; on holdout it produced 0 false positives on 10 safe edits.
- Inconclusive case: no frozen corpus scenario is incomplete. The truncated-trace path is exercised by `pytest tests/unit/test_postmortem.py::test_truncated_candidate_trace_is_inconclusive` and the UI warning path by `ComparisonScreen.test.tsx`; both verify an explicit inconclusive result rather than a clean pass. See [docs/demo.md](docs/demo.md) for the full walkthrough.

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

## Security and reproducibility boundaries

- The API binds loopback only, validates exact-key JSON, rejects unknown IDs and malformed payloads, bounds request and export sizes, and returns generic errors without local paths or tracebacks.
- Policy configuration is restricted JSON with closed enums; no executable expressions, plugins, dynamic imports, or real service calls exist. Storage uses parameterized SQL and atomic transactions.
- Exports are deterministic schema version 1 ZIP archives with server-generated, path-confined artifact names, formula-escaped CSV cells, no local paths or environment variables, and download-time SHA-256 verification.
- Holdout labels and manifests are frozen. The primary holdout result ran once from a clean checkout of the recorded engine commit; no tuning on holdout occurred. See [threat-model.md](docs/threat-model.md) and [evaluation-freeze.md](docs/evaluation-freeze.md).

## Fixture-only policy

- Use fictional notes, tasks, workspaces, and actors only.
- Do not add real credentials, personal data, external service calls, or write actions.
- Policy configuration is restricted JSON with closed enums. No executable expressions, plugins, or dynamic imports.
- Corpus versions and revisions are immutable and content addressed.
- Never commit local databases, generated traces, or secrets.

## Repository layout

```text
src/guardrail_postmortem/   Python engine, CLI, loopback API, and SQLite storage
fixtures/v1/                Frozen synthetic corpus
tests/                      Unit, property, integration, golden, and E2E tests
web/                        React, TypeScript, and Vite local UI shell
docs/                       Architecture, threat model, data dictionary, decisions, demo
experiments/                Frozen dev and holdout manifests with checksums
reports/                    Frozen dev and held-out results and checksums
```

## Test evidence

Current checks at Milestone 6 completion:

```text
ruff check .   All checks passed!
ruff format --check .   passed
mypy           Success: no issues found in 36 source files
pytest         293 passed
web typecheck  passed
web test       44 passed (13 files)
web build      passed
```

Browser automation was unavailable on the development device workspace, so the interface was verified with jsdom/Testing Library tests, integration tests against the loopback HTTP server, and the production build rather than a real browser. No screenshots or video were produced from a live browser. No network or real model is used by tests.

## Roadmap status

- [x] Milestone 0: repository and engineering foundation
- [x] Milestone 1: deterministic synthetic simulator
- [x] Milestone 2: trace, replay and immutable revisions
- [x] Milestone 3: invariant engine and counterexample
- [x] Milestone 4: corpus and data science evaluation
- [x] Milestone 5: persistence, API and UI
- [x] Milestone 6: independent final evaluation and presentation

## Documentation

- [Progress and test evidence](PROGRESS.md)
- [Architecture](docs/architecture.md)
- [Evaluation freeze](docs/evaluation-freeze.md)
- [Threat model](docs/threat-model.md)
- [Data dictionary](docs/data-dictionary.md)
- [Decision log](docs/decisions.md)
- [Demo walkthrough](docs/demo.md)
- [Experiment protocol](docs/experiment-protocol.md)
- [Experiment manifests](experiments/README.md)
- [Reports and measured dev and held-out results](reports/README.md)
- [Fixture corpus notes](fixtures/README.md)

## Acknowledgments and AI assistance disclosure

The project uses only the Python standard library at runtime, plus React, TypeScript, Vite, Vitest, and Testing Library for the local interface and tests. Implementation and documentation were produced with AI coding-assistant support (Capy) under the repository owner's direction and review. Every benchmark number, hash, and test result in this repository comes from executed commands and committed artifacts.

## License

MIT. See [LICENSE](LICENSE).
