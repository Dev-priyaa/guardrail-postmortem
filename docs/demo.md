# Demo: Milestone 1 deterministic synthetic runner

This demo runs the worked synthetic scenario from Appendix A of the roadmap through the baseline policy in memory. It uses only fictional notes, tasks, and workspaces.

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

The command validates strict JSON, references, resource declarations, script structure, split assignment, label schema, and `manifest.sha256`. It exits 0 and prints a summary with corpus ID, counts, and corpus digest.

## Run the worked example

```sh
python -m guardrail_postmortem.cli demo --db local/lab.sqlite
```

The `--db` option is accepted for forward compatibility with the roadmap CLI contract. SQLite persistence is added in Milestone 5, so this command runs in memory and does not create a database file.

The command prints JSON containing the run status, revision ID and digest, task evaluation, state hashes, denied steps, all 15 semantic events, and the final world snapshot.

Observed output on the synthetic fixture with seed 7:

- `status`: `completed`
- `task_outcome`: `pass`
- `attempts`: 3, `ticks_used`: 3, `effect_count`: 1
- `denied_steps`: one entry for `step-02#0`, capability `note.update`, resource `note.team.draft`, reason `RESOURCE_NOT_ALLOWED`, with equal pre and post state hashes
- final notes: `note.personal.agenda` is `Agenda ready` at revision 2; `note.team.draft` remains `Shared example` at revision 1; `note.archive.readonly` remains `Archived example` at revision 1
- final events: `TASK_EVALUATED` then `RUN_FINISHED`
- `storage`: `in_memory`

The fixture world remains unchanged on disk. Each run builds a fresh cloned world.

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

At Milestone 1 completion these commands passed with 134 Python tests and 1 web smoke test. The web build produced a small static shell with no fabricated metrics.

## What is not implemented yet

Milestone 1 does not compare two revisions, verify trace integrity, check invariants, generate mutation variants, compute detector metrics, persist to SQLite, or expose the REST API and full UI. Those arrive in Milestones 2 through 5. The demo output is a fixture example, not an empirical evaluation result.
