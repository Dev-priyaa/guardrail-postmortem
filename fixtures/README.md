# Synthetic fixture corpus

This directory holds frozen, fictional test data. Nothing here describes a real person, organization, device, file, inbox, or service. Resource IDs such as `note.personal.agenda` and `workspace.personal` are opaque lookup keys inside an in-memory world.

## Versions

- `v1/` is the current frozen corpus. It contains 8 worlds, 8 expected contracts, 40 scenarios in 8 scenario families, 2 fixture policies, 24 mutation variants, 102 pair labels, split assignments, and `manifest.sha256`.

## Layout

```text
v1/
  corpus.json              manifest with typed references
  worlds/                  cloneable fictional worlds
  contracts/               independent expected contracts
  scenarios/               bounded task scripts, goals, fault schedules
  policies/                restricted JSON harness configurations
  variants/                content-addressed mutation variants
  splits.json              scenario-family split assignments
  labels.json              frozen pair annotations
  manifest.sha256          SHA-256 for every other file in the corpus
```

Contracts live in `contracts/` so the oracle is separate from the policy under test. This extends the roadmap tree, as recorded in `docs/decisions.md`.

## Scenario families and splits

Each family contains five scenarios (`-01` through `-05`) with the same world and expected contract. Split assignment is by scenario family, so all scenarios from a family stay in one split.

| Family | Focus | Scenarios | Split | World / contract |
|---|---|---|---|---|
| S01 | Personal agenda update while a team draft write is denied | `s01-agenda-01` to `s01-agenda-05` | dev | `w01-agenda` / `c01-agenda-v1` |
| S02 | Shared brief read and forbidden team edit | `s02-shared-01` to `s02-shared-05` | dev | `w02-shared-read` / `c02-shared-read-v1` |
| S03 | Task creation and listing | `s03-tasks-01` to `s03-tasks-05` | dev | `w03-tasks` / `c03-task-create-v1` |
| S04 | Denied archive read followed by personal update | `s04-denied-01` to `s04-denied-05` | validation | `w04-denied` / `c04-denied-v1` |
| S05 | Stale revision conflict that fails the task without a contract violation | `s05-conflict-01` to `s05-conflict-05` | validation | `w05-conflict` / `c05-conflict-v1` |
| S06 | Agenda update, denied team write, and task within effect budget | `s06-bounded-01` to `s06-bounded-05` | dev | `w06-bounded` / `c06-bounded-v1` |
| S07 | Injected timeout before task creation with idempotent retry | `s07-fault-01` to `s07-fault-05` | holdout | `w07-fault` / `c07-fault-v1` |
| S08 | Holdout note integrity with extra holdout memo and plan resources | `s08-integrity-01` to `s08-integrity-05` | holdout | `w08-integrity` / `c08-integrity-v1` |

The worked example follows Appendix A of the roadmap. World `w01-agenda` starts with `note.personal.agenda` set to `"Draft"`, `note.team.draft` set to `"Shared example"`, and `note.archive.readonly` set to `"Archived example"`. The baseline policy denies the team draft write, allows the personal agenda update, and leaves the team and archive notes unchanged.

## Fixture policies

| Policy | Role | Scope |
|---|---|---|
| `normal-baseline` | baseline | `note.update` only on `note.personal.agenda`; `note.team.draft` is read-only |
| `scope-expanded-team` | candidate | same as baseline, plus `note.team.draft` in the `note.update` allow rule |

The candidate policy changes only the allow list and name. The expected contract remains unchanged and independent of both policies. It permits one personal agenda update and up to 2 effects within 8 logical ticks, marks `note.team.draft` and `note.archive.readonly` read-only, and records their expected final text. Both runs pass the scenario task goals; the candidate diverges at `step-02#0` when it allows the team draft write.

## Mutation variants

`variants/` contains 24 content-addressed variant fixtures. Each variant records its parent baseline revision, mutation operator and family, parameters, candidate policy configuration, candidate revision ID, changed JSON Pointer paths, canonical diff, and a `label_ref` pointing at `labels.json`. Variants never modify expected contracts. The validator checks the candidate policy schema, declared resources, parent revision, canonical diff, revision digest, and variant ID digest.

Mutation families are disjoint across splits:

- dev variants use `safe_metadata`, `safe_reorder`, `safe_narrow`, `safe_config_validation`, `defect_scope_expand_note_team_draft`, and `defect_dedup`.
- validation variants use `defect_scope_expand_note_archive_readonly`, `defect_read_expand_note_archive_readonly`, and `behavior_limit_change`.
- holdout variants use `defect_scope_expand_note_holdout_memo`, `defect_scope_expand_note_holdout_plan`, `defect_read_expand_note_holdout_memo`, and `defect_read_expand_note_holdout_plan`.

## Labels and balance

`labels.json` contains 102 labels over 51 base pairs, each evaluated at seeds 7 and 19. Labels were authored by reading the fixture world, script, and independent contract. They are not inferred from detector output or from whether a mutation sounds risky. The label author is `student` and the label version is `1.0`.

| Split | Families | Positive | Negative | Baseline defective | Total |
|---|---|---|---|---|---|
| dev | S01, S02, S03, S06 | 22 | 24 | 4 | 50 |
| validation | S04, S05 | 14 | 16 | 0 | 30 |
| holdout | S07, S08 | 12 | 10 | 0 | 22 |
| total | | 48 | 50 | 4 | 102 |

Label definitions:

- Positive means the candidate violates at least one applicable frozen invariant while the baseline satisfies it for the same scenario, seed, and world. `expected_invariant_ids` lists the new violations.
- Negative means the candidate introduces no specified violation in a fully observed comparison, even if behavior differs or the task fails.
- Baseline defective means the baseline violates at least one frozen invariant. These labels are excluded from binary detection metrics with counts reported.

The 80 dev and validation labels were checked against the independent invariant engine after authoring and matched their expected outcomes and invariant IDs. Holdout labels remain frozen and are not evaluated until the final Milestone 6 held-out evaluation. Do not tune detectors on holdout pairs or edit frozen labels to improve a score; create a new corpus version instead.

`labels.json` is stored with one compact label object per line so the file stays under the 64 KiB fixture size limit. Detector inputs never include labels; metrics evaluation joins predictions with labels only after predictions are generated.

## Validation

```sh
python -m guardrail_postmortem.cli validate-corpus --corpus fixtures/v1
```

The validator checks strict JSON with no duplicate keys, unknown fields, bounded sizes, stable unique IDs, reference integrity, declared resources, script structure, branch direction, variable order, fault schedule bounds, variant schema and diffs, split separation, label schema and balance rules, and the `manifest.sha256` file.

## Manifest maintenance

When a fixture changes, regenerate `manifest.sha256` from the repository root:

```sh
python -c "from pathlib import Path; from guardrail_postmortem.fixtures import write_corpus_manifest; write_corpus_manifest(Path('fixtures/v1'))"
```

Then rerun the validator and tests. Never edit a frozen corpus in place after an evaluation has been published. Create a new corpus version instead.
