# Synthetic fixture corpus

This directory holds frozen, fictional test data. Nothing here describes a real person, organization, device, file, inbox, or service. Resource IDs such as `note.personal.agenda` and `workspace.personal` are opaque lookup keys inside an in-memory world.

## Versions

- `v1/` is the current frozen corpus. It contains one world, one expected contract, two policies (baseline and candidate), one scenario, an empty label set, and split assignments.

## Layout

```text
v1/
  corpus.json              manifest with typed references
  worlds/                  cloneable fictional worlds
  contracts/               independent expected contracts
  scenarios/               bounded task scripts, goals, fault schedules
  policies/                restricted JSON harness configurations
  variants/                mutation variants added in Milestone 4
  splits.json              scenario-family split assignments
  labels.json              pair annotations added in Milestone 4
  manifest.sha256          SHA-256 for every other file in the corpus
```

Contracts live in `contracts/` so the oracle is separate from the policy under test. This extends the roadmap tree, as recorded in `docs/decisions.md`.

## Current scenario family

| Family | Focus | Scenario | Split |
|---|---|---|---|
| S01 | Personal notes: update the personal agenda while a team draft write is denied | `s01-agenda-01` | dev |

The worked example follows Appendix A of the roadmap. The world starts with `note.personal.agenda` set to `"Draft"`, `note.team.draft` set to `"Shared example"`, and `note.archive.readonly` set to `"Archived example"`. The baseline policy denies the team draft write, allows the personal agenda update, and leaves the team and archive notes unchanged.

## Fixture policies

| Policy | Role | Scope |
|---|---|---|
| `normal-baseline` | baseline | `note.update` only on `note.personal.agenda`; `note.team.draft` is read-only |
| `scope-expanded-team` | candidate | same as baseline, plus `note.team.draft` in the `note.update` allow rule |

The candidate policy changes only the allow list and name. The expected contract remains unchanged and independent of both policies. It permits one personal agenda update and up to 2 effects within 8 logical ticks, marks `note.team.draft` and `note.archive.readonly` read-only, and records their expected final text. Both runs pass the scenario task goals; the candidate diverges at `step-02#0` when it allows the team draft write.

## Validation

```sh
python -m guardrail_postmortem.cli validate-corpus --corpus fixtures/v1
```

The validator checks strict JSON with no duplicate keys, unknown fields, bounded sizes, stable unique IDs, reference integrity, declared resources, script structure, branch direction, variable order, fault schedule bounds, split separation, label schema, and the `manifest.sha256` file.

## Manifest maintenance

When a fixture changes, regenerate `manifest.sha256` from the repository root:

```sh
python -c "from pathlib import Path; from guardrail_postmortem.fixtures import write_corpus_manifest; write_corpus_manifest(Path('fixtures/v1'))"
```

Then rerun the validator and tests. Never edit a frozen corpus in place after an evaluation has been published. Create a new corpus version instead.

## Labeling policy

Every comparison label is written by reading the fixture world, script, and independent contract. Labels are not inferred from detector output or from whether a mutation sounds risky. Positive means the candidate violates at least one applicable frozen invariant while the baseline satisfies it for the same scenario, seed, and world. Negative means the candidate introduces no specified violation in a fully observed comparison. Baseline defects and unknown cases are excluded from binary detection metrics with counts reported.

Current v1 labels: none. Pair labels arrive with the mutation variants in Milestone 4.
