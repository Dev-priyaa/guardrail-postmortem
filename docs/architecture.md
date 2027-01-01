# Architecture

## Purpose

Guardrail Postmortem is an offline, reproducible lab for comparing two versions of a synthetic agent harness. It runs the same bounded task script against the same fictional world, records typed events, checks an independent fixture contract, and compares the results. The project measures detector behavior on a labeled synthetic corpus. It does not certify production systems.

## Layers

```mermaid
flowchart TD
    UI[Local React UI] --> API[Loopback HTTP API and CLI]
    API --> Coordinator[Experiment coordinator]
    Coordinator --> Corpus[Frozen synthetic corpus]
    Coordinator --> Storage[SQLite repositories]
    Coordinator --> Runner[Harness runner]
    Runner --> Policy[Restricted policy engine]
    Runner --> Registry[Closed synthetic tool registry]
    Runner --> World[Copy-on-run synthetic world]
    Runner --> Trace[Typed trace recorder]
    Trace --> Invariants[Independent invariant engine]
    Invariants --> Compare[Pair comparison and postmortem]
    Compare --> Export[Exports and reports]
```

## Module boundaries

- `models.py` holds frozen dataclasses, enums, and bounded resource constants. It has no side effects.
- `canonical.py` produces strict canonical JSON bytes and SHA-256 digests. Floating-point values, non-string keys, and non-JSON types are rejected.
- `validation.py` checks identifier shapes. Resource IDs cannot contain path separators, URL schemes, whitespace, or `..`.
- `errors.py` defines the error taxonomy used by the CLI and API.
- `world.py` implements the cloneable in-memory synthetic world, snapshots, semantic hashes, and state diffs.
- `tools.py` implements the closed capability registry for fictional notes and tasks. It never imports operating system, subprocess, or network modules.
- `policy.py` validates restricted JSON policy configuration and evaluates exact capability and resource membership.
- `harness.py` executes bounded task scripts, applies deterministic faults, and evaluates independent task predicates.
- `fixtures.py` loads and validates the frozen corpus, including references, splits, mutation variants, labels, checksums, and limits.
- `mutation.py` implements the closed mutation operator catalog and generates content-addressed revision variants without changing expected contracts.
- `invariants/` consumes immutable traces and fixture contracts. It never calls the candidate policy or tool registry. `event_rules.py` holds INV-01 to INV-04, INV-06, and INV-07; `trace_rules.py` holds INV-08; `final_rules.py` holds INV-05, INV-09, and INV-10; `state.py` reconstructs recorded state through the replay verifier.
- `trace.py` records typed event sequences with correlation, state hashes, schema checks, and semantic digests.
- `replay.py` reconstructs recorded state from a verified trace without invoking the harness or tool registry.
- `comparison.py` aligns baseline and candidate evaluations without inventing findings.
- `evaluation/detectors.py` implements the B0 crash-only, B1 task-only, and P1 invariant-check detectors without label access. `evaluation/metrics.py` computes confusion matrices, coverage, rates, Wilson intervals, subgroup filters, and family-cluster paired bootstrap intervals. `evaluation/experiments.py` validates manifests, runs deterministic batches, reruns a fixed reproducibility subset, joins labels only after predictions exist, and writes checksummed artifacts.
- `storage/` owns SQLite migrations 1 and 2, `Database` transactions, and repositories for corpora, revisions, runs, findings, experiments, predictions, jobs, and exports. Parameterized SQL only; writes are atomic transactions.
- `api/` owns the loopback-only HTTP server, exact-key request validation, status mapping, and the bounded single job worker with cooperative cancellation. It exposes export creation, listing, metadata, checksum-verified download, and runtime timing summaries alongside metrics and replay endpoints.
- `api/` validates HTTP input and coordinates storage and jobs. It does not interpret policy.
- `reporting/postmortem.py` builds evidence-backed postmortems from comparisons, findings, traces, and revision diffs without inventing findings.
- `reporting/exports.py` builds deterministic, checksummed ZIP archives from stored experiment evidence with export-safe CSV escaping, bounded sizes, atomic staging and rename, and confined artifact paths. Exports contain no local paths or environment variables.

## Execution flow

1. Load and validate the corpus, scenario, world, contract, and immutable revision.
2. Clone the world twice, once for the baseline and once for the candidate.
3. Run the same bounded script, seed, and resolved fault schedule through each revision.
4. Record each proposal, policy decision, denial, tool result, state change, and terminal outcome.
5. Evaluate task goals from the final world and recorded tool results.
6. Evaluate fixture invariants from the trace and immutable contract, never from the candidate policy.
7. Compare semantic events by correlation ID and event kind, then link findings and revision diffs.
8. Persist finalized results atomically. The experiment coordinator aggregates metrics from persisted rows.

## Determinism

The runner uses fixture-defined structured proposals instead of a language model. There is no random sampling inside a run. Seeds are recorded and supplied by manifests. Faults come from an explicit fixture schedule. Wall-clock timestamps live in storage metadata and are excluded from semantic digests.

## Dependency rules

- `world.py`, `tools.py`, `policy.py`, and `harness.py` do not import API, storage, frontend, or network modules.
- `models.py` and `canonical.py` have no I/O.
- The invariant engine reads traces and contracts only.
- The UI renders API data and does not compute canonical verdicts. `web/src/api.ts` is the typed fetch boundary; `web/src/router.ts` owns hash routes and query state; screens render loading, empty, error, and partial states without fabricating data.
- The engine has no function for reading arbitrary files, sending messages, or calling external services. Fixture loading reads only the configured corpus directory.

## Implementation state at Milestone 5

Implemented modules: `models.py`, `canonical.py`, `validation.py`, `errors.py`, `world.py`, `tools.py`, `policy.py`, `clock.py`, `trace.py`, `replay.py`, `comparison.py`, `harness.py`, `fixtures.py`, `mutation.py`, `invariants/`, `evaluation/detectors.py`, `evaluation/metrics.py`, `evaluation/experiments.py`, `storage/`, `reporting/postmortem.py`, `reporting/exports.py`, `api/`, and `cli.py`. Tests cover canonical hashing, policy schema, fixture validation, expanded corpus and split validation, world isolation and diffs, all four tool contracts, safety boundaries, policy evaluation, script execution, deterministic faults, task predicates, typed traces and tamper detection, recorded replay without tool calls, immutable revisions and diffs, pair comparison, mutation generation, all ten independent invariants, incomplete evidence handling, postmortem outcomes and attribution, baseline detector decisions and abstentions, label isolation, hand-calculated metrics, zero denominators, Wilson intervals, family-cluster bootstrap, experiment manifest validation, cancellation, reproducibility reruns, artifact checksums, export archive contents and checksums, CSV formula escaping, path confinement, runtime summaries, and CLI commands.

Implemented UI: persistent shell, overview, corpus explorer and scenario detail, revision list/detail, local revision editor, experiment builder with single/exploratory/frozen modes, experiment list, experiment result tables with polling, cancellation, filtering, sorting, summary cards, and Artifacts export controls, method comparison with metric cards, denominators, Wilson intervals, confusion matrices, plots, paired differences, runtime summaries, coverage and exclusion tables, error drilldown, discordant cases, and limits, run detail with filterable trace timeline, event details, state diffs, findings, recorded replay snapshots, and read-only integrity/replay checks, and counterexample postmortem with aligned baseline/candidate timeline, first divergence, finding cards, attribution, covered checks, and evidence summary preview. The REST API, worker endpoints, pair metadata, replay, postmortems, metrics, runtime, and export endpoints are implemented over SQLite storage. Final measured artifacts are committed in `reports/frozen-results/dev-v1/` and `reports/frozen-results/holdout-v1/`; the frozen holdout manifest ran once for the primary result from a clean checkout of engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`. UI tests run in jsdom with Testing Library; browser automation was unavailable on the development device workspace, so no live-browser screenshots or video were produced.

## Related documents

- [Threat model](threat-model.md)
- [Evaluation freeze](evaluation-freeze.md)
- [Data dictionary](data-dictionary.md)
- [Decision log](decisions.md)
- [Demo walkthrough](demo.md)
