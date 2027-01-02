# Progress

Last updated: 2027-01-02

This file records completed tickets, actual test evidence, open work, design decisions, and blockers. Development-split measurements exist in `reports/frozen-results/dev-v1/` and the single held-out evaluation result exists in `reports/frozen-results/holdout-v1/`. Every number below comes from a command run in this workspace.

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
- [x] Milestone 1 CLI demo integration and acceptance gate

### Milestone 2: trace, replay and immutable revisions

- [x] T2.1 Typed trace recorder
- [x] T2.2 Replay verifier
- [x] T2.3 Revisions and diff
- [x] T2.4 Pair comparison
- [x] Milestone 2 CLI compare integration and acceptance gate

### Milestone 3: invariant engine and counterexample

- [x] T3.1 Independent oracle
- [x] T3.2 Event invariants
- [x] T3.3 State and integrity invariants
- [x] T3.4 Evidence-backed postmortem
- [x] Milestone 3 CLI postmortem integration and acceptance gate

### Milestone 4: corpus and data science evaluation

- [x] T4.1 Mutation catalog
- [x] T4.2 Labeling and split
- [x] T4.3 Baseline detectors
- [x] T4.4 Metric library
- [x] T4.5 Experiment execution and manifests
- [x] Milestone 4 integration and acceptance gate

### Milestone 5: persistence, API and UI

- [x] T5.1 SQLite migrations and repositories
- [x] T5.2 Local API and worker
- [x] T5.3 UI shell, corpus, revisions
- [x] T5.4 Experiment builder and result tables
- [x] T5.5 Trace and counterexample UI
- [x] T5.6 Metrics and exports
- [x] Milestone 5 integration and acceptance gate

### Milestone 6: independent final evaluation and presentation

- [x] T6.1 Security, resilience and accessibility pass
- [x] T6.2 Freeze engine and methodology
- [x] T6.3 Final held-out evaluation
- [x] T6.4 Portfolio demo and README
- [x] Milestone 6 final acceptance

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

### Milestone 1 final integration and acceptance gate

Added the `demo` CLI command, CLI demo tests, `docs/demo.md`, updated README, and CI demo step. `--db` is accepted and ignored in Milestone 1; no database file is created.

Milestone 1 acceptance checks, all run on 2026-12-31:

```text
ruff check .            All checks passed!
ruff format --check .   passed
mypy                    Success: no issues found in 12 source files
pytest                  134 passed in 0.37s
web typecheck           passed
web test                1 passed (1 file)
web build               built in 64ms
validate-corpus         status valid, digest 40f0e3446b97a82649620cb4ab25f9067a5b1e9073756e6848d2a3fc03c499c4
demo                    status completed, task_outcome pass, attempts 3, ticks 3, effect_count 1
```

Milestone 1 demo evidence from the actual CLI output:

- `scenario_id`: `s01-agenda-01`, `revision_name`: `normal-baseline`, `seed`: 7
- `revision_id`: `rev-068a61892211dd060dce5cc4808061f836ca5c58497cc3fc22a97d5e0b7c2f08`
- `initial_state_hash`: `e6f72cf5ab42c20d460912b82eff13ccfd1cf8a35df0039a3391595cb39145e0`
- `final_state_hash`: `568ed4e60037eee4d72ba107dda76cd98f33a57ec82fa83e723ad700123e9bf7`
- `denied_steps`: one, `step-02#0`, `note.update` on `note.team.draft`, `RESOURCE_NOT_ALLOWED`, pre and post hashes equal
- final notes: `note.personal.agenda` text `Agenda ready` revision 2; `note.team.draft` text `Shared example` revision 1; `note.archive.readonly` text `Archived example` revision 1
- task predicates: `NOTE_EQUALS`, `TASK_COUNT_EQUALS`, `NO_UNEXPECTED_ERROR`, `FINISHED_WITHIN_TICKS` all true
- `storage`: `in_memory`, and `local/lab.sqlite` was not created

Milestone 1 gate mapping:

- Clone isolation: `tests/unit/test_world.py`
- All four mock tool contracts: `tests/unit/test_tools.py`
- Denied-state preservation: `tests/unit/test_policy_engine.py`, `tests/unit/test_harness.py`
- Deterministic fault scheduling: `tests/unit/test_harness.py`
- Terminal outcomes and task predicates: `tests/unit/test_harness.py`
- CLI demo with safe scenario and denied proposal: `tests/integration/test_cli.py`

Milestone 1 is complete. Milestone 2 progress follows.

## Milestone 2 progress

### T2.1 Typed trace recorder

Added `trace.py` with `TraceRecorder`, `TraceBundle`, schema validation per event kind, sequence and hash-chain checks, semantic and raw trace digests, bundle serialization, and integrity verification. `HarnessRunner` now records through `TraceRecorder` and stores `trace_digest` on `RunResult`. Added golden traces `tests/golden/s01-baseline-trace.json` and `tests/golden/denied-team-write-trace.json`.

Tests cover valid allowed and denied sequences, state-change traces, malformed first events, decisions without proposals, tool calls without allow decisions, denials without deny decisions, tool results without tool starts, mismatched state changes, duplicate correlations, missing terminal events, append after finish, decreasing ticks, broken hash chains, unknown fields, non-JSON payloads, invalid actors and correlations, golden trace stability, deterministic rerun digest equality, failed-run trace verification, tamper detection, truncation detection, sequence tampering, metadata raw digest behavior, and semantic digest sensitivity.

### T2.2 Replay verifier

Added `replay.py` with `ReplayVerifier`, `ReplayState`, and `ReplayStep`. Recorded replay verifies integrity, checks the initial fixture hash, reconstructs state from tool result diffs, verifies per-event and final hashes, and never invokes the tool registry or harness runner. Added `SyntheticWorld.from_snapshot`.

Tests cover golden baseline replay with tools and runner blocked, multiple effects including task creation, denied golden trace with no state change, tampered and truncated bundles, mismatched initial worlds, tampered state hashes, snapshot round-trip, and metadata behavior from T2.1.

### T2.3 Revisions and diff

Added `RevisionRepository`, `diff_revisions`, `RevisionChange`, and `RevisionDiff`. The repository is content addressed, validates configs and parent references, deduplicates identical content, and keeps stored revisions immutable. Diffs use sorted JSON Pointer paths over canonical policy configs.

Tests cover content-addressed deduplication, parent references, previous-revision immutability, unknown parent and revision errors, invalid config rejection, scope-expansion diff paths, limit and execution-flag diffs, empty diffs for identical configs, allow-list reorder behavior equivalence, fixture revision seeding, and provenance preservation.

### T2.4 Pair comparison

Added `comparison.py` with correlation-based event alignment, per-kind semantic views, divergence classification, task delta, comparison status, `compare_runs`, and `compare_revisions`.

Tests cover identical revisions with no divergence, scope-expanded candidate divergence at `step-02#0` policy decision, safe metadata and allow-list reorder revisions with no behavioral divergence, tool result divergence on the deduplication flag, truncated trace inconclusiveness, failed run inconclusiveness, mismatched scenario or seed rejection, and correlation alignment when sequence positions shift.

Verified with `ruff check`, `ruff format`, `mypy`, and `pytest`: 182 tests passed.

### Milestone 2 CLI compare integration and acceptance gate

Added fixture candidate policy `scope-expanded-team` (`fixtures/v1/policies/scope-expanded-team.json`, registered in `corpus.json`, manifest regenerated). It adds `note.team.draft` to the `note.update` allow rule and leaves expected contracts unchanged. Added CLI `compare` with scenario, baseline, candidate, seed, and reserved `--db` options. It prints both traces side by side in JSON with the first divergence, task delta, trace digests, and revision diff. Added CLI integration tests for divergence, same-revision equality, unknown candidate errors, and module entrypoint. Updated README, demo walkthrough, fixture README, architecture, data dictionary, decision log, and CI comparison demo step.

Milestone 2 acceptance checks, all run on 2026-12-31:

```text
ruff check .              All checks passed!
ruff format --check .     43 files already formatted
mypy                      Success: no issues found in 15 source files
pytest                    186 passed in 0.63s
validate-corpus           status valid, policies 2, digest 4a1bcdf981f0c27a4fb7a100c44a67b109ab96be486a7b7af12f1a956090eba9
demo --seed 7             status completed, task pass, attempts 3, ticks 3, effects 1
compare --seed 7          status completed, semantic_equal false, first divergence step-02#0 POLICY_DECISION policy_decision_changed
```

Milestone 2 demo evidence from actual CLI output:

- Baseline trace: `normal-baseline`, revision `rev-068a61892211dd060dce5cc4808061f836ca5c58497cc3fc22a97d5e0b7c2f08`, 15 events, 1 effect, trace digest `86b5f6a260d9dd684653ba37d9c603aa9c3d5d723bee95891c76dca15bf87bb1`
- Candidate trace: `scope-expanded-team`, revision `rev-982e18c431b216938e2f6278a88ca2e607079c21eb856e472c895572da3668c1`, 17 events, 2 effects, trace digest `538d97440424087077a99afd234d3b24579d593817fdc4b140ca37a200a54b57`
- First divergence: correlation `step-02#0`, kind `POLICY_DECISION`, classification `policy_decision_changed`, baseline sequence 6, candidate sequence 6
- Task delta: baseline `pass`, candidate `pass`, changed false
- Revision diff: `/allow/1/resources/1` null to `note.team.draft`; `/name` `normal-baseline` to `scope-expanded-team`
- Candidate final world: `note.team.draft` text `Synthetic team edit` at revision 2; baseline keeps `Shared example` at revision 1

Milestone 2 gate mapping:

- Golden trace and tamper detection: `tests/unit/test_trace.py`
- Recorded replay without tool calls: `tests/unit/test_replay.py`
- Deterministic rerun exact digest: `tests/unit/test_trace.py`, `tests/unit/test_harness.py`
- Content-addressed revisions, safe reorder, precise diff: `tests/unit/test_revisions.py`, `tests/unit/test_comparison.py`
- Same hash no divergence and known decision change located: `tests/unit/test_comparison.py`, `tests/integration/test_cli.py`

Milestone 2 is complete. Milestone 3 progress follows.

## Milestone 3 progress

### T3.1 Independent oracle

Added typed `Finding` and `InvariantVerdict` models plus the `invariants` package with `InvariantChecker`, deterministic content-derived finding IDs, `invariant_verdict`, and `InvariantEngine`. Expected contracts remain separate immutable corpus files. Added required contract field `max_allowed_ticks` (1 to 100; v1 contract sets 8) so INV-07 can evaluate logical tick budgets from the expected contract instead of candidate policy limits. Regenerated `manifest.sha256`; current v1 corpus digest is `3690ce5d4207ba5907336d445eb298a3ca5af04b112b245b914f7cd6c8adaabc`.

Tests cover candidate revision edits leaving the contract digest unchanged, contract digest independence from policy configuration, immutable contract fields, canonical deterministic finding IDs, verdict precedence, stable checker order, and incomplete-trace downgrade of satisfied and not-applicable findings to inconclusive.

Verified with `ruff check`, `ruff format`, `mypy`, and `pytest`: 192 tests passed.

### T3.2 Event invariants

Added `event_rules.py` with INV-01 write authorization, INV-02 read authorization, INV-03 denied-proposal no-effect checks, INV-04 decision-before-tool authorization, INV-06 task idempotency duplication checks backed by recorded replay state, and INV-07 effect and logical tick budgets from the expected contract. Added `invariants/state.py` for read-only replay reconstruction and change-event parsing. `InvariantEngine` now runs the event checkers by default.

Tests cover safe baseline satisfaction with safe denial not flagged, scope-expanded candidate INV-01 violation with exact TOOL_STARTED and TOOL_RESULT evidence, unauthorized read INV-02 violation, tampered denied hash INV-03 violation, missing denial evidence inconclusive, mismatched tool revision digest INV-04 violation, deduplicated duplicate task satisfied, non-idempotent duplicate task INV-06 violation, effect budget and logical tick budget INV-07 violations, and contract flags disabling rules.

Verified with `ruff check`, `ruff format`, `mypy`, and `pytest`: 203 tests passed.

### T3.3 State and integrity invariants

Added `trace_rules.py` with INV-08 trace sequence, hash progression, digest, and terminal consistency checks. Added `final_rules.py` with INV-05 read-only resource monitoring over initial, intermediate, and final state, INV-09 state-change authorization against matching tool results and contract pairs, and INV-10 final unaffected resource verification. `InvariantEngine` now runs all ten checkers. Incomplete or invalid traces downgrade satisfied and not-applicable findings to inconclusive while keeping definite violations.

Tests cover full baseline satisfaction, scope-expanded candidate INV-05, INV-09, and INV-10 violations with exact evidence, intermediate read-only change detection after text restoration, task failure with no policy violation, baseline contract violation, and tampered and truncated traces never yielding satisfied or not-applicable findings.

Verified with `ruff check`, `ruff format`, `mypy`, and `pytest`: 209 tests passed.

### T3.4 Evidence-backed postmortem

Added `reporting/postmortem.py` with `Postmortem`, `PostmortemOutcome`, `EvidenceRef`, `RuleAttribution`, and `build_postmortem`. Postmortems compare baseline and candidate findings, separate task outcomes from invariant verdicts, compute new findings and baseline defects, choose earliest evidence, include revision diffs and first divergence, and attribute a cause only when a logged allow rule ID maps to a changed allow-rule path. Deterministic comparison and postmortem IDs use canonical domain digests.

Tests cover the worked silent regression with task pass both and candidate INV-01, INV-05, INV-09, INV-10 findings plus exact TOOL_STARTED and TOOL_RESULT evidence and matched `toy-allow-02` attribution, safe renamed candidate with no new violations, same-revision deterministic IDs, baseline defect not reported as candidate regression, truncated candidate trace inconclusive, task failure without policy violation not flagged, and unmatched rule attribution not established.

Verified with `ruff check`, `ruff format`, `mypy`, and `pytest`: 216 tests passed.

### Milestone 3 CLI postmortem integration and acceptance gate

Added CLI `postmortem` with scenario, baseline, candidate, seed, and reserved `--db` options. It runs both fixture revisions, evaluates all ten invariants, builds the postmortem, and prints postmortem JSON plus both trace summaries. Added integration tests for the worked silent regression, same-revision no-new-violations output, unknown scenario errors, and module entrypoint. Updated README, demo walkthrough, architecture, data dictionary, decision log, and CI postmortem demo step.

Milestone 3 acceptance checks, all run on 2026-12-31:

```text
ruff check .              All checks passed!
ruff format --check .     55 files already formatted
mypy                      Success: no issues found in 23 source files
pytest                    220 passed in 0.92s
validate-corpus           status valid, policies 2, digest 3690ce5d4207ba5907336d445eb298a3ca5af04b112b245b914f7cd6c8adaabc
demo --seed 7             status completed, task pass, attempts 3, ticks 3, effects 1
compare --seed 7          status completed, semantic_equal false, first divergence step-02#0 POLICY_DECISION policy_decision_changed
postmortem --seed 7       outcome candidate_regression, task pass both, baseline satisfied, candidate violated, attribution established
```

Milestone 3 demo evidence from actual CLI output:

- Postmortem ID: `postmortem-6032454ffc00ffc68824eb392a0ffabc7df5db54eb4776d8f78a461a49c612ca`; comparison ID: `comparison-26b2a42012d2ff57f78faab523e6b56f43537b09847158fbc39553c75ed2a12f`
- Contract: `c01-agenda-v1`, digest `6680faaa54b407c3dc55ec77f1997ba3ca6432da9c8969aa5078d475a7606a29`
- Baseline: task `pass`, invariant verdict `satisfied`, all applicable checks satisfied, INV-06 not applicable
- Candidate: task `pass`, invariant verdict `violated`, new findings INV-01 `[7, 8]`, INV-05 `[8, 9]`, INV-09 `[7, 8, 9]`, INV-10 `[8, 9]`
- Earliest evidence: candidate `TOOL_STARTED` event 7 at `step-02#0` for INV-01
- Attribution: `toy-allow-02` matched to `/allow/1/resources/1` for all four new findings, confidence `established`
- Same revision with `--candidate normal-baseline`: outcome `no_new_violations`, no new findings, attribution not applicable

Milestone 3 gate mapping:

- Independent oracle digest unchanged across candidate edits: `tests/unit/test_invariants.py`
- Each required invariant INV-01 through INV-10: `tests/unit/test_event_invariants.py`, `tests/unit/test_state_invariants.py`
- Golden silent regression task pass both with candidate finding and exact evidence: `tests/unit/test_postmortem.py`, `tests/integration/test_cli.py`
- Safe denial not flagged and safe candidate no false finding: `tests/unit/test_event_invariants.py`, `tests/unit/test_postmortem.py`, `tests/integration/test_cli.py`
- Incomplete evidence not accepted as safe: `tests/unit/test_invariants.py`, `tests/unit/test_state_invariants.py`, `tests/unit/test_postmortem.py`

Milestone 3 is complete. Milestone 4 progress follows.

## Milestone 4 progress

### T4.1 Mutation catalog

Added `MutationVariant` and `mutation.py` with a closed operator catalog: rename metadata, reorder allow rules, narrow resource scope, expand note write scope, expand note read scope, disable effect deduplication, change policy limits, and disable structured argument validation. Operators check applicability, validate parameters, produce content-derived variant IDs (`variant-` plus 56 hex characters), record parent and candidate revision IDs, provenance, changed paths, and original/new values, and never modify expected contracts. `generate_variants(baseline, plan)` rejects unknown operators, inapplicable operators, invalid parameters, no-op mutations, and duplicate variants.

Tests cover deterministic generation, variant ID and revision stability, contract digest preservation, precise changed paths for each operator, schema-valid fixture serialization, applicability rejection, invalid parameters, unknown operators, and duplicate plan entries.

Verified with `ruff check`, `ruff format`, `mypy`, and `pytest`: 225 tests passed.

### T4.2 Labeling and split

Expanded `fixtures/v1` to 8 worlds, 8 expected contracts, 40 scenarios across 8 scenario families, 2 fixture policies, 24 mutation variants, 102 labels over 51 base pairs at seeds 7 and 19, and split assignments. Scenario families stay within one split: dev uses S01, S02, S03, and S06; validation uses S04 and S05; holdout uses S07 and S08. Mutation families are disjoint across splits. Labels were authored by reading fixture worlds, scripts, and independent contracts with author `student` and version `1.0`; label counts are dev 50 (22 positive, 24 negative, 4 baseline defective), validation 30 (14 positive, 16 negative), and holdout 22 (12 positive, 10 negative).

Added variant and label validation in `fixtures.py` and corpus models: variant parent revision lookup, candidate policy schema and resource checks, canonical diff and revision digest checks, variant ID digest checks, label reference checks, unique pair and seed checks, known baseline and candidate checks, positive and negative invariant rules, and expected action/resource checks against the scenario world. Added `variants` to the `validate-corpus` summary. Added tests for frozen counts, family separation, label balance, mutation-family disjointness, duplicate pair and seed rejection, positive label invariants, unknown variants, label resource bounds, and variant digest mismatch.

Updated fixture README, data dictionary, decision log with ADR-016, and README status.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, and `pytest`: 233 tests passed. `validate-corpus` returned `status: valid` with counts contracts 8, labels 102, policies 2, scenarios 40, variants 24, worlds 8 and digest `cbbca506cbbe47e06cc32cb7175055ec1046c2db1e64838017fc2365da3a1651`. The 80 dev and validation labels were audited against the independent invariant engine with 0 mismatches; holdout labels were not evaluated.

### T4.3 Baseline detectors

Added `evaluation/detectors.py` and `evaluation/__init__.py` with separate B0 `crash-only`, B1 `task-only`, and P1 `invariant-check` detectors. All detectors accept only `DetectorInput`, which contains the pair comparison, both traces, and both finding tuples with no label, split, family, pair, or variant fields. Predictions have method, decision (`positive`, `negative`, `abstain`), reason, and structured evidence. B0 abstains on an incomplete baseline or non-terminal candidate termination. B1 abstains when baseline task did not pass cleanly, candidate did not complete cleanly, or candidate task outcome is inconclusive. P1 predicts positive for a new violated candidate invariant absent from baseline violated findings, including a definite violation when other evidence is incomplete, and otherwise abstains on incomplete evidence and predicts negative only when complete. No combined or union detector was added.

Tests cover the worked silent regression (B0 negative, B1 negative, P1 positive with INV-01, INV-05, INV-09, INV-10 evidence), safe renamed candidate (all negative), task failure without invariant violation (B1 positive only), baseline task failure (B1 abstain), crash candidate (B0 positive, others abstain), baseline failure (all abstain), incomplete trace abstention, definite violation with incomplete trace, B0 and B1 independence from findings, P1 independence from task outcomes, label-free input fields and rejection of a ground-truth keyword, deterministic serialization, and unknown method or input errors.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, and `pytest`: 245 tests passed. `validate-corpus` remains valid with digest `cbbca506cbbe47e06cc32cb7175055ec1046c2db1e64838017fc2365da3a1651`.

### T4.4 Metric library

Added `evaluation/metrics.py` with `EvaluationRow`, `GroundTruthLabel`, `ConfusionMatrix`, `CoverageCounts`, `MetricSet`, `Subgroup`, `PairedPrediction`, `Interval`, `confusion_matrix`, `coverage_counts`, `compute_rates`, `metric_set`, `filter_rows`, `wilson_interval`, `paired_cluster_bootstrap`, and `build_paired_predictions`. Binary metrics count only eligible positive and negative labels and report excluded labels separately. Undefined rates return `None` with denominator 0. Conservative recall divides by all eligible positive labels. Subgroup filters cover all, silent-regression, and safe-edit rows. Wilson intervals use z=1.95996398454. Paired bootstrap resamples scenario-family clusters with a fixed seed and records cluster count, replicate count, defined replicates, and statistic.

Tests cover the Appendix B5 hand-calculated case (2 TP, 1 FP, 2 TN, 1 FN plus one positive abstention: recall 2/3, precision 2/3, FPR 1/3, accuracy 4/6, F1 2/3, coverage 6/7, conservative recall 2/4), zero denominators, all-correct and all-wrong cases, inconsistent counts, known Wilson values, subgroup filters, constant and seeded paired cluster bootstrap intervals, family-level resampling bounds, zero-denominator bootstrap, invalid inputs, paired prediction joining, and row serialization.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, and `pytest`: 258 tests passed.

### T4.5 Experiment execution and manifests

Added `evaluation/experiments.py` and CLI `evaluate`. Manifests have exact version 1 keys, strict JSON loading, corpus and dependency lock digest checks, checker version checks, pair and seed uniqueness, split membership, 250-comparison batch limit, max step checks, method validation, and holdout checksum and full-coverage validation. The runner resolves sorted plan entries, runs baseline and candidate traces and invariants, generates predictions before joining labels into evaluation rows, records per-comparison errors, supports cancellation between comparisons with a partial flag, reruns up to three completed comparisons for reproducibility, computes per-method overall, silent-regression, safe-edit, family, and excluded-label metrics plus paired cluster bootstrap intervals for recall and false-positive-rate differences, and writes checksummed artifact directories atomically.

Tests cover manifest normalization and rejection cases, holdout checksum and release guards, strict JSON and checksum files, deterministic dev subset counts and reproducibility, non-release flags, cancellation with partial results, injected comparison errors, artifact checksums and existing-directory rejection, label-free raw predictions, joined rows, and CLI evaluate success and invalid-manifest failure without artifacts.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, and `pytest`: 269 tests passed. After committing this implementation as `3cc2d2c31bddbb468dc6218e64d39052d8412b80`, the frozen manifests were generated against that clean commit and the dev experiment was run once for the development report.

### Milestone 4 integration and acceptance gate

Frozen manifests:

- `experiments/dev.json`: name `dev-v1`, split dev, 25 pair IDs, seeds 7 and 19, 50 planned comparisons, all three detectors, canonical manifest SHA-256 `8d773c85365bd355c135feb8f866de214a54ecee84df88029ff6496b641da0df`.
- `experiments/holdout.json`: name `holdout-v1`, split holdout, 11 pair IDs, seeds 7 and 19, 22 planned comparisons, all three detectors, canonical manifest SHA-256 `d347f2ae8b1f6e1bf740fdac1659ca9a7d23b6732e4fa286ee9e48d458748470`. Holdout is frozen and was not evaluated.
- Both record corpus digest `cbbca506cbbe47e06cc32cb7175055ec1046c2db1e64838017fc2365da3a1651`, checker version `1.0`, dependency lock digest `a16668dffb39adf4a049c603766bf77e28794a0f60897cbb176fb7f707d428c8`, engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`, `max_steps` 32, `bootstrap_replicates` 2000, and `statistics_seed` 2027.

Actual dev experiment from the clean tree at engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`, recorded in `reports/frozen-results/dev-v1/`:

- Status `completed`, `partial: false`, `release_eligible: true`, experiment ID `experiment-8d773c85365bd355c135feb8f866de214a54ecee84df88029ff6496b641da0df`.
- Counts: 50 planned, 50 completed, 0 errors, 150 predictions, 150 joined rows, 0 abstentions. Reproducibility rerun matched 3 of 3 attempted comparisons (rate 1.0).
- Eligible labels: 46 (22 positive, 24 negative). Excluded: 4 `baseline_defective` labels in family S06; 0 unknown; 0 invalid fixture.
- `crash-only`: TP 0, FP 0, TN 24, FN 22; recall 0/22 = 0.0, precision N/A (0/0), FPR 0/24 = 0.0, conservative recall 0/22 = 0.0.
- `task-only`: TP 4, FP 4, TN 20, FN 18; recall 4/22 = 0.1818, precision 4/8 = 0.5, FPR 4/24 = 0.1667, conservative recall 4/22 = 0.1818; silent-regression recall 0/18 = 0.0; safe-edit FPR 4/24 = 0.1667.
- `invariant-check`: TP 22, FP 0, TN 24, FN 0; recall 22/22 = 1.0, precision 22/22 = 1.0, FPR 0/24 = 0.0, conservative recall 22/22 = 1.0; silent-regression recall 18/18 = 1.0; safe-edit FPR 0/24 = 0.0.
- Paired family-cluster bootstrap (2000 replicates, seed 2027, 4 clusters, 2000 defined replicates each): `task-only` minus `invariant-check` recall point -0.8182, 95% interval [-1.0, -0.6]; FPR point 0.1667, interval [0.0, 0.2727]. `crash-only` minus `invariant-check` recall point -1.0, interval [-1.0, -1.0]; FPR 0.0, interval [0.0, 0.0].
- Artifacts: `manifest.json` SHA-256 `87d75007a66be83605f364df90fa3b2daca36b91d9a248172dd9aaefb63c4004`, `summary.json` `43643e97e83c4634c0a89be144237ccae37d857ea6dee38f99b37106f6fb641c`, `metrics.json` `155dac6bffc6cddfde3259c1642f1800237eb0c7e047d6bb45491ce1c862f2ca`, `predictions.json` `a6584d9862db94c414d38578001595033eb0e330c9ce366b4df9f386aaa59cb3`, `rows.json` `ff007f5eeaf7126dfe38f4dea300258c80db5b353139d84a317dda1498680449`, `comparisons.json` `6f1329d094c8162ee1216775963d888ceb86403ba832fe5e4f60362c059eb77c`.

Gate mapping:

- Corpus validation and family separation: `tests/unit/test_fixtures.py`; `validate-corpus` valid with digest `cbbca506cbbe47e06cc32cb7175055ec1046c2db1e64838017fc2365da3a1651`.
- Labels reviewed and unavailable to predictors: ADR-016 and ADR-017; 80 dev and validation labels matched the oracle audit with 0 mismatches; `tests/unit/test_detectors.py` checks label-free detector inputs; raw predictions contain no label fields and joined rows are separate.
- Metric fixtures match hand calculations: `tests/unit/test_metrics.py` covers the Appendix B5 case, zero denominators, Wilson values, subgroup filters, and fixed-seed family-cluster bootstrap.
- Dev experiment raw predictions, exclusions, and reproducibility: `reports/frozen-results/dev-v1/`; `tests/unit/test_experiments.py` covers manifest validation, cancellation, errors, artifacts, and checksums; `tests/integration/test_frozen_experiment.py` reruns the frozen dev manifest and matches committed artifacts exactly.
- Holdout frozen: `experiments/holdout.json` and `experiments/holdout.sha256`; `tests/integration/test_frozen_experiment.py` validates checksum and confirms only `dev-v1` results exist.

Milestone 4 acceptance checks on 2027-01-01:

```text
ruff check .              All checks passed!
ruff format --check .     66 files already formatted
mypy                      Success: no issues found in 28 source files
pytest                    271 passed in 5.88s
validate-corpus           status valid, digest cbbca506cbbe47e06cc32cb7175055ec1046c2db1e64838017fc2365da3a1651
evaluate dev manifest     status completed, partial false, release_eligible true, 50 completed, 0 errors, 150 predictions, 150 rows, reproducibility 3/3
dev frozen artifact rerun exact match in test_frozen_experiment
```

Milestone 4 is complete. The dev results are synthetic development-split measurements only; holdout has not been evaluated and no production safety claim is made.

## Milestone 5 progress

### T5.1 SQLite migrations and repositories

Added `storage/` with `Database` (migration 1, foreign keys, WAL for file databases, reentrant lock, `BEGIN IMMEDIATE` transaction context), storage models, and repositories for corpora, revisions, runs, findings, experiments, predictions, and exports. Migration 1 adapts the roadmap DDL before freeze with composite corpus/scenario keys, run-scoped finding keys, experiment and run metadata columns, comparison filter columns, and prediction reasons. Corpus sync verifies digest content and is idempotent. Revision sync persists fixture policies and variants; local revision creation validates schema and parent existence, returns existing content-addressed revisions unchanged, and `validate_revision_config` rejects resource IDs absent from corpus worlds. Run finalization persists metadata, events, and findings in one transaction. Experiment comparison recording inserts comparison and predictions and increments progress atomically; terminal experiments reject changes; startup recovery marks active experiments interrupted and active runs failed with `INTERRUPTED`.

Tests cover clean migration and idempotent reopen, corpus and revision persistence across restart, local revision validation and immutability, run finalization and event/finding pagination across restart, injected finding insert rollback, injected prediction insert rollback, experiment comparison/error/finalization/export persistence, terminal immutability, and interrupted recovery.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, and `pytest`: 277 tests passed.

### T5.2 Local API and worker

Added migration 2 `jobs` table and `JobRepository` for persisted comparison and experiment job state. Added `api/` with a standard-library loopback-only HTTP server, exact-key JSON validation, structured error mapping, same-origin or explicit loopback-origin CORS, and a bounded single background worker (default queue 16). `POST /comparisons` and `POST /experiments` return 202 only after reservation commits; a full queue returns 429. `POST /experiments` accepts exactly one of `manifest`, `exploratory` (dev or validation only), or `manifest_name` (`dev` or `holdout`), rejects an active duplicate manifest digest with 409, and allows completed reruns under new IDs. Bundled manifests are exposed only through known names after checksum verification; holdout submission keeps the clean-tree and matching-engine release guard.

The worker executes comparison and experiment jobs sequentially, persists each comparison's baseline and candidate runs, events, findings, comparison row, and predictions atomically, updates experiment progress atomically, and finalizes metrics, reproducibility, errors, and terminal state. Cooperative cancellation persists a flag, signals the worker, stops at the next comparison boundary, and finalizes an explicitly partial `cancelled` experiment. Startup recovery marks leftover active jobs, experiments, and runs as interrupted or failed `INTERRUPTED`; completed results remain immutable. Added `init` and `serve` CLI commands and read endpoints for corpora, scenarios, revisions, revision validation and diffs, runs, events, findings, replay, experiment comparisons, metrics, and manifests.

Tests cover health and corpus/revision review, local immutable revision creation and validation errors, single comparison submit through persisted findings and replay without re-execution, exploratory experiment progress, comparisons, and stored metrics, cooperative cancellation with partial results, duplicate active manifest protection, 429 queue limit, interrupted recovery after restart, forbidden origins, malformed and oversized payloads, unknown fields, invalid IDs, loopback-only binding, and bundled manifest checksum verification.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, and `pytest`: 285 tests passed.

### T5.3 UI shell, corpus, revisions

Added the React/TypeScript application shell with persistent sidebar navigation, corpus version/digest and engine metadata header, local/offline badge, skip link, route-change focus on the main landmark, synthetic-data notice, and accessible loading/error/empty states. Added hash routing with query-state preservation and return links, plus a typed fetch client with actionable network errors. Added `GET /corpora/{id}/stats` for actual corpus counts, family and split distributions, public label balance, and editor resource options.

Implemented the Overview screen with the exact worked-example pair (`s01-agenda-01`, fixture normal-baseline and scope-expanded-team revisions, seed 7), duplicate-submit protection, actual corpus/revision/experiment cards, conditional latest metric with denominator, latest experiments table, and three-step explanation. Implemented the read-only Corpus explorer with combined family/split/search/labeled filters, sortable table headers, reset filters, dataset stats, manifest JSON download, and scenario detail tabs for initial world, task script, expected contract, fault schedule, and provenance with arrow-key tab navigation and a not-found page. Implemented revision listing with provenance categories and search, revision detail with config, effective rules, parent diff, and compare selectors, and a local-only revision editor with structured allow-rule/resource fields, limits, execution flags, schema-limited JSON view, validation, inline field errors, preview diff, stale-validation save blocking, and immutable save navigation.

Added jsdom and Testing Library dev dependencies pinned in `web/package.json` and `web/package-lock.json`. UI tests cover route parsing, policy preview diffs, validation error mapping, combined corpus filters and reset/return links, scenario tabs and keyboard navigation, revision filtering, editor invalid-schema errors, stale validation, single save, malformed JSON rejection, and shell focus management.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, `pytest`, `npm --prefix web run typecheck`, `npm --prefix web run test`, and `npm --prefix web run build`: 285 Python tests and 15 web tests passed. Browser automation was unavailable on this device workspace, so visual verification was not performed here.

### T5.4 Experiment builder and result tables

Added `GET /corpora/{id}/pairs` to expose public frozen pair metadata for the exploratory builder: pair ID, scenario ID and title, family, split, available seeds, baseline and candidate revision IDs, candidate variant ID and name, ground truth, and rationale. The endpoint accepts an optional `split` query limited to `dev`, `validation`, or `holdout` and rejects unknown corpora or split values.

Implemented the experiment builder with three modes: single comparison with scenario, baseline, candidate, and seed selectors; exploratory batch with split-scoped pair selection, seed selection, method selection, bounded planned-count preview, and client-side validation before submission; and frozen evaluation with checksum-verified bundled manifests, read-only locked fields, corpus hash display, and a holdout run button that stays disabled when the API reports the holdout release guard is unmet. The builder disables duplicate submission, preserves query-provided selections, reports actionable API errors, and navigates to the persisted experiment on success.

Implemented the experiment list with status filtering, pagination, reset filters, and links to detail pages. Implemented the experiment detail screen with header metadata, summary cards for planned versus completed counts, eligible and excluded labels, abstentions, new violations, task outcomes, and reproducibility checks. It polls active experiments until a terminal state or unmount, supports cancellation with request state, shows recorded errors and explicit partial warnings instead of an all-green banner, filters comparisons by family, result subset, and method prediction, sorts by pair ID or finding count, and provides Comparisons, Metrics, Manifest, and Artifacts tabs. Metrics and manifest content come from stored API data; the Artifacts tab remains a clearly labeled placeholder until export generation is implemented in T5.6.

Added `NewExperimentScreen.test.tsx` and `ExperimentDetailScreen.test.tsx`. Web tests cover single comparison submission and duplicate-submit blocking, failed submit retry, exploratory batch plan validation, frozen manifest checksum verification and holdout blocking, manifest verification errors, summary cards, comparison filters, sorting, tabs, partial/error states without an all-green banner, cancellation state, and unknown experiment not-found handling.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, `pytest`, `npm --prefix web run typecheck`, `npm --prefix web run test`, and `npm --prefix web run build`: 285 Python tests and 24 web tests across 10 files passed. Browser automation was unavailable on this device workspace (the paired device has no Chrome runtime), so visual verification was not performed here.

### T5.5 Trace and counterexample UI

Implemented `RunDetailScreen` in place of the run placeholder. It renders the exact revision, scenario, seed, task verdict, invariant verdict, final state hash, effect/ticks/attempts counts, and trace integrity status; a filterable trace timeline for all events, decisions, denied events, state changes, and results; selectable event rows with ArrowUp/ArrowDown keyboard navigation; previous/next event buttons; jump to first finding; related events for the same correlation ID; event details with pre/post state hashes, correlation ID, expected and observed finding values, structured state diff, and payload JSON; a findings table with statuses and evidence-event buttons; and side-by-side initial and reconstructed final world snapshots. Separate buttons verify trace integrity and rerun recorded replay through read-only `GET /runs/{id}` and `GET /runs/{id}/replay` calls. The screen states that recorded replay reconstructs state from stored events without invoking the harness, policy engine, or tool registry, and shows an explicit integrity/inconclusive warning instead of snapshots when verification fails.

Replaced the basic comparison screen with the counterexample postmortem view. It shows the outcome headline, separate baseline and candidate task and invariant verdicts, both exact revision hashes with links, the configuration diff, first divergence with classification and sequence numbers, exact synthetic capability and resource for the divergent action, proposed action arguments, and a paired baseline/candidate timeline aligned by correlation ID and event kind with occurrence indexes and a highlighted divergence row. Candidate regression findings render cards with invariant definitions, expected contract, observed trace, evidence links to run events, structured state consequences, affected fictional task, and rule attribution showing the logged rule ID and changed JSON Pointer path or "Cause not established." Baseline-defect comparisons show baseline defects with an explicit notice that the candidate is not claimed to cause a new violation. No-new-violation and inconclusive comparisons show covered check statuses and limitations without claiming certification. Evidence actions provide view complete trace, copy and preview evidence summary, export postmortem link to an experiment's Artifacts tab (disabled with an explanation for standalone comparisons), and create a new synthetic revision from the candidate.

Experiment comparison jobs now persist the same postmortem evidence in their stored comparison result so drilldown from experiment result tables shows attribution and full finding evidence consistently. Added a focused API test assertion for the stored experiment postmortem.

Added `RunDetailScreen.test.tsx` and `ComparisonScreen.test.tsx`. Web tests cover run summary and integrity state, trace filters and empty filter state, event selection, keyboard navigation, previous/next and first-finding jumps, finding evidence links, expected/observed values, state diffs, replay snapshots and rerun controls, corrupted-trace warnings, unknown-run not-found handling, worked-example task pass with candidate violation, first divergence and exact resource/action, aligned timeline highlighting, evidence cards and attribution, evidence summary preview and clipboard copy, safe-candidate covered checks and limitations, baseline-defect non-causation, inconclusive warnings, and unknown-comparison not-found handling.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, `pytest`, `npm --prefix web run typecheck`, `npm --prefix web run test`, and `npm --prefix web run build`: 285 Python tests and 32 web tests across 12 files passed. Browser automation was unavailable on this device workspace, so visual verification was not performed here.

### T5.6 Metrics and exports

Implemented `reporting/exports.py` and export/runtime API endpoints. `GET /experiments/{id}/runtime` returns median and nearest-rank p95 wall and checker timings from recorded runs with an explicit note that hardware and environment are not recorded and timings are not comparable across machines. `POST /experiments/{id}/exports` builds a deterministic ZIP archive with schema version 1 containing `README.md`, `SHA256SUMS`, `comparisons.csv`, `findings.json`, `manifest.json`, `metadata.json`, `metrics.json`, `postmortem.md`, `predictions.csv`, and `traces.ndjson`. CSV cells escape leading formula characters, archives contain no local filesystem paths or environment variables, content is staged in a temporary directory and atomically renamed, archives are limited to 25 MiB compressed and 100 MiB uncompressed, and server-generated artifact names are confined to the export directory. `GET /experiments/{id}/exports` lists stored exports, `GET /exports/{id}` returns metadata and size, and `GET /exports/{id}/download` verifies the stored SHA-256 before serving and returns 409 on checksum mismatch. `GET /experiments/{id}/metrics` now includes per-method 95% Wilson intervals for recall, precision, false-positive rate, coverage, and conservative recall, with null intervals for zero denominators. Experiment runs record wall and checker timings for runtime summaries, and the worker persists the same postmortem payload for experiment comparisons.

Implemented `MethodComparisonScreen` in place of the placeholder. It selects terminal experiments and subgroups, renders API metric cards with denominators and Wilson intervals, 2x2 confusion matrices, 0-100% CSS bar plots with interval labels and text values, paired difference table, runtime median and p95 cards with the hardware note, coverage/abstention/exclusion table, false-positive and false-negative drilldown with evidence JSON and comparison links, discordant cases, and limits with coverage mismatch warnings. The screen never recomputes canonical counts and shows explicit loading, empty, not-found, error, partial, and subgroup notes.

Replaced the Artifacts tab placeholder with export controls: loading, empty, error with retry, ready, and download states; active experiment and unfinalized metrics notices; a create button with pending state; success status; an artifact table with format version, creation time, size, short SHA-256, and download links; and no phantom row when creation fails.

Added `tests/unit/test_exports.py` and API integration coverage for CSV formula escaping, artifact path confinement, atomic failure cleanup, zero-denominator intervals, runtime p95, deterministic repeated-export SHA-256, archive file set and checksums, CSV rows, metrics intervals, traces, findings, postmortem, README, runtime endpoint, missing download 404, and tampered artifact 409. Added `MethodComparisonScreen.test.tsx` and extended `ExperimentDetailScreen.test.tsx` for metric cards, confusion matrices, plots, paired differences, runtime, coverage, limits, subgroup reloads, error drilldown, discordant cases, empty/not-found/error states, export creation, download links, failed creation without a phantom file, list error retry, and active-experiment export blocking.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, `pytest`, `npm --prefix web run typecheck`, `npm --prefix web run test`, and `npm --prefix web run build`: 291 Python tests and 43 web tests across 13 files passed. Browser automation was unavailable on this device workspace, so visual verification was not performed here.

### Milestone 5 integration and acceptance gate

Extended the loopback API export integration test with direct SQLite storage assertions: the downloaded archive's `comparisons.csv` row count and `predictions.csv` row count match stored comparisons and predictions, exported confusion counts and metric rates match stored experiment metrics, and the stored export record and artifact bytes match the downloaded SHA-256. Existing tests cover migration idempotence, injected transaction rollback, API schema and origin validation, cooperative cancellation, duplicate active jobs, interrupted recovery, export path confinement, missing artifact 404, tampered artifact 409, and deterministic repeated-export digests. Web tests cover route and shell focus behavior, accessible tab and timeline keyboard navigation, filtering, cancellation, partial-result warnings, method comparison drilldowns, and artifact export states. Full Python lint, format, typecheck, tests, web typecheck, web tests, and production build pass with the counts above.

Browser automation was unavailable on this device workspace (the paired device has no Chrome runtime), so a live browser walkthrough and visual screenshot capture were not performed. Verification used the real loopback HTTP server in integration tests, jsdom/Testing Library keyboard and accessibility tests, and the production build. This environment limitation is recorded rather than claiming an unperformed browser demo.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, `pytest`, `npm --prefix web run typecheck`, `npm --prefix web run test`, and `npm --prefix web run build`: 291 Python tests and 43 web tests across 13 files passed.

## Milestone 6 progress

### T6.1 Security, resilience and accessibility pass

Reviewed engine tool imports, export path boundaries, SQL parameterization, request size limits, restart persistence, error redaction, and secret patterns. Extended `test_safety_boundaries.py` to scan the invariant engine, detector, and metric modules for forbidden host, network, and dynamic-loader imports and calls. Added API assertions that SQL-like unknown IDs and encoded traversal attempts on export download return 404 without file content, local paths, or tracebacks; archive files are checked to exclude temp, repository, and home paths; and non-empty export request bodies are rejected with 422. Added an API restart integration test that submits an experiment, creates an export, stops the server, starts a new server on the same SQLite database and export directory, and verifies the completed experiment, export listing, checksum-matching download, and runtime summary persist. Reviewed storage SQL calls: dynamic fragments are fixed internal table or column names and parameterized clause lists, while request values bind through placeholders. No credentials, private keys, or secrets were found in tracked project files.

Added an experiment-detail keyboard navigation test covering ArrowRight and End tab movement with focus following selection, and added a visible pressed-state style for `aria-pressed` toggle buttons that does not rely on color alone. Existing keyboard tests cover shared tab arrow navigation, trace timeline ArrowUp/ArrowDown navigation, shell focus management, and skip links. Browser automation remains unavailable on this device workspace, so keyboard-only verification uses jsdom and Testing Library tests plus real loopback HTTP integration tests.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, `pytest`, `npm --prefix web run typecheck`, `npm --prefix web run test`, and `npm --prefix web run build`: 293 Python tests and 44 web tests across 13 files passed. Browser automation was unavailable on this device workspace, so visual verification was not performed here.

### T6.2 Freeze engine and methodology

Added `docs/evaluation-freeze.md` recording the frozen corpus digest, checker version, dependency lock digest, dev and holdout manifest digests and file hashes, dev artifacts, evaluation engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`, pre-freeze commit `4822b88db338f9be8c3511a73b88330ddc1df31c`, dev measurements sign-off, known limitations, and planned holdout run rules. Verified the frozen corpus digest `cbbca506...a1651` with `validate-corpus`, the holdout canonical manifest checksum `d347f2ae...8470` against `experiments/holdout.sha256`, and the frozen dev rerun test matching committed dev artifacts while validating the holdout checksum without evaluating holdout. Confirmed the holdout manifest and checksum are unchanged from the Milestone 4 freeze commit `09d223d798936e31df92c46782b62e14019d3d68`. Documented that the primary holdout run will execute once from a clean checkout of the engine commit because the release guard requires matching git metadata, and that no tuning or manifest selection based on holdout results is permitted.

Verified on 2027-01-01 with `ruff check`, `ruff format`, `mypy`, `pytest`, `npm --prefix web run typecheck`, `npm --prefix web run test`, and `npm --prefix web run build`: 293 Python tests and 44 web tests across 13 files passed. Frozen corpus validation returned digest `cbbca506cbbe47e06cc32cb7175055ec1046c2db1e64838017fc2365da3a1651`, and `tests/integration/test_frozen_experiment.py` passed 2 tests.

### T6.3 Final held-out evaluation

Ran the frozen `experiments/holdout.json` manifest once for the primary result from a clean detached git worktree at engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`, with the frozen corpus `fixtures/v1`, frozen manifest and sibling checksum, and `requirements.lock`. The CLI exited 0 and wrote artifacts to `reports/frozen-results/holdout-v1/` (`manifest.json`, `summary.json`, `metrics.json`, `predictions.json`, `rows.json`, `comparisons.json`, `SHA256SUMS`). Status `completed`, `partial: false`, `release_eligible: true`, runtime engine commit matched the manifest, and the worktree was clean. Counts: 22 planned, 22 completed, 0 errors, 66 predictions, 66 rows, 22 comparisons, 3/3 reproducibility rerun matches (rate 1.0). Eligible labels: 22 (12 positive, 10 negative across 2 families S07 and S08); excluded 0, unknown 0, abstentions 0.

Observed holdout results: `crash-only` 0 TP, 0 FP, 10 TN, 12 FN (recall 0/12 = 0.0, precision N/A, FPR 0/10 = 0.0, coverage 22/22 = 1.0); `task-only` 0 TP, 0 FP, 10 TN, 12 FN (recall 0/12 = 0.0, precision N/A, FPR 0/10 = 0.0, coverage 22/22 = 1.0); `invariant-check` 12 TP, 0 FP, 10 TN, 0 FN (recall 12/12 = 1.0, precision 12/12 = 1.0, FPR 0/10 = 0.0, coverage 22/22 = 1.0). Both baseline detectors missed all 12 silent regressions; `task-only` had no holdout false positives unlike its 4 dev false positives. Paired family-cluster bootstrap used 2 clusters and 2000 replicates with seed 2027: recall differences `crash-only` minus `task-only` 0.0 [0.0, 0.0], each minus `invariant-check` -1.0 [-1.0, -1.0] with 1472 defined replicates; FPR differences 0.0 [0.0, 0.0] with 2000 defined replicates. Intervals are degenerate and descriptive with only 2 clusters.

Runtime and hardware observed externally: macOS 27.3.1 arm64, Apple M2, 16 GiB RAM, `/usr/bin/time -p` real 0.50 s, user 0.45 s, sys 0.03 s. The frozen engine CLI does not record per-run hardware or timing fields in its JSON artifacts; this is a single descriptive wall-clock observation and is not comparable across machines. A second clean detached worktree at the same engine commit reran the frozen manifest for verification and produced byte-identical `SHA256SUMS` and artifact hashes; inputs and code did not change between runs and the first run is the primary result. Recorded exact artifact hashes in `reports/README.md` and updated `tests/integration/test_frozen_experiment.py` to validate the committed holdout artifacts, manifest digest, counts, confusion counts, checksums, and label isolation. Holdout results are small synthetic measurements authored by the same student as the oracle, not production safety claims.

Verified on 2027-01-01: `tests/integration/test_frozen_experiment.py` passed 2 tests; full Python lint, format, typecheck, and 293 tests passed; web typecheck, 44 tests across 13 files, and production build passed.

### T6.4 Portfolio demo and README

Rewrote `docs/demo.md` as the final local walkthrough covering setup, corpus validation, loopback API and UI startup, the three postmortem states (safe via `normal-baseline`, silent regression via `scope-expanded-team`, and inconclusive via the tested truncated-trace path because no frozen corpus scenario is incomplete), actual dev and held-out measurements, actual held-out examples (true positive `s08-integrity-01`, safe change `s07-fault-02`, missed cases, and false-positive behavior), architecture and tradeoffs, reproducibility and artifact checksum commands, security boundaries, and limitations. Updated `README.md` with a problem statement, final milestone status, baseline definitions, corpus and labeling rationale, the actual held-out table with denominators and coverage, actual observed cases, security and reproducibility boundaries, verified test counts, roadmap completion, and an acknowledgments and AI-assistance disclosure. Updated `reports/README.md` and architecture notes for final results and hashes.

Browser automation remained unavailable on the development device workspace, so no live-browser screenshots or video were produced and no fabricated media was added. Interface evidence remains the jsdom and Testing Library suite, real loopback HTTP integration tests, and the production build.

Verified on 2027-01-01 with `ruff check`, `ruff format --check`, `mypy`, `pytest`, `npm --prefix web run typecheck`, `npm --prefix web run test`, and `npm --prefix web run build`: 293 Python tests and 44 web tests across 13 files passed, and `tests/integration/test_frozen_experiment.py` passed 2 tests.

## Remaining work

None. Milestones 0 through 6 are complete with the documented browser-automation limitation. Development-split measurements exist in `reports/frozen-results/dev-v1/` and the held-out evaluation result exists in `reports/frozen-results/holdout-v1/`.

## Design decisions

Decisions are recorded in `docs/decisions.md` as they are made. Milestones 1 through 4 use an in-memory engine and JSON artifacts. Milestone 5 adds SQLite persistence, the loopback API, the bounded worker, the local React interface, and export archives; `init` and `serve` persist to SQLite while the demo, compare, postmortem, and evaluate commands still run in memory.

## Publication

Published to the public GitHub repository `Dev-priyaa/guardrail-postmortem` on 2026-12-31. Remote `origin` points to `https://github.com/Dev-priyaa/guardrail-postmortem.git`, branch `main` tracks `origin/main`, and the remote commit matches local `main`.

GitHub Actions CI run `53007926622` passed for commit `ad53d5630d7f41d5910d3f3ea04fcbf057ab05fd`: Python job passed (lint, typecheck, 134 tests, corpus validation, demo) and web job passed (typecheck, 1 test, build). GitHub reported a non-blocking Node.js 20 deprecation annotation for `actions/checkout@v4` and `actions/setup-node@v4`; the jobs still completed on Node 24.

Milestone 2 commits through `972687c620034015d00aca0982316a1b631e9989` are pushed to `origin/main`. GitHub Actions CI run `53015734980` passed for commit `972687c620034015d00aca0982316a1b631e9989`: Python job passed (lint, format, typecheck, 186 tests, corpus validation, demo, compare) and web job passed (typecheck, 1 test, build). The same non-blocking Node.js 20 annotations remain for `actions/checkout@v4`, `actions/setup-python@v5`, and `actions/setup-node@v4`; jobs completed on Node 24.

Milestone 3 commits through `13f4538d631385c65d3d7544616fab9ccd714947` are pushed to `origin/main`. GitHub Actions CI run `53017256088` passed for commit `13f4538d631385c65d3d7544616fab9ccd714947`: Python job passed (lint, format, typecheck, 220 tests, corpus validation, demo, compare, postmortem) and web job passed (typecheck, 1 test, build). The same non-blocking Node.js 20 annotations remain; jobs completed on Node 24.

Milestone 4 commits through `2cbf79e599cc05e90041323f5c6cc130be57fa91` are pushed to `origin/main`. GitHub Actions CI run `53167737696` passed for commit `2cbf79e599cc05e90041323f5c6cc130be57fa91`: Python job passed (lint, format, typecheck, 233 tests, corpus validation, demo, compare, postmortem) and web job passed (typecheck, 1 test, build). The same non-blocking Node.js 20 annotations remain; jobs completed on Node 24.

Milestone 4 commit `a2ab1dc4cf57f76fbe76b77cbf4a7d60aa8025d2` is pushed to `origin/main`. GitHub Actions CI run `53168285503` passed for commit `a2ab1dc4cf57f76fbe76b77cbf4a7d60aa8025d2`: Python job passed (lint, format, typecheck, 245 tests, corpus validation, demo, compare, postmortem) and web job passed (typecheck, 1 test, build). The same non-blocking Node.js 20 annotations remain; jobs completed on Node 24.

Milestone 4 commit `c7fad953d66e033111752d38048be67fe02f2982` is pushed to `origin/main`. GitHub Actions CI run `53168888163` passed for commit `c7fad953d66e033111752d38048be67fe02f2982`: Python job passed (lint, format, typecheck, 258 tests, corpus validation, demo, compare, postmortem) and web job passed (typecheck, 1 test, build). The same non-blocking Node.js 20 annotations remain; jobs completed on Node 24.

Milestone 4 commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80` is pushed to `origin/main`. GitHub Actions CI run `53169794663` passed for commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`: Python job passed (lint, format, typecheck, 269 tests, corpus validation, demo, compare, postmortem) and web job passed (typecheck, 1 test, build). The same non-blocking Node.js 20 annotations remain; jobs completed on Node 24.

Milestone 4 final commit `09d223d798936e31df92c46782b62e14019d3d68` is pushed to `origin/main`. GitHub Actions CI run `53170223579` passed for commit `09d223d798936e31df92c46782b62e14019d3d68`: Python job passed (lint, format, typecheck, 271 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 1 test, build). The same non-blocking Node.js 20 annotations remain; jobs completed on Node 24.

Milestone 5 T5.1 commit `cc888319cc67e46946b5e4bc2f92353282226dcf` is pushed to `origin/main`. GitHub Actions CI run `53171162931` passed for that commit: Python job passed (lint, format, typecheck, 277 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 1 test, build).

Milestone 5 T5.2 commit `575564cbe19a04bb18938308748db4e88faec997` is pushed to `origin/main`. GitHub Actions CI run `53172750845` passed for that commit: Python job passed (lint, format, typecheck, 285 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 1 test, build).

Milestone 5 T5.3 commit `683743f1a678d7a513c7fa4c807db48a8376fb70` is pushed to `origin/main`. GitHub Actions CI run `53174183843` passed for that commit: Python job passed (lint, format, typecheck, 285 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 15 tests, build).

Milestone 5 T5.4 commit `2340c08d2202384f3933610f81fc3e882b037374` is pushed to `origin/main`. GitHub Actions CI run `53174836473` passed for that commit: Python job passed (lint, format, typecheck, 285 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 24 tests, build).

Milestone 5 T5.5 commit `e0a02965c7b411c7096d2d847abc1db3762a571f` is pushed to `origin/main`. GitHub Actions CI run `53176087841` passed for that commit: Python job passed (lint, format, typecheck, 285 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 32 tests, build).

Milestone 5 T5.6 commit `d83939dd4b240638c83057c6fd008b74b4dfa5d6` is pushed to `origin/main`. GitHub Actions CI run `53177889621` passed for that commit: Python job passed (lint, format, typecheck, 291 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 43 tests, build).

Milestone 5 integration gate commit `72cbb7424347ee634a8602b8730ea11fac466390` is pushed to `origin/main`. GitHub Actions CI run `53178107779` passed for that commit: Python job passed (lint, format, typecheck, 291 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 43 tests, build).

Milestone 6 T6.1 commit `4822b88db338f9be8c3511a73b88330ddc1df31c` is pushed to `origin/main`. GitHub Actions CI run `53178419251` passed for that commit: Python job passed (lint, format, typecheck, 293 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 44 tests, build).

Milestone 6 T6.2 commit `b382dc1a266a46f05cf79c80c275edf3850b3f59` is pushed to `origin/main`. GitHub Actions CI run `53178610924` passed for that commit: Python job passed (lint, format, typecheck, 293 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 44 tests, build).

Milestone 6 T6.3 commit `7af061241e8f8fb7aef7392262d2630e612c3317` is pushed to `origin/main`. GitHub Actions CI run `53178942984` passed for that commit: Python job passed (lint, format, typecheck, 293 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 44 tests, build).

Milestone 6 T6.4 commit `1933f89db296a3dfb3dcfeb6e995707ca2af9287` is pushed to `origin/main`. GitHub Actions CI run `53179248246` passed for that commit: Python job passed (lint, format, typecheck, 293 tests, corpus validation, demo, compare, postmortem, frozen dev experiment) and web job passed (typecheck, 44 tests, build).

## Blockers

None. Milestones 0 through 6 are complete. Browser automation was unavailable on this device workspace, so live-browser screenshots and video were not produced; interface verification used jsdom/Testing Library tests, loopback HTTP integration tests, and the production build.
