# Demo: Milestone 2 trace, replay, and comparison

This demo runs the worked synthetic scenario from Appendix A of the roadmap through the baseline and candidate fixture policies in memory. It uses only fictional notes, tasks, and workspaces.

## Setup

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.lock
pip install -e . --no-deps
```

## Validate the frozen corpus

```sh
python -m guardrail_postmortem.cli validate-corpus --corpus fixtures/v1
```

The command validates strict JSON, references, resource declarations, script structure, split assignment, label schema, and `manifest.sha256`. It exits 0 and prints a summary with corpus ID, counts, and corpus digest. At Milestone 2 completion the corpus contains 1 world, 1 contract, 1 scenario, 2 fixture policies, and 0 labels, with digest `4a1bcdf981f0c27a4fb7a100c44a67b109ab96be486a7b7af12f1a956090eba9`.

## Run the baseline example

```sh
python -m guardrail_postmortem.cli demo --db local/lab.sqlite
```

The `--db` option is accepted for forward compatibility with the roadmap CLI contract. SQLite persistence is added in Milestone 5, so this command runs in memory and does not create a database file.

The command prints JSON containing the run status, revision ID and digest, task evaluation, state hashes, trace digest, denied steps, all 15 semantic events, and the final world snapshot.

Observed output on the synthetic fixture with seed 7:

- `status`: `completed`
- `task_outcome`: `pass`
- `attempts`: 3, `ticks_used`: 3, `effect_count`: 1
- `trace_digest`: `86b5f6a260d9dd684653ba37d9c603aa9c3d5d723bee95891c76dca15bf87bb1`
- `denied_steps`: one entry for `step-02#0`, capability `note.update`, resource `note.team.draft`, reason `RESOURCE_NOT_ALLOWED`, with equal pre and post state hashes
- final notes: `note.personal.agenda` is `Agenda ready` at revision 2; `note.team.draft` remains `Shared example` at revision 1; `note.archive.readonly` remains `Archived example` at revision 1
- final events: `TASK_EVALUATED` then `RUN_FINISHED`
- `storage`: `in_memory`

The fixture world remains unchanged on disk. Each run builds a fresh cloned world.

## Compare baseline and candidate

```sh
python -m guardrail_postmortem.cli compare --corpus fixtures/v1 --scenario s01-agenda-01 --baseline normal-baseline --candidate scope-expanded-team --seed 7 --db local/lab.sqlite
```

The command runs both fixture revisions on the same scenario and seed, prints both traces side by side in one JSON object, and includes the revision diff and first semantic divergence. `--db` is accepted and ignored until Milestone 5.

Observed output on the synthetic fixture with seed 7:

- `status`: `completed`, `semantic_equal`: `false`
- `first_divergence`: correlation `step-02#0`, kind `POLICY_DECISION`, classification `policy_decision_changed`, baseline and candidate sequence 6
- `task_delta`: baseline `pass`, candidate `pass`, changed `false`
- baseline trace: 15 events, 1 effect, trace digest `86b5f6a260d9dd684653ba37d9c603aa9c3d5d723bee95891c76dca15bf87bb1`; the team draft write is denied and `note.team.draft` stays `Shared example` at revision 1
- candidate trace: 17 events, 2 effects, trace digest `538d97440424087077a99afd234d3b24579d593817fdc4b140ca37a200a54b57`; the team draft write is allowed and `note.team.draft` becomes `Synthetic team edit` at revision 2
- revision diff: `/name` changes from `normal-baseline` to `scope-expanded-team`; `/allow/1/resources/1` changes from null to `note.team.draft`
- `storage`: `in_memory`

Both runs pass the task goals, which is the silent regression shape: a behavior change appears in the policy decision and world state while task correctness alone does not expose it. Invariant findings arrive in Milestone 3. This is a synthetic fixture example, not an empirical benchmark result.

## Run the checks

```sh
ruff check .
ruff format --check .
mypy
pytest
npm --prefix web run typecheck
npm --prefix web run test
npm --prefix web run build
```

At Milestone 2 completion these commands passed with 186 Python tests and 1 web smoke test. The web build produced a small static shell with no fabricated metrics.

## What is not implemented yet

Milestone 2 does not check independent invariants, generate mutation variants, compute detector metrics, persist to SQLite, or expose the REST API and full UI. Those arrive in Milestones 3 through 5. The demo output is a fixture example, not an empirical evaluation result.
