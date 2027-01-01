# Decision log

Each entry records a choice that affects the implementation contract.

## ADR-001: Deterministic script runner instead of an LLM proposer

Status: accepted (Milestone 0).

The MVP harness executes fixture-defined structured proposals. This isolates the effect of a policy configuration change from model generation variance. Scripts allow four step kinds: propose, branch, set_var, and finish. Branches move forward only, repeats are bounded, and variables are extracted from typed tool payloads through explicit paths. A later model adapter, if any, must be opt-in, isolated, and recorded separately.

## ADR-002: Canonical JSON rejects floating-point values

Status: accepted (Milestone 0).

Semantic data uses null, booleans, integers, strings, arrays, and string-keyed objects only. `canonical_json` rejects floats, including finite values, along with non-string keys and non-JSON types. Wall-clock timings live in separate metadata fields. This avoids cross-platform formatting differences in semantic hashes.

## ADR-003: Revision digest covers the full validated policy configuration

Status: accepted (Milestone 0).

A revision digest is `SHA-256(domain separator + canonical policy config)`. The configuration includes schema version, name, default decision, allow rules, limits, and execution flags. Object key order does not change the digest. List order and metadata names do, because they are part of the exact stored configuration. Revision IDs are `rev-` plus the full digest. Parent ID and provenance are stored outside the content digest.

## ADR-004: Default decision must be deny

Status: accepted (Milestone 0).

Schema version 1 accepts only `"default_decision": "deny"`. A policy that needs another capability must add an explicit allow rule. This keeps the toy validator conservative and makes missing capabilities produce a named denial reason.

## ADR-005: Contracts live in `fixtures/v1/contracts/`

Status: accepted (Milestone 0, implemented in T0.3).

The roadmap fixture tree lists worlds, scenarios, policies, variants, labels, and splits. Expected contracts need their own immutable files and digests, so the corpus adds a `contracts/` directory referenced from `corpus.json`. The corpus validator checks that scenario contract references resolve and that the contract targets the same world.

## ADR-006: Engine modules use frozen dataclasses; boundaries validate raw JSON

Status: accepted (Milestone 0).

Internal engine types are frozen dataclasses and `StrEnum` values. Raw JSON from fixtures or HTTP is validated explicitly at the boundary before constructing domain objects. This keeps the engine standard-library-first and side-effect free. The API layer will add Pydantic request and response models in Milestone 5.

## ADR-007: CLI `--db` is accepted but unused in Milestone 1

Status: accepted (Milestone 0, revisited in Milestone 5).

The roadmap CLI contract includes `demo --db local/lab.sqlite`. SQLite persistence is scheduled for Milestone 5. Milestone 1 accepts the option so the documented command shape works, runs the simulation in memory, and states in the README and CLI help that storage is not yet wired. No database file is created or implied.

## ADR-008: Fault schedule targets scenario step numbers

Status: accepted (Milestone 1).

A fault entry identifies a 1-based scenario step index that must point to a propose step, plus an optional zero-based repeat index. Faults are resolved into a sorted list and stored in `RUN_STARTED`. `apply_before_effect=true` suppresses the tool call and keeps state unchanged. `apply_before_effect=false` lets the tool effect happen and then reports the injected code, which lets tests exercise effects that are later reported as errors. Only `INJECTED_TIMEOUT` consumes an extra logical tick. No fault sleeps or calls a real service.

## ADR-009: Logical tick and effect count semantics

Status: accepted (Milestone 1).

Every proposal advances the logical clock by 1 before policy evaluation. A timeout adds 1 tick. Logical tick budgets deny a proposal when the current tick exceeds `max_logical_ticks`, and attempt budgets deny when `attempts_so_far >= max_attempts`. Effect count is the number of `STATE_CHANGED` events, not changed fields or proposals. Reads, denials, conflicts, duplicate idempotent results, and failed calls add no effect. This keeps budget denominators stable for INV-07.

## ADR-010: HarnessRunner receives a world mapping

Status: accepted (Milestone 1).

`HarnessRunner.run(scenario, revision, seed)` matches the roadmap signature. Because a scenario stores `world_id` rather than the full world object, the runner constructor receives a mapping of world IDs to validated `WorldFixture` values. It clones the selected fixture into a fresh `SyntheticWorld` for every run. The CLI passes the loaded corpus worlds.

## ADR-011: Trace digest excludes metadata; divergence excludes revision identity and rule IDs

Status: accepted (Milestone 2).

`TraceBundle.semantic_digest` covers the initial and final state hashes and normalized event dicts. Bundle metadata such as wall-clock timestamps is excluded from the semantic digest and included in `raw_digest()`. Pair comparison uses a per-kind semantic whitelist that excludes `policy_digest`, `revision_id`, `rule_id`, and raw sequence numbers. Different revisions with identical behavior therefore compare equal. Rule IDs remain on events for later attribution when a rule change is logged.

## ADR-012: RevisionRepository is in-memory for Milestone 2

Status: accepted (Milestone 2, revisited in Milestone 5).

`RevisionRepository` is content addressed, validates configs and parent references, deduplicates identical content, and never mutates stored revisions. It lives in memory until the SQLite repositories arrive in Milestone 5. `create` accepts either a raw config dict or an already validated `PolicyConfig`, validates again, and uses provenance `local` by default.

## ADR-013: Fixture candidate policy and CLI compare output

Status: accepted (Milestone 2).

The frozen v1 corpus includes candidate policy `scope-expanded-team` alongside `normal-baseline` so the CLI compare demo and later invariant work use immutable fixture revisions. The candidate widens `note.update` to `note.team.draft` only. Expected contract files remain unchanged. The `compare` command runs both fixture revisions in memory, exits 0 for completed comparisons even when a divergence is found, and exits 1 for inconclusive comparisons or errors. It prints comparison metadata, revision diff, and both trace summaries as JSON. `--db` remains accepted and unused until Milestone 5.

## ADR-014: Expected contracts declare logical tick budgets

Status: accepted (Milestone 3).

INV-07 checks both resource-effect and logical tick budgets from the immutable expected contract. The contract schema therefore adds required `max_allowed_ticks`, an integer from 1 to 100. The v1 contract sets it to 8, matching the scenario tick goal and remaining independent of the candidate policy's own limits. The contract digest covers the new field. Candidate revision edits cannot change the contract digest.

## ADR-015: Postmortem outcome rules and conservative attribution

Status: accepted (Milestone 3).

Postmortems require complete comparison and trace evidence, a completed run on both sides, and non-inconclusive invariant verdicts before reporting a regression or safe result. Baseline violations produce `baseline_defect`, not a candidate-only regression. Candidate violations of invariant IDs already violated by the baseline do not become new findings. Rule attribution requires both a logged allow rule ID from a related policy decision and a changed revision diff path under that rule's `/allow/<index>/` prefix. Unmatched findings report "Cause not established" even when the revision diff shows other changes. Earliest evidence is chosen by event sequence, invariant ID, and finding ID.

## ADR-016: Frozen v1 benchmark corpus uses family and mutation-family splits

Status: accepted (Milestone 4).

The frozen v1 corpus contains 8 worlds, 8 expected contracts, 40 scenarios across 8 scenario families, 2 fixture policies, 24 mutation variants, and 102 labels over 51 base pairs at seeds 7 and 19. Scenario families stay wholly within one split: dev uses S01, S02, S03, and S06; validation uses S04 and S05; holdout uses S07 and S08. Mutation families are also disjoint across splits: dev covers safe metadata, reorder, narrow, config validation, team draft scope expansion, and dedup removal; validation covers archive readonly read and write expansion plus limit changes; holdout covers holdout memo and plan read and write expansion.

Labels were authored by reading fixture worlds, scripts, and independent contracts, with author `student` and version `1.0`. They are not inferred from detector output. The 80 dev and validation labels were checked against the independent invariant engine after authoring and matched expected outcomes and invariant IDs. The 22 holdout labels remain frozen and are not evaluated until the final Milestone 6 held-out evaluation. Label file storage uses one compact label object per line so `labels.json` stays under the 64 KiB fixture limit. Detector inputs will not include labels; metrics evaluation joins predictions with labels only after predictions are generated.

## ADR-017: Baseline detectors use isolated inputs and explicit abstentions

Status: accepted (Milestone 4).

`evaluation.detectors` implements B0 `crash-only`, B1 `task-only`, and P1 `invariant-check` as separate deterministic detectors. Every detector receives only a `DetectorInput` with the pair comparison, both traces, and both invariant finding tuples. The dataclass has no label, split, family, pair, or variant fields, so ground truth is not accessible through detector input. Metrics code will join predictions with labels only after predictions are produced.

B0 uses run termination records only. It abstains when baseline did not complete cleanly or when candidate termination is incomplete and not a terminal error. B1 uses task outcomes only. It abstains when baseline did not complete cleanly or did not pass, when candidate did not complete cleanly, or when candidate task outcome is inconclusive. P1 uses violated findings and trace/run completeness. It predicts positive for a violated candidate invariant absent from baseline violated findings, even when other evidence is incomplete; otherwise it abstains on incomplete evidence and predicts negative only when complete. P1 counts any definite violated finding, including INV-08 trace integrity. No union detector is implemented so each baseline is reported separately.

## ADR-018: Metric denominators and family-cluster uncertainty

Status: accepted (Milestone 4).

Binary metrics use only eligible positive and negative labels. Baseline-defective, unknown, and invalid-fixture labels are excluded and counted separately. Confusion counts include classified rows only; abstentions are tracked in coverage counts. Undefined rates return `None` instead of 0 or 1, so display layers can render N/A with denominator 0. Conservative recall uses all eligible positive labels as its denominator, counting positive abstentions as missed. Silent-regression rows require a positive label and passing baseline and candidate task outcomes. Safe-edit rows are negative labels.

Wilson intervals use z=1.95996398454 and return `None` for zero total. Paired method comparisons use a cluster bootstrap over scenario families, not rows, with a fixed caller-supplied seed and 2.5/97.5 percentile bounds using linear interpolation. The interval records cluster count, requested and defined replicate counts, seed, and statistic so small family counts and undefined resamples are visible. No McNemar p-values are computed. Metric report JSON may contain finite floats; canonical semantic JSON remains float-free.

## ADR-019: Deterministic experiment runner and frozen holdout guard

Status: accepted (Milestone 4).

Experiment manifests are versioned JSON with exact keys, normalized sorted pair IDs and seeds, canonical detector order, corpus digest, dependency lock digest, checker version, and git commit. The runner resolves the plan deterministically, validates that every plan key has a frozen label in the declared split, caps batches at 250 comparisons, and records per-comparison errors instead of hiding them. Cancellation is checked between comparisons and produces a `cancelled` result with a partial flag; partial results cannot be mistaken for complete evidence.

Detector input never contains labels. The runner builds `PredictionRecord` values from detector output before joining label fields into `EvaluationRow` values for metrics. Raw predictions and joined rows are separate artifacts. Reproducibility reruns the first up to three completed plan entries and compares trace and prediction digests. Paired uncertainty uses family-cluster bootstrap for recall and false-positive-rate differences between method pairs.

Holdout manifests require all frozen holdout pair IDs, seeds, and all three detectors, plus an expected manifest SHA-256. Holdout execution additionally requires a clean repository and runtime git commit matching the manifest engine version; otherwise validation fails before any comparison runs. Dev and validation experiments may run with a mismatched or dirty tree but are flagged `release_eligible: false`.

Artifacts are written through a temporary sibling directory and renamed only after all JSON files and `SHA256SUMS` are complete. Existing output directories are rejected so frozen evidence is not overwritten.

## ADR-020: SQLite migration 1 adaptations and atomic finalization

Status: accepted (Milestone 5).

Migration 1 adapts the roadmap DDL before freezing it: worlds, contracts, and scenarios use composite `(corpus_id, id)` keys so multiple corpus versions cannot collide; runs and comparisons carry `corpus_id` and `scenario_id` for composite foreign keys; experiments add name, split, partial, release, runtime, error, reproducibility, and metrics columns; runs add task evaluation, final world, attempts, ticks, and effect count; findings use `(run_id, id)` because content-derived finding IDs can repeat across runs; comparisons add family, split, outcomes, finding count, and divergence columns for filtering; predictions add a reason column; and exports link to experiments.

One SQLite connection is guarded by a reentrant lock, and every write uses `BEGIN IMMEDIATE` through a transaction context manager so run finalization (run row, events, findings) and comparison recording (comparison, predictions, progress count) each commit or roll back together. Injected SQLite errors roll back all changes in the transaction. Startup recovery marks leftover queued or running experiments as interrupted with partial results and leftover runs as failed with failure code INTERRUPTED; completed results are immutable. JSON columns holding semantic data use canonical JSON; metrics and reproducibility JSON may contain finite floats.

## ADR-021: Standard-library loopback API and persisted single-worker jobs

Status: accepted (Milestone 5).

The local API uses the Python standard library HTTP server and explicit typed request validation rather than adding FastAPI, Pydantic, and Uvicorn. This keeps the offline lab zero-runtime-dependency, avoids changing the frozen dependency lock for Milestone 5, and still enforces exact-key JSON schemas, bounded identifiers, status mapping, and loopback-only binding. A later adapter could replace the transport without changing the validation and storage boundaries.

Migration 2 adds a `jobs` table for persisted comparison and experiment job state. Experiment jobs use the experiment ID as the job ID. Requests return 202 only after the experiment or comparison job reservation commits. A single background thread processes one job at a time from a bounded queue (16 by default); a full queue returns 429. Cancellation persists a flag and signals the worker, which checks at comparison boundaries and finalizes a `cancelled` experiment with `partial=true`; it never kills a thread holding a database transaction. Startup marks leftover queued or running jobs, experiments, and runs as interrupted or failed with `INTERRUPTED`.

`POST /experiments` rejects an active duplicate manifest digest with 409 while allowing a completed experiment to be rerun under a new ID. Exploratory requests are limited to dev or validation and construct a manifest with the runtime engine version; holdout requests retain the clean-tree and matching-engine release guard. Bundled manifest endpoints expose only `dev` and `holdout` after checksum verification. The API binds loopback only, allows same-origin or explicitly configured loopback frontend origins, and returns generic errors without local paths or stack traces.

## ADR-022: Hash-routed React interface with API-owned canonical data

Status: accepted (Milestone 5).

The browser interface uses hash routing (`#/overview`, `#/corpus`, `#/revisions`, and later experiment and evidence routes) so query state such as corpus filters, sort order, and return links survives reloads without server-side routes. `App` owns the persistent shell, health status, skip link, and focus-on-route-change behavior; screens fetch data through a typed `ApiClient` and render loading, empty, error, and partial states explicitly. No screen fabricates metrics or treats an unavailable API as an empty successful dataset.

Corpus and revision screens render server-provided digests, counts, validation results, and diffs. The revision editor builds structured policy fields plus a schema-limited JSON view, validates against `POST /revisions/validate`, previews JSON Pointer changes locally, and enables save only when the current draft is validated; save calls `POST /revisions` and navigates to the immutable stored revision. Fixture content is read-only in the interface. The API exposes `GET /corpora/{id}/stats` so dataset counts and label balance come from the loaded corpus metadata rather than frontend guesses.

UI tests run under Vitest with jsdom and Testing Library, pinned as dev dependencies (`jsdom 29.1.1`, `@testing-library/react 16.3.3`, `@testing-library/user-event 14.6.15`, `@testing-library/jest-dom 8.0.0`). They cover filter combinations, reset and return links, accessible tabs with arrow-key navigation, not-found states, validation errors, stale-validation save blocking, and shell focus management.

## ADR-023: Experiment builder modes and API-backed result tables

Status: accepted (Milestone 5).

The New Experiment screen offers single comparison, exploratory batch, and frozen evaluation modes. Single comparison preloads the worked-example scenario and fixture revisions and posts exact scenario, revision, and seed IDs. Exploratory batches fetch public pair metadata from `GET /corpora/{id}/pairs` for the selected dev or validation split, let the user select pair IDs, seeds, and methods, and show a bounded planned-comparison count before submission. Frozen evaluation reads bundled manifests through the checksum-verified API, renders their locked fields read-only, and disables execution when the API reports the holdout release guard is unmet. The builder disables duplicate submission while a request is pending and navigates only after the API returns a persisted experiment ID.

The experiment list and detail screens render persisted API data only. Active experiments poll once per second and stop on a terminal status or unmount; cancellation sends the API cancel request and displays the requested state until the experiment finalizes. Summary cards use stored counts and metrics, partial or error states show explicit warnings instead of an all-green banner, and filters and sorting operate on the stored comparison rows without recomputing canonical metrics. The Artifacts tab remains a labeled placeholder until export generation is implemented in T5.6.

## ADR-024: Read-only replay inspection and API-backed counterexample views

Status: accepted (Milestone 5).

Run detail loads the stored run and recorded replay through read-only `GET /runs/{id}` and `GET /runs/{id}/replay` endpoints. The interface never re-executes the harness, policy engine, or synthetic tool registry. Integrity verification and rerun replay buttons refresh those read-only representations, and corrupted or incomplete traces show an explicit integrity warning instead of reconstructed snapshots. Event details display stored pre and post state hashes, expected and observed finding values, structured state diffs, and payload JSON; previous/next, jump to first finding, evidence links, and ArrowUp/ArrowDown timeline navigation provide keyboard drilldown.

The counterexample postmortem screen aligns baseline and candidate events by correlation ID, event kind, and occurrence index, preserving raw sequence numbers on each side. It displays the stored outcome, separate task and invariant verdicts, revision diff, first divergence with exact capability and resource, finding cards with definitions and state consequences, and rule attribution from the API. Baseline-defect and inconclusive outcomes are rendered without claiming candidate causation or a clean pass. Safe or no-new-violation comparisons show covered checks and limitations rather than certification. Evidence summary preview and clipboard copy are generated from displayed API data, and the export action links to the experiment Artifacts tab while standalone comparisons keep the action disabled with an explanation until exports are wired.

Experiment comparison jobs now include the same postmortem payload in their stored comparison result, so drilling into an experiment comparison shows attribution and full finding evidence consistently with standalone worked-example comparisons.

## ADR-025: API-owned comparison views and reproducible experiment exports

Status: accepted (Milestone 5).

The Method Comparison screen renders stored API metrics only. `GET /experiments/{id}/metrics` returns selected subgroup metrics plus 95% Wilson intervals for recall, precision, false-positive rate, coverage, and conservative recall, with null intervals for zero denominators; paired family-cluster bootstrap intervals remain on the full experiment rows and are labeled as not recomputed for subgroups. The screen shows denominators, raw confusion counts, coverage and abstention counts, exclusions, runtime median and nearest-rank p95 with an explicit hardware-not-recorded note, false-positive and false-negative drilldown with evidence JSON and comparison links, discordant cases, and limits. Coverage differences above five percentage points produce a caution notice instead of a leaderboard-style comparison. The interface never recomputes canonical counts and renders loading, empty, not-found, error, partial, and subgroup states explicitly.

Experiment exports are deterministic schema version 1 ZIP archives generated by `reporting/exports.py`. The exact file set is `README.md`, `SHA256SUMS`, `comparisons.csv`, `findings.json`, `manifest.json`, `metadata.json`, `metrics.json`, `postmortem.md`, `predictions.csv`, and `traces.ndjson`. Archive bytes are deterministic for the same experiment state because entries are sorted and ZIP timestamps are fixed; export IDs and timestamps appear only in the server-generated artifact name and database record. CSV cells prefix leading formula characters with a single quote. Archives contain no local filesystem paths or environment variables and are bounded to 25 MiB compressed and 100 MiB uncompressed. Content is staged in a temporary directory and renamed atomically after ZIP validation, and artifact names are pattern-checked and resolved to the export directory before use. Download verifies the stored SHA-256 and returns 409 on mismatch. The Artifacts tab lists exports, creates new archives, shows pending, error, empty, and ready states, and appends a row only after the API returns a stored export, so failed creation never fabricates a file. Active experiments and experiments without finalized metrics disable creation with an explanation.

## ADR-026: Freeze evaluation inputs and run holdout from the manifest engine commit

Status: accepted (Milestone 6).

The evaluation freeze is recorded in `docs/evaluation-freeze.md` before any held-out run. Both frozen manifests record engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`, so the holdout release guard requires a clean checkout at that commit. Later Milestone 5 and T6.1 work added persistence, API, UI, exports, timing instrumentation, tests, styles, and documentation without changing detector, invariant, metric, or manifest semantics; the frozen dev rerun test confirms identical dev artifacts on the current tree. The primary holdout run will therefore execute once from a clean detached worktree at the frozen engine commit using the frozen holdout manifest and checksum, corpus, and dependency lock. The holdout manifest and checksum remain unchanged, no tuning on holdout is allowed, and all observed counts and limitations must be reported.
