# Evaluation freeze record

Status: frozen on 2027-01-01 before the single planned held-out evaluation.

Post-freeze execution: the primary held-out result was generated on 2027-01-01 from a clean detached checkout of engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80` and is recorded in `reports/README.md` and `reports/frozen-results/holdout-v1/`. The frozen inputs, dev sign-off, and run rules below were not changed.

This record freezes the evaluation inputs, code reference, methodology, and known limitations. The holdout split had not been evaluated at freeze time. No tuning or manifest selection based on holdout results is permitted.

## Frozen inputs and code

| Item | Value |
|---|---|
| Pre-freeze repository commit | `4822b88db338f9be8c3511a73b88330ddc1df31c` |
| Evaluation engine commit | `3cc2d2c31bddbb468dc6218e64d39052d8412b80` |
| Corpus | `guardrail-fixtures-v1` (`fixtures/v1`) |
| Corpus digest | `cbbca506cbbe47e06cc32cb7175055ec1046c2db1e64838017fc2365da3a1651` |
| Checker version | `1.0` |
| Dependency lock | `requirements.lock` SHA-256 `a16668dffb39adf4a049c603766bf77e28794a0f60897cbb176fb7f707d428c8` |
| Dev manifest canonical SHA-256 | `8d773c85365bd355c135feb8f866de214a54ecee84df88029ff6496b641da0df` |
| Dev manifest file SHA-256 | `87d75007a66be83605f364df90fa3b2daca36b91d9a248172dd9aaefb63c4004` |
| Holdout manifest canonical SHA-256 | `d347f2ae8b1f6e1bf740fdac1659ca9a7d23b6732e4fa286ee9e48d458748470` |
| Holdout manifest file SHA-256 | `32f830f2e7cfdfa5c8d667dc74ff007d3a198fe85cc5b0dad7e3bb35c96b6580` |
| Dev artifacts | `reports/frozen-results/dev-v1/` (six JSON files plus `SHA256SUMS`) |
| Holdout status at freeze | Not evaluated; no held-out result exists |

Both frozen manifests record the evaluation engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`. Later Milestone 5 and T6.1 changes added SQLite persistence, the loopback API, the local UI, export archives, timing instrumentation, tests, styles, and documentation. They did not change detector rules, invariant rules, metric definitions, manifest validation, corpus fixtures, or label content. `tests/integration/test_frozen_experiment.py` reruns the frozen dev manifest on the current tree and matches the committed dev summary, metrics, predictions, rows, and comparisons exactly.

The holdout manifest and its sibling `experiments/holdout.sha256` are unchanged from the Milestone 4 freeze commit `09d223d798936e31df92c46782b62e14019d3d68`. The canonical digest matches the sibling checksum file and the pre-freeze value `d347f2ae8b1f6e1bf740fdac1659ca9a7d23b6732e4fa286ee9e48d458748470`.

## Dev measurements sign-off

The frozen dev experiment completed 50 of 50 planned comparisons (25 dev pair IDs at seeds 7 and 19) with 0 errors, 150 raw predictions, 150 joined rows, 0 abstentions, 4 excluded `baseline_defective` labels, and 3 of 3 reproducibility rerun matches. Eligible labels were 46: 22 positive and 24 negative across 4 scenario families.

| Method | TP | FP | TN | FN | Recall | Precision | FPR | Coverage |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `crash-only` | 0 | 0 | 24 | 22 | 0/22 = 0.0 | N/A (0/0) | 0/24 = 0.0 | 46/46 = 1.0 |
| `task-only` | 4 | 4 | 20 | 18 | 4/22 = 0.1818 | 4/8 = 0.5 | 4/24 = 0.1667 | 46/46 = 1.0 |
| `invariant-check` | 22 | 0 | 24 | 0 | 22/22 = 1.0 | 22/22 = 1.0 | 0/24 = 0.0 | 46/46 = 1.0 |

Full subgroup, paired-interval, and artifact-hash details are in `reports/README.md` and `reports/frozen-results/dev-v1/`.

Known limitations signed off before holdout evaluation:

- Synthetic corpus authored by the same student who wrote the detectors and oracle; not a production safety certification.
- Four dev family clusters make cluster-bootstrap intervals descriptive and unstable; no p-values are computed.
- Four dev `baseline_defective` labels are excluded from binary metrics and counted separately.
- Dev has zero abstentions, so dev coverage is 1.0 and conservative recall equals classified recall; holdout may differ.
- The perfect dev score for `invariant-check` is a development observation only and must not be assumed to generalize.
- Holdout contains only 22 labels and 2 scenario families; any observed counts remain small and synthetic.

## Pre-freeze verification

Run on 2027-01-01 before holdout evaluation:

```text
ruff check .   All checks passed!
ruff format --check .   passed
mypy           Success: no issues found in 36 source files
pytest         293 passed
web typecheck  passed
web test       44 passed (13 files)
web build      passed
```

Additional checks:

```text
python -m guardrail_postmortem.cli validate-corpus --corpus fixtures/v1
  status: valid, fixture_version: v1, corpus digest cbbca506...a1651
pytest tests/integration/test_frozen_experiment.py
  2 passed (dev rerun matches frozen artifacts; holdout manifest checksum valid and not evaluated)
```

## Planned holdout run rules

The frozen holdout manifest's `engine_version` is `3cc2d2c31bddbb468dc6218e64d39052d8412b80`, and the release guard requires a clean working tree whose commit equals that value. The primary held-out evaluation will therefore run once from a clean detached worktree at `3cc2d2c31bddbb468dc6218e64d39052d8412b80`, using the frozen holdout manifest and checksum from this repository, the frozen corpus, and `requirements.lock`, writing artifacts to `reports/frozen-results/holdout-v1/`.

No changes to the corpus, labels, contracts, detectors, invariant rules, metric definitions, manifests, or holdout selection will be made based on held-out results. All observed counts, abstentions, exclusions, errors, reproducibility results, and limitations will be reported, including unfavorable results.
