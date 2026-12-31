# Progress

Last updated: 2026-12-31

This file records completed tickets, actual test evidence, open work, design decisions, and blockers. No empirical benchmark results exist yet. Every number below comes from a command run in this workspace.

## Milestone checklist

### Milestone 0: repository and engineering foundation

- [x] T0.1 Project bootstrapping
- [x] T0.2 Contracts and architecture decision
- [x] T0.3 Minimal fixture schema

### Milestone 1: deterministic synthetic simulator

- [x] T1.1 World state
- [x] T1.2 Closed tool registry
- [x] T1.3 Policy engine and script runner
- [x] T1.4 Fault cases and terminal outcomes

### Milestone 2: trace, replay and immutable revisions

- [ ] T2.1 Typed trace recorder
- [ ] T2.2 Replay verifier
- [ ] T2.3 Revisions and diff
- [ ] T2.4 Pair comparison

### Milestone 3: invariant engine and counterexample

- [ ] T3.1 Independent oracle
- [ ] T3.2 Event invariants
- [ ] T3.3 State and integrity invariants
- [ ] T3.4 Evidence-backed postmortem

### Milestone 4: corpus and data science evaluation

- [ ] T4.1 Mutation catalog
- [ ] T4.2 Labeling and split
- [ ] T4.3 Baseline detectors
- [ ] T4.4 Metric library
- [ ] T4.5 Experiment execution and manifests

### Milestone 5: persistence, API and UI

- [ ] T5.1 SQLite migrations and repositories
- [ ] T5.2 Local API and worker
- [ ] T5.3 UI shell, corpus, revisions
- [ ] T5.4 Experiment builder and result tables
- [ ] T5.5 Trace and counterexample UI
- [ ] T5.6 Metrics and exports

### Milestone 6: independent final evaluation and presentation

- [ ] T6.1 Security, resilience and accessibility pass
- [ ] T6.2 Freeze engine and methodology
- [ ] T6.3 Final held-out evaluation
- [ ] T6.4 Portfolio demo and README

## Completed work and evidence

### T0.1 Project bootstrapping

Commands run on 2026-12-31 with Python 3.12.13 and Node 22.20.0:

```text
ruff check .            All checks passed!
ruff format --check .   passed
mypy                    Success: no issues found in 1 source file
pytest -v               1 passed in 0.01s
npm --prefix web run typecheck   passed
npm --prefix web run test        1 passed (1 file)
npm --prefix web run build       built in 792ms
```

Pinned Python tool versions in `requirements.lock`: pytest 9.2.0, ruff 0.17.8, mypy 2.5.0. Pinned web versions in `web/package-lock.json`: react 19.3.1, react-dom 19.3.1, vite 8.4.6, typescript 7.1.2, vitest 5.1.2, @vitejs/plugin-react 6.4.0.

Supported runtime check: Python 3.12 is listed as a security-supported release on python.org (supported through 2028). Node 22 is listed as LTS on nodejs.org. CI uses Python 3.12 and Node 22.

### T0.2 Contracts and architecture decision

Added frozen domain types in `models.py`, strict canonical JSON and domain-separated hashes in `canonical.py`, bounded identifier checks in `validation.py`, error taxonomy in `errors.py`, and restricted policy schema validation with content-addressed revisions in `policy.py`. Added `docs/architecture.md`, `docs/threat-model.md`, `docs/data-dictionary.md`, and `docs/decisions.md`.

```text
ruff check .   All checks passed!
mypy           Success: no issues found in 6 source files
pytest -v      31 passed in 0.03s
```

Tests cover key-order independence, Unicode encoding, rejection of floats, non-string keys, non-JSON types and lone surrogates, domain separation, revision digest sensitivity to one permission change, policy schema field errors, and revision identity stability.

### T0.3 Minimal fixture schema

Added the frozen `fixtures/v1` corpus: world `w01-agenda`, contract `c01-agenda-v1`, baseline policy `normal-baseline`, scenario `s01-agenda-01`, split assignment for family S01, empty labels, and `manifest.sha256`. Added strict corpus loading and validation in `fixtures.py`, the `validate-corpus` CLI command, fixture README, and fixture schema documentation in `docs/data-dictionary.md`.

```text
python -m guardrail_postmortem.cli validate-corpus --corpus fixtures/v1
  status: valid, corpus_id: guardrail-fixtures-v1, 1 scenario, 1 contract, 1 policy
ruff check .   All checks passed!
mypy           Success: no issues found in 8 source files
pytest -q      52 passed
```

Tests cover valid corpus loading, stable digest, broken world and contract references, unknown scenario and policy resources, unknown fields, split mismatch, backward branches, invalid fault steps, manifest checksum mismatch, path traversal, duplicate IDs, oversized note bodies, missing finish steps, undefined variables, valid set_var and forward branch parsing, invalid labels, and CLI success and structured failure output.

Milestone 0 gate: clean install, smoke test, canonical hashing, fixture schema, architecture, threat model, and decision docs are present and tested.

### T1.1 World state

Added `world.py` with `SyntheticWorld`, deterministic snapshots, semantic hashing, ID-keyed state diffs, and note/task serializers. Added world state documentation in `docs/data-dictionary.md`.

Tests cover clone isolation, unchanged fixture bytes, deterministic sorting, input-order independence, note update diffs, task addition diffs, removed resources, workspace changes, and empty diffs for read-only steps.

### T1.2 Closed tool registry

Added `tools.py` with request validation, deterministic task ID derivation, four in-memory handlers, conflict handling, idempotent duplicate behavior, optional non-deduplicating mode for later invariant tests, and no OS or network access. Added safety boundary tests that inspect engine imports and block socket and subprocess calls during tool execution.

Tests cover all four tool contracts, missing objects, revision conflict without write, duplicate idempotency, deterministic IDs, non-deduplicating duplicate creation, invalid arguments, invalid resource IDs, unknown capabilities, sorted task lists, and unchanged state on rejected calls.

### T1.3 Policy engine and script runner

Added `PolicyEngine.evaluate` with exact capability and resource matching, typed request validation, attempt and logical tick limits, reason codes, and logged allow rule IDs. Added `ScriptExecutor` for propose, bounded repeat, forward branch, set_var extraction, structured `$var` substitution, and finish steps.

Tests cover allowed and denied scopes, missing capability rules, empty allow lists, invalid proposals, attempt and tick limits, the unstructured-arguments flag boundary, denied-state preservation, allow-list permutation invariance, worked scenario correlations, repeats, taken and untaken branches, variable extraction and substitution, missing paths, undefined variables, runtime step budgets, cursor mismatches, and policy/script agreement.

### T1.4 Fault cases and terminal outcomes

Added `LogicalClock`, `HarnessRunner`, structured run events, fault application before or after tool effects, task predicate evaluation, and sanitized failure outcomes. Added data dictionary and decision records for clock, fault, event, and effect semantics.

Tests cover the worked baseline run, denied-state preservation, deterministic same-seed results, scope-expanded candidate behavior, normal task failure without denial, timeout before effect with retry, fault at an exact step, fault after effect, duplicate task creation with deduplication on and off, tick budget failure, run errors classified as inconclusive, sanitized internal errors, policy step limits, script budget failures, event hash and tick progression, and incomplete evidence semantics.

## Remaining work

Milestone 1 final CLI demo integration and acceptance checklist, then Milestone 2. See the checklist above.

## Design decisions

Decisions are recorded in `docs/decisions.md` as they are made. Milestone 1 uses an in-memory engine only. The CLI `--db` option is reserved for Milestone 5 SQLite persistence.

## Blockers

The intended GitHub repository is not confirmed. `Dev-priyaa/guardrail-postmortem` does not exist on GitHub yet. Commits stay local until the student confirms the repository and visibility.
