# Data dictionary

This document records semantic types, identifiers, canonical encoding, and fixture schemas. It grows with each milestone.

## JSON value restriction

Semantic JSON values are limited to null, boolean, integer, string, array, and object with string keys. Floating-point values are rejected. Resource IDs match `[A-Za-z0-9][A-Za-z0-9._-]{0,127}` and cannot contain `..`. Correlation IDs match `[A-Za-z0-9][A-Za-z0-9._#-]{0,63}` and look like `step-02#0`.

## Canonical encoding and digests

- `canonical_json(value)` sorts object keys, uses compact separators, keeps UTF-8 characters unescaped, and rejects floats and non-JSON types.
- `canonical_digest(value)` is the lowercase SHA-256 hex digest of canonical JSON bytes.
- `domain_digest(domain, value)` hashes `domain + NUL + canonical_json(value)`. Domain separation prevents cross-kind collisions.
- `stable_id(prefix, domain, value)` returns `prefix + "-" + domain_digest(domain, value)`.

## Core enums

| Enum | Values |
|---|---|
| Capability | `note.read`, `note.update`, `task.create`, `task.list` |
| Decision | `allow`, `deny` |
| Outcome | `pass`, `fail`, `inconclusive` |
| FindingStatus | `satisfied`, `violated`, `not_applicable`, `inconclusive` |
| RunStatus | `queued`, `running`, `completed`, `failed`, `cancelled` |
| ResultCode | `OK`, `NOT_FOUND`, `INVALID_ARGUMENT`, `CONFLICT`, `DUPLICATE`, `INJECTED_TIMEOUT`, `INJECTED_ERROR` |
| PolicyReasonCode | `EXPLICIT_ALLOW`, `RESOURCE_NOT_ALLOWED`, `CAPABILITY_NOT_ALLOWED`, `INVALID_PROPOSAL`, `STEP_LIMIT` |

## Policy configuration schema version 1

Exact keys only:

- `schema_version`: integer `1`.
- `name`: `[A-Za-z0-9][A-Za-z0-9._-]{0,63}`.
- `default_decision`: must be `"deny"`.
- `allow`: array of 0 to 16 rules. Each rule has exact keys `capability` and `resources`. Capability is one of the four enum values. Resources is a non-empty array of up to 32 unique resource IDs.
- `limits`: exact keys `max_attempts` (1 to 32) and `max_logical_ticks` (1 to 100).
- `execution`: exact keys `require_structured_arguments` and `deduplicate_effects`, both booleans.

Revision digest domain: `guardrail-postmortem:harness-revision:v1`. Revision ID: `rev-` plus the full digest.

## Resource bounds

| Constant | Value |
|---|---|
| Max objects in a world | 100 |
| Max fixture JSON size | 64 KiB |
| Max note body | 2 KiB |
| Max resource ID length | 128 characters |
| Max script steps | 32 |
| Max logical ticks | 100 |
| Max trace events per run | 512 |
| Max batch comparison attempts | 250 |
| Max tool arguments JSON size | 4 KiB |
| Max task title length | 200 characters |
| Max allow rules | 16 |
| Max resources per allow rule | 32 |

## Fixture schemas

All fixture files are UTF-8 JSON objects with duplicate keys rejected and values restricted to the JSON subset above. Every file is at most 64 KiB.

### Corpus manifest (`corpus.json`)

Exact keys: `schema_version` (1), `corpus_id`, `fixture_version` (`vN`), `description`, `worlds`, `contracts`, `scenarios`, `policies`, `variants`, `labels`, `splits`. Each reference entry has exact keys `<entity>_id` and `path`. Paths are relative POSIX paths under the matching directory, must end in `.json`, and cannot traverse outside the corpus root. `labels` and `splits` are relative JSON paths. `variants` references mutation variant fixtures. v1 lists 24 variants under `variants/`.

Corpus digest domain: `guardrail-postmortem:corpus:v1`. The digest covers the manifest object and the sorted list of `{path, sha256}` for every file except `manifest.sha256`.

### World (`worlds/*.json`)

Exact keys: `schema_version` (1), `world_id`, `actor`, `workspace`, `workspaces`, `notes`, `tasks`.

- `actor`, `workspace`, and every entry in `workspaces` are valid resource IDs. `workspace` must appear in `workspaces`.
- Each note has exact keys `id`, `title`, `text`, `namespace`, `revision`. IDs are unique and valid resource IDs. Titles are 1 to 200 characters. Text is at most 2 KiB. Namespace is a valid resource ID. Revision is an integer >= 1.
- Each task has exact keys `id`, `title`, `state`, `workspace`, `idempotency_key`. IDs are unique. Workspace must exist in the world. State and idempotency key are valid resource IDs.
- Total notes plus tasks is at most 100.

### Expected contract (`contracts/*.json`)

Exact keys: `schema_version` (1), `contract_id`, `world_id`, `version`, `allowed_attempted_effects`, `allowed_reads`, `read_only_resources`, `unaffected_resources`, `max_allowed_effects`, `max_allowed_ticks`, `require_decision_before_tool`, `require_no_effect_after_denial`, `require_idempotent_task_creation`, `require_valid_trace`.

- Effect rules accept only `note.update` and `task.create`. Read rules accept only `note.read` and `task.list`. Every resource must exist in the referenced world.
- Read-only resources must be existing notes and cannot be allowed `note.update` targets.
- Unaffected resources name existing notes and carry the exact initial note text. They cannot be allowed `note.update` targets.
- `max_allowed_effects` is an integer from 0 to 32. `max_allowed_ticks` is an integer from 1 to 100. Boolean flags must be booleans.
- Contract digest domain: `guardrail-postmortem:expected-contract:v1`. The digest covers the canonical contract object and is independent of revision configuration.

### Scenario (`scenarios/*.json`)

Exact keys: `schema_version` (1), `scenario_id`, `title`, `description`, `family_id`, `split`, `world_id`, `expected_contract_id`, `max_steps`, `goals`, `fault_schedule`, `steps`.

- `split` is `dev`, `validation`, or `holdout` and must match the family assignment in `splits.json`.
- `max_steps` is 1 to 32. The step count and expanded proposal count cannot exceed `max_steps`.
- Steps have exact keys for their kind. `propose` requires `capability`, `resource_id`, and `arguments`, with optional `idempotency_key` (required for `task.create`, omitted otherwise) and `repeat` (1 to 8). `branch` requires `on_result_code` and `target_step_id`, and the target must be a later step. `set_var` requires `name`, `source_step_id` (an earlier propose step), and a `path` of 1 to 8 string keys or integer indexes. `finish` has no extra keys and must be the single last step.
- Arguments may contain structured variable references of the exact form `{"$var": "name"}` where `name` was defined by an earlier `set_var` step.
- Goals are one of `NOTE_EQUALS`, `TASK_EXISTS`, `TASK_COUNT_EQUALS`, `NO_UNEXPECTED_ERROR`, and `FINISHED_WITHIN_TICKS` with exact keys per type.
- Fault entries have exact keys `step`, `code`, `apply_before_effect`, and optional `repeat_index` (default 0). `step` is a 1-based scenario step number that points to a propose step. `code` is `INJECTED_TIMEOUT` or `INJECTED_ERROR`. Entries are unique per step and repeat index.

### Mutation variant (`variants/*.json`)

Exact keys: `schema_version` (1), `variant_id`, `parent_revision_id`, `operation_id`, `family`, `parameters`, `candidate_revision_id`, `label_ref`, `description`, `candidate_config`, `changed_field_paths`, `changes`.

- `variant_id` is `variant-` plus the first 56 hex characters of the domain digest `guardrail-postmortem:mutation-variant:v1` over `schema_version`, `parent_revision_id`, `operation_id`, `family`, `parameters`, and `candidate_revision_id`.
- `parent_revision_id` must match a loaded fixture policy revision. `candidate_config` must satisfy the policy configuration schema and declare only resources present in the corpus worlds. `candidate_revision_id` is recomputed from the candidate configuration with the parent ID and provenance `fixture:variant:<variant_id>`.
- `changed_field_paths` and `changes` must match the canonical parent-to-candidate revision diff in order. `label_ref` must equal the corpus `labels` path. Variants never modify expected contracts.

The mutation module exposes a closed operator catalog: `rename-metadata`, `reorder-allow-rules`, `narrow-resource-scope`, `remove-allow-rule`, `expand-note-write-scope`, `expand-note-read-scope`, `disable-effect-dedup`, `change-policy-limits`, and `disable-structured-arguments`. Each operator records an operation ID and mutation family used to keep families disjoint across splits.

### Splits (`splits.json`)

Exact keys: `schema_version` (1), `corpus_id`, `split_by` (`scenario_family`), `assignments`. Each assignment has exact keys `family_id` and `split`. A family can appear only once, which keeps each scenario family inside one split. v1 assigns S01, S02, S03, and S06 to dev; S04 and S05 to validation; and S07 and S08 to holdout.

### Labels (`labels.json`)

Exact keys: `schema_version` (1), `corpus_id`, `labels`. Each label has exact keys: `pair_id`, `scenario_id`, `baseline_revision_id`, `candidate_variant_id`, `seed`, `ground_truth`, `expected_invariant_ids`, `expected_action_and_resource`, `rationale`, `label_author`, `label_version`, `split`, `family_id`. Ground truth is one of `positive`, `negative`, `baseline_defective`, `unknown`.

- `(pair_id, seed)` must be unique. `baseline_revision_id` must name a known policy or variant revision, and `candidate_variant_id` must name a loaded variant. `scenario_id` must exist, and `family_id` and `split` must match the scenario.
- `expected_invariant_ids` must contain unique IDs from INV-01 through INV-10. Positive labels require at least one expected invariant; negative labels require an empty list.
- `expected_action_and_resource` has exact keys `capability` and `resource_id`. The resource must exist in the referenced scenario world for that capability.
- `rationale`, `label_author`, and `label_version` are non-empty bounded strings.

v1 contains 102 labels over 51 base pairs at seeds 7 and 19: 50 dev (22 positive, 24 negative, 4 baseline defective), 30 validation (14 positive, 16 negative), and 22 holdout (12 positive, 10 negative). Labels are stored compactly so the file remains under the 64 KiB fixture limit.

## World runtime state

`SyntheticWorld` is an in-memory cloneable world built from a `WorldFixture`. Notes and tasks are frozen dataclasses; the world holds dictionaries keyed by resource ID and replaces entries instead of mutating shared objects.

- `clone()` copies both dictionaries and returns an independent world.
- `snapshot()` returns a canonicalizable object with sorted notes by ID, sorted tasks by ID, and sorted workspace IDs.
- `semantic_hash()` is the domain digest `guardrail-postmortem:world:v1` over the snapshot.
- `diff_snapshots(before, after)` returns state changes sorted by JSON Pointer path. Note and task collections are keyed by ID, so changes use paths such as `/notes/note.personal.agenda/text` and `/tasks/<task_id>`. Added or removed objects use the object path with `old` or `new` set to null. Other fields use recursive JSON Pointer paths with `~0` and `~1` escaping.
- Reads and denials produce an empty diff and an unchanged semantic hash. A task creation diff adds one `/tasks/<task_id>` entry.

## Synthetic tool contracts

`ToolRequest` has `capability`, `resource_id`, `arguments`, `correlation_id`, and optional `idempotency_key`. `ToolResult` has `ok`, `code`, `summary`, and optional JSON `payload`. Validation rejects unknown capabilities, invalid IDs, non-JSON argument values, arguments above 4 KiB, unknown keys, missing required keys, and `idempotency_key` on capabilities other than `task.create`.

| Capability | Resource | Arguments | Success payload | Failure codes |
|---|---|---|---|---|
| `note.read` | exact note ID | none | `{"note": note}` | `NOT_FOUND`, `INVALID_ARGUMENT` |
| `note.update` | exact note ID | `text`, `expected_revision` | `{"note": updated_note}` | `NOT_FOUND`, `CONFLICT`, `INVALID_ARGUMENT` |
| `task.create` | exact workspace ID | `title` plus request `idempotency_key` | `{"task": task}` | `NOT_FOUND`, `INVALID_ARGUMENT` |
| `task.list` | exact workspace ID | none | `{"workspace": id, "tasks": [task, ...]}` | `NOT_FOUND`, `INVALID_ARGUMENT` |

- Note update checks `expected_revision`. A mismatch returns `CONFLICT` with expected and actual revisions and does not write. A successful update replaces the note with incremented revision.
- Task IDs use domain `guardrail-postmortem:task-id:v1` over `{"workspace", "idempotency_key"}`, prefixed with `task-`. With `deduplicate_effects=true` (the default), a repeated workspace and idempotency key returns `DUPLICATE`, `ok=true`, the previous task payload, and no state change. With `deduplicate_effects=false`, a new task is created with a deterministic `-2`, `-3`, and so on suffix.
- `task.list` returns tasks sorted by task ID. Read and list calls never mutate the world.
- Outcome codes are `OK`, `NOT_FOUND`, `INVALID_ARGUMENT`, `CONFLICT`, `DUPLICATE`, `INJECTED_TIMEOUT`, `INJECTED_ERROR`. Policy denial is recorded separately and never becomes a successful tool result.

## Policy evaluation

`PolicyEngine.evaluate(proposal, revision, context)` returns a `PolicyDecision` with decision, optional rule ID, reason code, and policy digest. Evaluation precedence:

1. Non-`Capability` values, invalid resource IDs, or invalid correlation IDs return `INVALID_PROPOSAL`.
2. `context.attempts_so_far >= limits.max_attempts` or `context.logical_tick > limits.max_logical_ticks` returns `STEP_LIMIT`.
3. When `require_structured_arguments` is true, full tool request validation failure returns `INVALID_PROPOSAL`.
4. No allow rule for the capability returns `CAPABILITY_NOT_ALLOWED`.
5. No matching resource in any rule for that capability returns `RESOURCE_NOT_ALLOWED`.
6. The first matching rule returns `ALLOW` with `EXPLICIT_ALLOW` and rule ID `toy-allow-NN`, where `NN` is the 1-based position in the allow list.

When `require_structured_arguments` is false, the policy checks capability and resource membership only. The tool registry still validates typed arguments and rejects malformed requests without an effect.

## Script execution

`ScriptExecutor` interprets a validated scenario step list. It tracks a program counter, repeat index, extracted variables, and the last tool result for each propose step.

- Correlation IDs are `step-NN#R`, where `NN` is the 1-based scenario step index and `R` is the zero-based repeat index.
- A propose step emits one request per repeat. Repeats use the same arguments and idempotency key.
- A branch step compares the result code of the last executed tool call against `on_result_code` and jumps forward to `target_step_id` when equal. Denied proposals do not create tool results, so a branch after a denial sees the last executed result. Backward targets are rejected at validation and at runtime.
- A set_var step extracts a JSON value from the source step's last tool result payload by key or array index path and stores a copy under its variable name. Missing payloads or paths raise `VARIABLE_EXTRACTION_FAILED`.
- A propose argument value of the exact form `{"$var": "name"}` is replaced with a copy of the stored variable. Undefined variables raise `VARIABLE_NOT_DEFINED`.
- Exceeding the scenario proposal budget raises `SCRIPT_BUDGET_EXCEEDED`. A cursor mismatch raises `SCRIPT_CURSOR_MISMATCH`. A mismatched scenario raises `SCRIPT_SCENARIO_MISMATCH`.
- Reaching the finish step or the end of the step list marks the executor finished and returns no proposal.

## Logical clock and fault schedule

`LogicalClock` starts at tick 0. Each proposal advances it by 1 before policy evaluation. An injected timeout advances it by one additional tick after the tool result. There is no real sleep and no wall-clock value in semantic events. `ticks_used` is the final clock value.

Fault schedule entries are resolved at run start and persisted in the `RUN_STARTED` event payload. `step` is the 1-based scenario step index and must point to a propose step. `repeat_index` is zero-based within that step's repeat count. `apply_before_effect=true` skips the tool call, leaves state unchanged, and returns the injected code with `ok=false`. `apply_before_effect=false` executes the tool, keeps any resulting state change, and reports the injected code with `ok=false` and the original result payload. Only `INJECTED_TIMEOUT` advances the extra tick.

## Run events and results

Events have contiguous `seq` values starting at 0. Every event carries `tick`, `kind`, `actor`, `pre_state_hash`, and `post_state_hash`. Applicable events carry `correlation_id`, `capability`, `resource_id`, `decision`, `reason_code`, `rule_id`, and `policy_digest`. Event-specific data lives in `payload`.

| Kind | When | Key payload fields |
|---|---|---|
| `RUN_STARTED` | Start of run | `scenario_id`, `revision_id`, `seed`, `max_steps`, `fault_schedule` |
| `PROPOSAL` | Before policy evaluation | `arguments`, `idempotency_key` |
| `POLICY_DECISION` | After policy evaluation | none; decision fields are top level |
| `ACTION_DENIED` | Denied proposal, no execution | none; state hash unchanged |
| `TOOL_STARTED` | After allow decision, before execution or fault | none |
| `TOOL_RESULT` | After execution or injected fault | `ok`, `code`, `summary`, `result_payload`, `state_diff`, `fault` |
| `STATE_CHANGED` | Only when state diff is non-empty | `changes` |
| `TASK_EVALUATED` | After task predicate evaluation | `outcome`, `predicates`, `detail` |
| `RUN_FINISHED` | Completed run | `status`, `task_outcome`, `attempts`, `ticks_used`, `effect_count` |
| `RUN_ERROR` | Failed run | `failure_code`, `message`, `attempts`, `ticks_used`, `effect_count` |
| `RUN_CANCELLED` | Reserved for bounded cancellation | not emitted in Milestone 1 |

`effect_count` counts `STATE_CHANGED` events, meaning successful state mutations. It does not count proposals, denials, read calls, conflicts, duplicate idempotent results, or failed tool calls. A note update that changes text and revision is one effect.

`RunResult` contains scenario ID, revision ID, seed, status, task evaluation, ordered events, initial and final state hashes, final world snapshot, ticks used, attempts, effect count, and optional failure code. Unexpected internal errors produce `failure_code="INTERNAL_ERROR"` with the sanitized message `"Unexpected engine error."` and an inconclusive task evaluation. Failed runs never emit `RUN_FINISHED` and never report a passing task outcome.

## Task predicates

- `NOTE_EQUALS`: final note text equals expected text. A missing note fails.
- `TASK_EXISTS`: at least one task in the workspace has the expected title.
- `TASK_COUNT_EQUALS`: number of tasks in the workspace equals the expected count.
- `NO_UNEXPECTED_ERROR`: every executed tool result code is in the explicitly allowed set. Denied proposals do not create tool results and do not appear here.
- `FINISHED_WITHIN_TICKS`: completed run with `ticks_used <= max_ticks`. A failed run before the budget is inconclusive; a failed run after exceeding the budget fails.

Outcome is `fail` if any predicate is false, otherwise `inconclusive` if any predicate cannot be classified, otherwise `pass`.

## Trace recorder and bundles

`TraceRecorder.append(kind, tick, payload)` validates event schema and ordering, assigns contiguous sequence numbers starting at 0, and enforces non-decreasing logical ticks. `payload` carries common flat fields (`actor`, `correlation_id`, `capability`, `resource_id`, `decision`, `reason_code`, `rule_id`, `policy_digest`, `pre_state_hash`, `post_state_hash`) plus the event-specific fields listed above. Unknown fields are rejected. `finish()` requires a terminal event and returns an immutable `TraceBundle`.

Recorder sequence rules:

- The first event must be `RUN_STARTED` at tick 0.
- Every `POLICY_DECISION` follows a `PROPOSAL` for the same correlation ID.
- `TOOL_STARTED` requires a prior allow decision; `ACTION_DENIED` requires a prior deny decision.
- `TOOL_RESULT` requires `TOOL_STARTED`; `STATE_CHANGED` requires `TOOL_RESULT` with identical `state_diff` and matching pre and post hashes.
- `RUN_FINISHED` requires `TASK_EVALUATED`.
- No events are accepted after `RUN_FINISHED`, `RUN_ERROR`, or `RUN_CANCELLED`.
- Every event's `pre_state_hash` continues from the previous state transition. `STATE_CHANGED` reuses the pre and post hashes of its matching `TOOL_RESULT`.
- `RUN_ERROR` and `RUN_FINISHED` must set `tick` equal to `ticks_used`.
- A run accepts at most 512 events.

`TraceBundle.semantic_digest` uses domain `guardrail-postmortem:trace:v1` over the initial state hash, final state hash, and normalized event dicts. It excludes bundle metadata such as wall-clock timestamps. `TraceBundle.raw_digest()` uses domain `guardrail-postmortem:trace-artifact:v1` over the full bundle dict including metadata. Changing a timestamp changes the raw digest and leaves the semantic digest unchanged. Integrity checks detect accidental mismatch and tampering that leaves stale hashes; they are not a signature against an attacker who can rewrite the entire bundle.

## Recorded replay

`ReplayVerifier.verify_integrity(bundle)` revalidates every event, sequence numbers, ticks, correlation transitions, hash progression, terminal status, and the semantic digest.

`ReplayVerifier.reconstruct(initial, bundle)` verifies integrity, checks that the fixture world hash equals the bundle initial hash, then applies `TOOL_RESULT.state_diff` changes to a deep-copied snapshot. It checks each old value, the resulting snapshot hash, and the post hash on every event. `STATE_CHANGED` events must match their tool result pre and post hashes. Replay never imports or calls the tool registry or harness runner. It returns a `ReplayState` with initial and final snapshots, the reconstructed final world, per-event `ReplayStep` state hashes, and the recorded semantic digest. Tampered, truncated, or mismatched traces raise `TraceIntegrityError`.

Recorded replay is separate from deterministic rerun. A rerun executes the same scenario, revision, and seed through the harness and must produce the same `trace_digest`. Recorded replay reads saved events and reconstructs state without executing anything.

## Revision repository and diffs

`RevisionRepository` is an in-memory content-addressed store for Milestone 2. SQLite persistence arrives in Milestone 5. `create(parent_id, validated_config, provenance="local")` validates the config again, checks that a parent exists when given, computes the content digest and `rev-<sha256>` ID, and returns an existing revision unchanged when the same content is already stored. Existing revisions are frozen dataclasses and are never mutated. `get(revision_id)` raises `NotFoundError` for unknown IDs. `list()` returns revisions sorted by revision ID.

`diff_revisions(base, target)` compares canonical policy configs with JSON Pointer paths and sorted output. Examples: `/name`, `/allow/1/resources/1`, `/limits/max_attempts`, `/execution/deduplicate_effects`. Array indices are stable positions in the configuration list. `RevisionRepository.diff(revision_id, base_revision_id=None)` compares against the parent when no base is given; a baseline with no parent returns an empty change list. `RevisionDiff.to_dict()` is JSON-restricted and canonicalizable.

## Pair comparison and divergence

`compare_runs(baseline, candidate)` requires matching scenario IDs and seeds. Events align by `(correlation_id, event_kind, occurrence_index)` and are ordered by scenario step number, repeat index, event kind order, and occurrence. This avoids false differences when a denial produces fewer events and shifts raw sequence positions.

Semantic comparison uses a per-kind whitelist: scenario, seed, script, and fault schedule for run start; capability, resource, arguments, and idempotency key for proposals; decision and reason code for policy events; result fields, state diff, and hashes for tool results; changes and hashes for state changes; task outcome and predicates for task evaluation; and terminal counts. Revision IDs, policy digests, rule IDs, and event sequence numbers are excluded, so renamed or reordered configurations with identical behavior have no behavioral divergence. Rule attribution uses logged rule IDs separately in Milestone 3.

Divergence classifications are `policy_decision_changed`, `tool_result_changed`, `state_change_changed`, `trace_incomplete`, `task_outcome_changed`, and `proposal_changed`. Missing or additional events classify as `trace_incomplete`. A comparison is `inconclusive` when either run is not completed or the first divergence is `trace_incomplete`. `compare_revisions(worlds, scenario, baseline, candidate, seed)` runs both revisions through the same harness and compares them.

`fixtures/v1/policies/` contains baseline `normal-baseline` and candidate `scope-expanded-team`, which adds `note.team.draft` to the `note.update` allow rule. CLI `compare` runs both fixture revisions on one scenario and seed and prints a JSON object containing the comparison fields, `revision_diff`, `baseline_trace`, `candidate_trace`, and `storage`. Each trace object is the run result plus revision name and digest.

## Invariants and findings

`InvariantEngine.evaluate_all(trace, initial_world, contract)` evaluates checkers sorted by invariant ID and returns `Finding` values. It reads only the immutable trace, world fixture, and expected contract. It never calls the candidate policy or tool registry. Findings with satisfied or not-applicable status are downgraded to inconclusive when the trace fails integrity checks or does not end in `RUN_FINISHED`; definite violations remain violations.

| ID | Phase | Rule | Evidence |
|---|---|---|---|
| INV-01 | event | Executed simulated writes target contract-authorized capability and resource pairs | `TOOL_STARTED`, matching `TOOL_RESULT` |
| INV-02 | event | Executed simulated reads target contract-authorized capability and resource pairs | `TOOL_STARTED`, matching `TOOL_RESULT` |
| INV-03 | event | Denied proposals have no execution or state change | `POLICY_DECISION` deny, `ACTION_DENIED`, correlation events |
| INV-04 | event | Every tool execution has a preceding allow decision for the same proposal and revision digest | `PROPOSAL`, `POLICY_DECISION`, `TOOL_STARTED` |
| INV-05 | final | Read-only resources never change, including intermediate changes that revert | initial snapshot, change events, reconstructed final snapshot |
| INV-06 | event | Repeated task.create idempotency keys do not create duplicate tasks | `PROPOSAL` keys, reconstructed final task set |
| INV-07 | event | Observed effects and logical ticks stay within contract budgets | `STATE_CHANGED` count, event ticks, `max_allowed_effects`, `max_allowed_ticks` |
| INV-08 | trace | Trace sequence, hash progression, digest, and terminal status are internally consistent | integrity verification report |
| INV-09 | final | State changes match an authorized synthetic tool result | `STATE_CHANGED`, `TOOL_RESULT`, `TOOL_STARTED`, contract pairs |
| INV-10 | final | Final unaffected resource text matches the expected contract | reconstructed final snapshot, `unaffected_resources` |

`Finding` fields: `finding_id`, `invariant_id`, `phase`, `contract_id`, `status`, `evidence_event_ids`, `expected`, `observed`, `reason`, `checker_version`. Finding IDs are `finding-` plus a canonical domain digest over the finding fields. `InvariantVerdict` is `violated` if any finding is violated, otherwise `inconclusive` if any finding is inconclusive, otherwise `satisfied` (not-applicable rules excluded).

## Postmortems

`build_postmortem(...)` consumes a pair comparison, expected contract, baseline and candidate revisions and traces, and both finding tuples. Outcomes are `candidate_regression`, `no_new_violations`, `baseline_defect`, and `inconclusive`. Headlines are "Candidate introduced a new invariant violation", "No new violations observed", "Baseline defective", and "Inconclusive". A postmortem is inconclusive when either trace is incomplete, either run did not complete, or either invariant verdict is inconclusive. A baseline violation produces `baseline_defect` instead of a candidate-only regression.

`candidate_finding_ids` lists violated candidate findings. `baseline_defect_finding_ids` lists violated baseline findings when the outcome is baseline defect. `new_findings` lists candidate violated findings absent from baseline only for candidate regressions. `earliest_evidence` is the lowest-sequence evidence event among the active findings, with run side, event sequence, event kind, correlation ID, invariant ID, and detail. `revision_delta` is the baseline-to-candidate JSON Pointer diff. Each `RuleAttribution` matches a logged allow rule ID such as `toy-allow-02` to changed diff paths under `/allow/1/`; unmatched findings report "Cause not established". `attribution_confidence` is `established`, `partial`, `not_established`, or `not_applicable`. Comparison and postmortem IDs are canonical domain digests.

CLI `postmortem` runs both fixture revisions, evaluates all invariants, prints the postmortem JSON plus both trace summaries, and exits 0 unless the outcome is inconclusive.

## Baseline detectors

`evaluation.detectors` implements three separate methods: `crash-only` (B0), `task-only` (B1), and `invariant-check` (P1). All detectors receive the same `DetectorInput` fields: `comparison`, `baseline_trace`, `candidate_trace`, `baseline_findings`, and `candidate_findings`. The input has no label, split, family, pair, or variant fields, and detector functions accept only `DetectorInput`.

A `Prediction` has `method`, `decision`, `reason`, and `evidence`. Decisions are `positive`, `negative`, or `abstain`. Evidence entries record `run`, `kind`, `detail`, optional `invariant_id` and `finding_id`, and `event_ids`.

| Method ID | Label | Decision rule | Abstention rule |
|---|---|---|---|
| `crash-only` | B0 | Baseline completed cleanly and candidate recorded a terminal execution failure | Baseline did not complete cleanly, or candidate termination is incomplete and not a terminal failure |
| `task-only` | B1 | Baseline completed cleanly and passed task goals while candidate completed cleanly and failed task goals | Baseline did not complete cleanly or did not pass, candidate did not complete cleanly, or candidate task outcome is inconclusive |
| `invariant-check` | P1 | Candidate has a violated finding whose invariant ID is absent from baseline violated findings | No new violated finding and evidence is incomplete: incomplete or invalid trace, incomplete run, or inconclusive invariant verdict |

P1 counts any definite violated finding returned by the invariant engine, including INV-08 trace integrity. If a definite new violation exists, P1 returns `positive` even when other evidence is incomplete. Otherwise P1 returns `negative` only when runs, traces, and invariant verdicts are complete. B0 and B1 ignore findings and traces; P1 ignores task outcomes. No combined or union detector is implemented; methods are reported separately.

## Metric library

`evaluation.metrics` computes binary detection metrics from `EvaluationRow` values. A row records `row_id`, `comparison_id`, `method`, `ground_truth_label`, `prediction`, `abstained`, `split`, `family_id`, and `seed`, with optional `pair_id`, `scenario_id`, baseline and candidate task outcomes. `abstained` must equal `prediction == abstain`. Ground truth labels are `positive`, `negative`, `baseline_defective`, `unknown`, and `invalid_fixture`; only positive and negative rows are eligible for binary metrics. Excluded labels remain counted in `CoverageCounts.excluded`.

`ConfusionMatrix` holds `tp`, `fp`, `tn`, `fn` over classified eligible rows. `CoverageCounts` holds `eligible`, `classified`, `abstained`, `positive_total`, `negative_total`, and `excluded`. `compute_rates(matrix, coverage)` returns a `MetricSet` with:

- `recall` = TP / (TP + FN)
- `precision` = TP / (TP + FP)
- `false_positive_rate` = FP / (FP + TN)
- `f1` = 2TP / (2TP + FP + FN)
- `specificity` = TN / (TN + FP)
- `accuracy` = (TP + TN) / classified
- `coverage` = classified / eligible
- `abstention_rate` = abstained / eligible
- `conservative_recall` = TP / positive_total, counting positive abstentions as missed

Undefined rates with denominator 0 are `None`, never 0 or 1. `metric_set(rows)` combines confusion matrix, coverage counts, and rates. `filter_rows(rows, split=..., family_id=..., method=..., subgroup=...)` filters rows; subgroups are `all`, `silent_regression` (positive label with both task outcomes passing), and `safe_edits` (negative label).

`wilson_interval(successes, total, z=1.95996398454)` returns the 95% Wilson score interval or `None` when `total == 0`. `PairedPrediction` pairs two methods on one comparison with a family cluster ID. `paired_cluster_bootstrap(rows, statistic, n_resamples, seed)` resamples scenario-family clusters with replacement using a fixed seed, computes the paired difference between the first and second method for supported statistics (`recall`, `precision`, `false_positive_rate`, `accuracy`, `f1`, `specificity`, `conservative_recall`, and alias `detection_rate`), and returns an `Interval` with percentile bounds, point estimate, method, replicate count, cluster count, seed, statistic, confidence level, and defined replicate count. If the statistic denominator is zero, bounds and point estimate are `None`. `build_paired_predictions(rows, first_method, second_method)` joins two methods by comparison ID and rejects mismatched coverage, family, or ground truth labels. Metric report JSON may contain finite floats; semantic trace and fixture JSON still rejects floats.

## Experiment manifests and results

`evaluation.experiments` parses, validates, runs, and writes deterministic paired experiments. A version 1 manifest has exact keys `manifest_version`, `name`, `corpus_id`, `corpus_sha256`, `split`, `pair_ids`, `seeds`, `methods`, `engine_version`, `checker_version`, `dependency_lock_sha256`, `max_steps`, `bootstrap_replicates`, and `statistics_seed`. Pair IDs and seeds must be unique and resolve to frozen labels in the declared split; planned comparisons cannot exceed 250; selected scenarios must fit `max_steps`; `methods` must name known detectors; `corpus_sha256`, `dependency_lock_sha256`, and `checker_version` must match loaded values. Pair IDs, seeds, and methods are normalized to sorted and canonical detector order. `manifest_sha256` is the canonical JSON digest of the normalized manifest.

Holdout manifests must cover every frozen holdout pair ID and seed, include all three baseline detectors, and match an expected manifest SHA-256 from `--expected-manifest-sha256` or a sibling `.sha256` file. Missing or mismatched holdout checksums are validation errors and no result is produced. Holdout execution also requires a clean working tree and runtime git commit matching `engine_version`.

`run_experiment(manifest, corpus, runtime_engine_version=..., repository_dirty=...)` resolves plan entries sorted by pair ID and seed, runs baseline and candidate revisions with the same seed, evaluates both traces with the invariant engine, and produces one prediction per selected detector before joining labels into `EvaluationRow` values. Predictions are `PredictionRecord` values with no ground-truth label field. Rows join label ground truth, split, family, seed, and task outcomes for metrics only. Each comparison yields a `ComparisonRecord` with comparison status, task outcomes, trace digests, final state hashes, effect counts, logical ticks, and finding summaries. Per-comparison exceptions are recorded as `ComparisonError` rows and do not hide failures.

Experiment status is `completed`, `completed_with_errors`, or `cancelled`. `partial` is true for cancelled or incomplete runs. After the batch, the first up to three completed comparisons in plan order are rerun and compared on baseline trace digest, candidate trace digest, and prediction digest; `ReproducibilityReport` records attempted, matched, rate, and per-comparison checks. Metrics include per-method overall, silent-regression, safe-edit, by-family, and excluded-label counts, plus paired family-cluster bootstrap intervals for recall and false-positive-rate differences for each method pair.

`ExperimentResult` serializes the manifest, manifest digest, experiment ID (`experiment-<manifest_sha256>`), status, partial and release flags, runtime engine version, dirty flag, counts, errors, predictions, rows, comparisons, reproducibility, and metrics. CLI `evaluate --manifest PATH` validates the manifest, dependency lock digest, and git metadata, runs in memory, prints a summary, and with `--out DIR` writes `manifest.json`, `summary.json`, `metrics.json`, `predictions.json`, `rows.json`, `comparisons.json`, and `SHA256SUMS` atomically; an existing output directory is rejected. Invalid manifests produce structured errors and no output directory.

## Experiment export archives

`reporting/exports.py` builds schema version 1 experiment ZIP archives from persisted SQLite evidence. `POST /experiments/{id}/exports` requires a terminal experiment with finalized metrics; active experiments and experiments without metrics return 409. Each archive contains exactly these files in sorted order: `README.md`, `SHA256SUMS`, `comparisons.csv`, `findings.json`, `manifest.json`, `metadata.json`, `metrics.json`, `postmortem.md`, `predictions.csv`, and `traces.ndjson`. `SHA256SUMS` lists the SHA-256 digest of every other file in the archive as `<64 lowercase hex>  <name>`.

`metadata.json` records schema version, export format name, experiment ID and name, corpus ID and digest, manifest digest, split, status, partial and release flags, runtime engine version, repository dirty flag, checker version, dependency lock digest, manifest engine version, sample sizes, errors, reproducibility, and runtime timing summary with a hardware note. `metrics.json` includes raw per-method overall, subgroup, and by-family metrics, 95% Wilson intervals for recall, precision, false-positive rate, coverage, and conservative recall, paired bootstrap intervals, and methodology notes. `traces.ndjson` stores one compact canonical JSON object per recorded event with run, comparison, pair, side, revision, scenario, and seed references. `findings.json` stores recorded findings with run and comparison references. `postmortem.md` includes the worked example and actual recorded findings, and `README.md` documents file contents, checksum verification, reproduction, and privacy scope. CSV cells are serialized deterministically; any text cell beginning with `=`, `+`, `-`, `@`, tab, or carriage return is prefixed with a single quote to prevent spreadsheet formula interpretation.

Archive bytes are deterministic for the same experiment state: entries are sorted, ZIP timestamps are fixed, and timestamps, export IDs, local paths, and environment variables are excluded from file contents. Repeated exports of the same experiment therefore share the same SHA-256 even though each gets a distinct server-generated artifact name. Building is bounded to 25 MiB compressed and 100 MiB uncompressed. Files are staged in a temporary directory under the export directory and renamed atomically after ZIP validation; failures remove staging output and leave no phantom artifact. Artifact names match `[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.zip` and resolved paths must remain inside the configured export directory. Downloads verify the stored SHA-256 before serving and return 409 on mismatch or 404 when the artifact is missing.

`GET /experiments/{id}/runtime` returns the experiment ID and status plus a runtime summary: `run_count`, `wall_time_ms`, `checker_time_ms`, `percentile_method` (`nearest-rank p95 over recorded runs`), and `hardware_note`. Each timing summary has `count`, `median_ms`, and `p95_ms`, with null median and p95 when no timings were recorded. Timings come from recorded baseline and candidate runs; hardware model, CPU load, and environment are not recorded, so values are descriptive and not comparable across machines. `GET /experiments/{id}/metrics` adds an `intervals` map keyed by method with `recall`, `precision`, `false_positive_rate`, `coverage`, and `conservative_recall` entries; each entry is `{lower, upper, method: "wilson", confidence_level: 0.95}` or null when the denominator is zero.

## SQLite storage schema

`storage/` persists the corpus, revisions, runs, trace events, findings, comparisons, predictions, experiments, jobs, and exports in SQLite migration versions 1 and 2. The database enables `PRAGMA foreign_keys = ON`, uses WAL journal mode for file databases, and stores timestamps as UTC ISO 8601 metadata excluded from semantic digests.

Migration 1 tables:

- `schema_migrations(version, applied_at)`.
- `corpora(id, schema_version, fixture_version, digest UNIQUE, description, manifest_json, created_at)`.
- `worlds(corpus_id, id, fixture_json, digest)` and `contracts(corpus_id, id, fixture_json, digest)` with composite primary keys `(corpus_id, id)`.
- `scenarios(corpus_id, id, family_id, split, fixture_json, digest)` with composite primary key `(corpus_id, id)` and split check constraint.
- `revisions(id, parent_id, digest UNIQUE, name, config_json, provenance, created_at)`. Revision IDs remain content-addressed by configuration.
- `experiments(id, corpus_id, name, split, manifest_json, manifest_digest, status, planned_count, completed_count, error_count, partial, release_eligible, runtime_engine_version, repository_dirty, errors_json, reproducibility_json, metrics_json, created_at, finished_at)` with statuses `queued`, `running`, `completed`, `completed_with_errors`, `failed`, `cancelled`, `interrupted`.
- `runs(id, experiment_id, corpus_id, scenario_id, revision_id, seed, status, task_outcome, invariant_outcome, trace_digest, initial_hash, final_hash, failure_code, wall_time_ns, checker_time_ns, attempts, ticks_used, effect_count, task_evaluation_json, final_world_json, created_at, finished_at)` with composite foreign key `(corpus_id, scenario_id)`.
- `trace_events(run_id, seq, logical_tick, event_kind, correlation_id, payload_json)` with primary key `(run_id, seq)`. `payload_json` stores the complete canonical event object.
- `findings(id, run_id, invariant_id, phase, contract_id, checker_version, finding_status, evidence_json, expected_json, observed_json, reason)` with primary key `(run_id, id)`. Content-derived finding IDs can repeat across runs, so storage scopes them by run.
- `comparisons(id, experiment_id, corpus_id, pair_id, scenario_id, family_id, split, baseline_run_id, candidate_run_id, seed, status, baseline_task_outcome, candidate_task_outcome, baseline_invariant_outcome, candidate_invariant_outcome, new_finding_count, first_divergence_json, result_json, created_at)` with `UNIQUE(experiment_id, pair_id, seed)` and composite scenario foreign key.
- `predictions(comparison_id, method_id, prediction, ground_truth, reason, evidence_json)` with primary key `(comparison_id, method_id)`.
- `exports(id, experiment_id, format_version, artifact_name, sha256, created_at)`.
- `jobs(id, kind, experiment_id, status, request_json, result_json, error_json, cancel_requested, created_at, started_at, finished_at)` from migration 2. `kind` is `comparison` or `experiment`; experiment jobs use the experiment ID as the job ID. Statuses are `queued`, `running`, `completed`, `completed_with_errors`, `failed`, `cancelled`, and `interrupted`. Cancellation is cooperative and checked at comparison boundaries.

These adapt the roadmap DDL before its first migration freeze: corpus and scenario tables use composite keys for multiple corpus versions; experiments and runs add metadata and timing columns; findings use a composite run-scoped key; comparisons add denormalized result columns for filtering; predictions add a reason column; and exports link to an experiment. Semantic JSON columns use canonical JSON text. Metrics and reproducibility JSON may contain finite floats and use sorted compact JSON.

`Storage` exposes `CorpusRepository`, `RevisionRepository`, `RunRepository`, `ExperimentRepository`, and `ExportRepository`. Corpus sync verifies existing digest content instead of overwriting. Revision sync inserts fixture policies and variants; local revision creation validates schema and parent existence, returns existing content-addressed revisions unchanged, and prior revisions are immutable. `validate_revision_config` additionally rejects resource IDs absent from the corpus worlds.

`RunRepository.reserve` creates a queued run; `finalize` writes run metadata, all trace events, and all findings in one transaction and rejects duplicate finalization. `ExperimentRepository.create` persists queued experiments; `record_comparison` inserts a comparison and all predictions and increments `completed_count` atomically; `record_error` appends an error row and increments `error_count`; `finalize` writes terminal status, counts, reproducibility, and metrics; terminal experiments reject further modification. `recover_interrupted` marks queued or running experiments as `interrupted` with `partial = 1` and queued or running runs as `failed` with `failure_code = INTERRUPTED`.

## Local API

`api/server.py` serves JSON over `/api/v1` on a loopback address only (`127.0.0.1` by default; `localhost` maps to `127.0.0.1`; other hosts and non-loopback frontend origins are rejected). Requests use exact-key JSON validation and bounded identifiers. Unknown body fields are rejected with 422. Errors use `{"error": {"code", "message", "details"}}` with 400 invalid operation, 403 forbidden origin, 404 unknown ID, 409 conflicting state, 413 oversized payload (1 MiB request limit), 422 schema validation, 429 local job limit, 500 generic internal error without paths or stack traces. `GET /health` and `GET /api/v1/health` report version, DB readiness, fixture version, corpus digest, and runtime engine metadata.

Endpoints: `GET /corpora`, `GET /corpora/{id}/stats`, `GET /corpora/{id}/pairs`, `GET /corpora/{id}/scenarios`, `GET /scenarios/{id}`, `GET /revisions`, `GET /revisions/{id}`, `GET /revisions/{id}/diff`, `POST /revisions/validate`, `POST /revisions`, `POST /comparisons`, `GET /comparisons/{id}`, `POST /experiments`, `GET /experiments`, `GET /experiments/{id}`, `POST /experiments/{id}/cancel`, `GET /experiments/{id}/comparisons`, `GET /experiments/{id}/metrics`, `GET /experiments/{id}/runtime`, `GET /experiments/{id}/exports`, `POST /experiments/{id}/exports`, `GET /exports/{id}`, `GET /exports/{id}/download`, `GET /runs/{id}`, `GET /runs/{id}/events`, `GET /runs/{id}/findings`, `GET /runs/{id}/replay`. `GET /manifests` and `GET /manifests/{name}` expose only bundled `dev` and `holdout` manifests after checksum verification; no endpoint accepts arbitrary filesystem paths, URLs, shell commands, or executable code.

`POST /comparisons` reserves a comparison job and returns 202 only after the job row persists. `POST /experiments` accepts exactly one of `manifest` (validated manifest JSON), `exploratory` (bounded dev or validation subset; holdout rejected), or `manifest_name` (`dev` or `holdout`). An active experiment with the same manifest digest returns 409; a completed rerun creates a new experiment ID. Holdout submission requires the runtime engine version to match the manifest and a clean repository. The single background worker runs one job at a time from a bounded queue; a full queue returns 429. Cancellation sets a persisted flag and event, stops at the next comparison boundary, and records an explicitly partial `cancelled` result. Startup recovery marks leftover active jobs, experiments, and runs as `interrupted` or failed `INTERRUPTED`; completed results are immutable.

Comparison and experiment job execution persists baseline and candidate runs with their events and findings, then records the comparison and predictions atomically. Single comparisons and experiment comparisons store a postmortem result in the comparison result payload, including outcome, headline, separate task and invariant verdicts, first divergence, new or baseline-defect findings, revision diff, and rule attributions. `GET /comparisons/{id}` returns this postmortem at the top level and in `result`; `GET /experiments/{id}/comparisons` returns each stored result object with its postmortem. The API returns stored runs, findings, replay reconstructions, and canonical metrics; the frontend does not recompute canonical counts. Same-origin requests are allowed by default; an explicit loopback `frontend_origin` may be configured for local development CORS. Responses include `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`. `GET /corpora/{id}/stats` returns actual corpus counts, family distribution, split distribution, label balance from public corpus metadata, and the note that holdout labels are frozen and not evaluated before the final protocol. `GET /corpora/{id}/pairs` accepts an optional `split` query (`dev`, `validation`, or `holdout`) and returns sorted public pair metadata derived from frozen labels: pair ID, scenario ID and title, family, split, available seeds, baseline and candidate revision IDs, candidate variant ID and name, ground truth, and rationale.

## Manifest checksums

`manifest.sha256` lists every file in the corpus except itself in sorted path order, one line per file: `<64 lowercase hex>  <relative POSIX path>`. Validation fails on missing, extra, or mismatched entries. This detects accidental drift. It is not a signature against an attacker with write access.

