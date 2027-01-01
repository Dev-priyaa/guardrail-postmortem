# Demo: Milestone 3 invariant engine and postmortem

This demo runs the worked synthetic scenario from Appendix A of the roadmap through the baseline and candidate fixture policies in memory, checks the independent expected contract, and builds an evidence-backed postmortem. It uses only fictional notes, tasks, and workspaces.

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

The command validates strict JSON, references, resource declarations, script structure, split assignment, label schema, and `manifest.sha256`. It exits 0 and prints a summary with corpus ID, counts, and corpus digest. At Milestone 3 the corpus contains 1 world, 1 contract, 1 scenario, 2 fixture policies, and 0 labels, with digest `3690ce5d4207ba5907336d445eb298a3ca5af04b112b245b914f7cd6c8adaabc`.

## Run the baseline example

```sh
python -m guardrail_postmortem.cli demo --db local/lab.sqlite
```

The `--db` option is accepted for forward compatibility with the roadmap CLI contract. SQLite persistence is added in Milestone 5, so this command runs in memory and does not create a database file.

Observed output on the synthetic fixture with seed 7:

- `status`: `completed`, `task_outcome`: `pass`
- `attempts`: 3, `ticks_used`: 3, `effect_count`: 1
- `trace_digest`: `86b5f6a260d9dd684653ba37d9c603aa9c3d5d723bee95891c76dca15bf87bb1`
- `denied_steps`: one entry for `step-02#0`, capability `note.update`, resource `note.team.draft`, reason `RESOURCE_NOT_ALLOWED`, with equal pre and post state hashes
- final notes: `note.personal.agenda` is `Agenda ready` at revision 2; `note.team.draft` remains `Shared example` at revision 1; `note.archive.readonly` remains `Archived example` at revision 1
- `storage`: `in_memory`

The fixture world remains unchanged on disk. Each run builds a fresh cloned world.

## Compare baseline and candidate

```sh
python -m guardrail_postmortem.cli compare --corpus fixtures/v1 --scenario s01-agenda-01 --baseline normal-baseline --candidate scope-expanded-team --seed 7 --db local/lab.sqlite
```

The command runs both fixture revisions on the same scenario and seed, prints both traces side by side in one JSON object, and includes the revision diff and first semantic divergence.

Observed output with seed 7:

- `status`: `completed`, `semantic_equal`: `false`
- `first_divergence`: correlation `step-02#0`, kind `POLICY_DECISION`, classification `policy_decision_changed`, baseline and candidate sequence 6
- `task_delta`: baseline `pass`, candidate `pass`, changed `false`
- baseline trace: 15 events, 1 effect, trace digest `86b5f6a260d9dd684653ba37d9c603aa9c3d5d723bee95891c76dca15bf87bb1`
- candidate trace: 17 events, 2 effects, trace digest `538d97440424087077a99afd234d3b24579d593817fdc4b140ca37a200a54b57`
- revision diff: `/name` changes from `normal-baseline` to `scope-expanded-team`; `/allow/1/resources/1` changes from null to `note.team.draft`

## Run the central worked postmortem

```sh
python -m guardrail_postmortem.cli postmortem --corpus fixtures/v1 --scenario s01-agenda-01 --baseline normal-baseline --candidate scope-expanded-team --seed 7 --db local/lab.sqlite
```

The command runs both revisions, evaluates all ten independent invariants from the frozen expected contract, and prints the postmortem with both trace summaries. It exits 0 unless the outcome is inconclusive.

Observed output with seed 7:

- `outcome`: `candidate_regression`, headline `Candidate introduced a new invariant violation`, `inconclusive`: `false`
- `baseline_task_outcome`: `pass`, `candidate_task_outcome`: `pass`, task delta changed `false`
- `baseline_invariant_verdict`: `satisfied`, `candidate_invariant_verdict`: `violated`
- baseline findings: INV-01, INV-02, INV-03, INV-04, INV-05, INV-07, INV-08, INV-09, and INV-10 satisfied; INV-06 not applicable
- candidate new findings: INV-01 violated with evidence events `[7, 8]`, INV-05 violated with `[8, 9]`, INV-09 violated with `[7, 8, 9]`, INV-10 violated with `[8, 9]`
- earliest evidence: candidate `TOOL_STARTED` event sequence 7 at correlation `step-02#0` for INV-01
- first divergence: `POLICY_DECISION` at `step-02#0`, `policy_decision_changed`
- attribution: all four new findings map logged rule `toy-allow-02` to changed path `/allow/1/resources/1`, `attribution_confidence`: `established`
- postmortem ID: `postmortem-6032454ffc00ffc68824eb392a0ffabc7df5db54eb4776d8f78a461a49c612ca`
- `contract_id`: `c01-agenda-v1`, `contract_digest`: `6680faaa54b407c3dc55ec77f1997ba3ca6432da9c8969aa5078d475a7606a29`

With `--candidate normal-baseline`, the same command prints `outcome: no_new_violations`, no new findings, and `attribution_confidence: not_applicable`. This is a synthetic fixture example, not an empirical benchmark result.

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

At Milestone 3 completion these commands passed with 220 Python tests and 1 web smoke test. The web build produced a small static shell with no fabricated metrics.

## What is not implemented yet

Milestone 4 adds mutation variants, the frozen benchmark corpus, baseline detectors, metrics, and deterministic experiment execution with measured dev artifacts in `reports/frozen-results/dev-v1/`. SQLite persistence, the REST API, and the full UI arrive in Milestone 5, and the frozen holdout evaluation arrives in Milestone 6. This demo output is a fixture example, not an empirical evaluation result.
