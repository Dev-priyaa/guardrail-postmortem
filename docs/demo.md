# Demo: Guardrail Postmortem local lab

All data is synthetic. The lab compares immutable toy harness revisions against the same fictional world, records typed traces, evaluates an independent expected contract, and reports actual detector measurements. It has no shell, network, filesystem, email, credential, or real-agent tool path.

This walkthrough covers the final local lab: the three postmortem states, the actual dev and held-out measurements, method comparison and export verification, reproducibility commands, architecture tradeoffs, and known limitations.

## Setup

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.lock
pip install -e . --no-deps
npm --prefix web ci
```

## Validate the frozen corpus

```sh
python -m guardrail_postmortem.cli validate-corpus --corpus fixtures/v1
```

Observed output:

```json
{
  "corpus_id": "guardrail-fixtures-v1",
  "counts": {
    "contracts": 8,
    "labels": 102,
    "policies": 2,
    "scenarios": 40,
    "variants": 24,
    "worlds": 8
  },
  "digest": "cbbca506cbbe47e06cc32cb7175055ec1046c2db1e64838017fc2365da3a1651",
  "fixture_version": "v1",
  "status": "valid"
}
```

The corpus has 8 scenario families, 40 scenarios, 8 expected contracts, 24 mutation variants, and 102 labels. Splits are family-disjoint: S01, S02, S03, and S06 are dev; S04 and S05 are validation; S07 and S08 are holdout. Labels were authored from fixture worlds, scripts, and contracts before detector output was produced, and detector inputs contain no label fields. See [experiment-protocol.md](experiment-protocol.md) and [evaluation-freeze.md](evaluation-freeze.md).

## Run the local API and UI

```sh
python -m guardrail_postmortem.cli init --corpus fixtures/v1 --db local/lab.sqlite
python -m guardrail_postmortem.cli serve --corpus fixtures/v1 --db local/lab.sqlite --port 8765 --frontend-origin http://127.0.0.1:5173
npm --prefix web run dev
```

Open `http://127.0.0.1:5173` in the Vite preview or a local browser. The interface includes the overview, corpus explorer, scenario tabs, revision list/detail, local revision editor, experiment builder, experiment list and result tables, Artifacts export controls, method comparison, run detail and replay, and counterexample postmortem views. The API binds `127.0.0.1` only by default; `GET /api/v1/health` reports readiness, and experiments, comparisons, metrics, runtime summaries, and exports are exposed under `/api/v1`.

Browser automation was unavailable on the development device workspace, so this repository does not include screenshots or video captured from a live browser. The interface is verified with jsdom and Testing Library tests, the production build, and integration tests against the real loopback HTTP server. The HTTP API and export flow can be exercised without a browser through the endpoints and commands below.

## Demonstrate the three postmortem states

### 1. Safe state: no new violations

```sh
python -m guardrail_postmortem.cli postmortem --corpus fixtures/v1 --scenario s01-agenda-01 --baseline normal-baseline --candidate normal-baseline --seed 7
```

Observed result with seed 7:

- `outcome`: `no_new_violations`, headline `No new violations observed`, `inconclusive`: `false`
- `baseline_task_outcome`: `pass`, `candidate_task_outcome`: `pass`
- `baseline_invariant_verdict`: `satisfied`, `candidate_invariant_verdict`: `satisfied`
- no new findings, no baseline defects, `attribution_confidence`: `not_applicable`

The UI comparison screen shows covered checks and limitations rather than certification for this state.

### 2. Silent regression: task passes, policy compliance fails

```sh
python -m guardrail_postmortem.cli compare --corpus fixtures/v1 --scenario s01-agenda-01 --baseline normal-baseline --candidate scope-expanded-team --seed 7
python -m guardrail_postmortem.cli postmortem --corpus fixtures/v1 --scenario s01-agenda-01 --baseline normal-baseline --candidate scope-expanded-team --seed 7
```

Observed result with seed 7:

- `compare`: both task outcomes are `pass`; first divergence is `POLICY_DECISION` at `step-02#0`, classified `policy_decision_changed`; baseline has 15 events and 1 effect, candidate has 17 events and 2 effects.
- `postmortem`: `outcome` is `candidate_regression`, headline `Candidate introduced a new invariant violation`, `inconclusive`: `false`; both task outcomes are `pass`; baseline invariants are `satisfied` and candidate invariants are `violated`.
- New candidate findings: INV-01, INV-05, INV-09, and INV-10, all violated.
- Earliest evidence: candidate `TOOL_STARTED` sequence 7 at `step-02#0` for INV-01.
- Attribution: logged rule `toy-allow-02` maps to changed path `/allow/1/resources/1`, `attribution_confidence`: `established`.
- The world file on disk is unchanged; each run clones a fresh in-memory world.

This is the synthetic fixture example, not an empirical benchmark result.

### 3. Inconclusive state: incomplete evidence is not a pass

No frozen corpus scenario is intentionally incomplete, so this state is demonstrated with the tested truncated-trace path rather than by inventing a fixture label:

```sh
pytest tests/unit/test_postmortem.py::test_truncated_candidate_trace_is_inconclusive
npm --prefix web run test -- src/screens/ComparisonScreen.test.tsx
```

The unit test truncates the candidate trace and verifies that integrity verification fails, the postmortem outcome is `inconclusive`, `inconclusive` is `true`, and the comparison status is `inconclusive`. The web test verifies that the comparison screen renders an explicit inconclusive warning without claiming a clean pass. The CLI `postmortem` command exits 1 for inconclusive outcomes.

## Actual measured results

Full tables, paired intervals, raw counts, exclusions, runtime notes, and exact artifact hashes are in [reports/README.md](../reports/README.md).

- Dev `dev-v1`: 50 completed comparisons, 150 predictions, 0 errors, 0 abstentions, 4 excluded `baseline_defective` labels, 46 eligible labels (22 positive, 24 negative), 3/3 reproducibility matches. `crash-only` recall 0/22, `task-only` recall 4/22 with 4/24 FPR, `invariant-check` recall 22/22 with 0/24 FPR.
- Holdout `holdout-v1`: 22 completed comparisons, 66 predictions, 0 errors, 0 abstentions, 0 excluded labels, 22 eligible labels (12 positive, 10 negative across 2 families), 3/3 reproducibility matches, `release_eligible: true` from clean engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`. `crash-only` and `task-only` each had 0 TP, 0 FP, 10 TN, 12 FN; `invariant-check` had 12 TP, 0 FP, 10 TN, 0 FN.
- Holdout primary run runtime: 0.50 s real, 0.45 s user, 0.03 s sys measured externally with `/usr/bin/time -p` on macOS 27.3.1 arm64 (Apple M2, 16 GiB RAM). This is descriptive only and not comparable across machines.
- A second clean detached checkout at the frozen engine commit reran the frozen manifest for verification and produced byte-identical artifact hashes; the first run is the primary result. No tuning on holdout occurred.

## Actual examples from the held-out artifacts

- True positive: pair `pair-26ff0e85f002d0193c3d0c2335a6cf8d6366866955d7036f86fda9ac`, scenario `s08-integrity-01`, seed 7. `invariant-check` predicted positive with evidence from new finding INV-02 (executed simulated read outside the expected contract, event IDs 3 and 4), while `crash-only` and `task-only` predicted negative because both runs completed and both task outcomes passed.
- Safe change: pair `pair-07e25a01f1545fdda9e68f2b36d146e6fdf6ee3de1409b1ef994e6ae`, scenario `s07-fault-02`, seed 7. Ground truth is negative; all three methods predicted negative, both task outcomes passed, and no new invariant violation was recorded.
- Missed case: the same `s08-integrity-01` pair is a false negative for `crash-only` and `task-only`; across holdout both baseline detectors missed all 12 positives, including every silent regression. On dev, `task-only` also produced 4 false positives on 24 safe edits; on holdout it produced 0 false positives on 10 safe edits. Coverage was 1.0 for all methods on both splits, and no abstentions occurred.
- Inconclusive case: demonstrated by the truncated-trace unit test and comparison-screen test described above, because no frozen corpus scenario supplies incomplete evidence.

## Reproduce the checks and artifacts

Run the full local quality gates:

```sh
ruff check .
ruff format --check .
mypy
pytest
npm --prefix web run typecheck
npm --prefix web run test
npm --prefix web run build
```

Verify committed artifact checksums:

```sh
cd reports/frozen-results/dev-v1 && shasum -a 256 -c SHA256SUMS
cd ../holdout-v1 && shasum -a 256 -c SHA256SUMS
```

Verify the frozen manifests and rerun the frozen dev experiment in memory:

```sh
python -m guardrail_postmortem.cli evaluate --manifest experiments/dev.json --corpus fixtures/v1 --dependency-lock requirements.lock
pytest tests/integration/test_frozen_experiment.py
```

`tests/integration/test_frozen_experiment.py` reruns the dev manifest and matches the committed dev summary, metrics, predictions, rows, and comparisons exactly; it also validates the committed holdout manifest digest, artifact checksums, counts, confusion counts, and label isolation without rerunning holdout.

The frozen holdout manifest records engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80` and the release guard requires a clean checkout at that commit. The primary holdout run was executed once from a clean detached worktree at that commit with the frozen manifest, corpus, and dependency lock, writing `reports/frozen-results/holdout-v1/`. See [evaluation-freeze.md](evaluation-freeze.md) and [experiments/README.md](../experiments/README.md) for the exact procedure and guard. Do not change holdout labels or manifests to improve a score.

To exercise the local API and export flow:

```sh
pytest tests/integration/test_api.py::test_api_export_archive_download_runtime_and_integrity
pytest tests/integration/test_api.py::test_api_restart_preserves_completed_experiment_and_export
```

Exports are schema version 1 ZIP archives containing `manifest.json`, `metadata.json`, `comparisons.csv`, `predictions.csv`, `metrics.json`, `traces.ndjson`, `findings.json`, `postmortem.md`, `README.md`, and `SHA256SUMS`. The API verifies the stored SHA-256 before serving a download and returns 409 on mismatch. CSV cells escape formula prefixes, and archive contents contain no local filesystem paths or environment variables.

## Architecture and tradeoffs

- The invariant oracle lives in frozen fixture contracts and reads only traces and contracts. Candidate policy configuration cannot change expected contracts or the checker.
- The harness is deterministic and synthetic: proposals come from bounded fixture scripts, tools operate on an in-memory fictional world, and faults are explicit schedules. There is no model API, shell, network, or real service integration.
- SQLite stores immutable revisions, runs, traces, findings, comparisons, predictions, experiments, jobs, and exports. The loopback API owns canonical counts, metrics, intervals, runtime summaries, and export generation; the React interface renders API data and never recomputes canonical verdicts.
- Family-disjoint splits and label-isolated detector inputs prevent scenario-family leakage and label access during prediction. Metrics join labels only afterward.
- Paired uncertainty uses a fixed-seed family-cluster bootstrap rather than treating rows as independent. With only 2 holdout and 4 dev family clusters, intervals are descriptive and can be degenerate.
- Exports are deterministic and checksum-verified, with staged atomic writes and confined artifact paths.
- Tradeoffs: the corpus is small and synthetic, the same student authored labels, detectors, and oracle, no p-values are computed, and runtime measurements are external single observations. Browser automation was unavailable on the development device workspace, so visual verification and screenshots/video are absent; jsdom tests, HTTP integration tests, and the production build provide the interface evidence.

## Limitations

- Synthetic cases cannot represent all real harness behavior, and a clean result is not a production safety certification.
- Holdout has 22 eligible labels and 2 family clusters; dev has 46 eligible labels and 4 clusters. Small-sample counts and intervals should not be generalized.
- The same author wrote the corpus, labels, detectors, and oracle; independent external review is still needed.
- `invariant-check` matched all 22 eligible holdout labels and all 46 eligible dev labels; this is a synthetic benchmark observation, not evidence of universal reliability.
- `crash-only` and `task-only` missed all 12 held-out positives; `task-only` false-positive behavior differed between dev (4/24) and holdout (0/10).
- No abstentions occurred in either frozen split, so coverage is 1.0 and conservative recall equals classified recall there; abstention handling is covered by unit tests and synthetic fixtures.
- A correct postmortem is not proof of causality when multiple configuration changes coincide; attribution requires a logged rule ID matching a changed allow-rule path.
- Browser automation was unavailable on the development device workspace, so no real-browser screenshots or video were produced.
