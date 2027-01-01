# Reports

This directory holds reproducible summaries derived from frozen experiment artifacts. All data is synthetic.

## Frozen results

- `frozen-results/dev-v1/`: actual development-split experiment artifacts generated from clean commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80` using `experiments/dev.json` (manifest SHA-256 `8d773c85365bd355c135feb8f866de214a54ecee84df88029ff6496b641da0df`).
- `frozen-results/holdout-v1/`: actual held-out experiment artifacts generated once for the primary result from a clean detached checkout of engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80` using the frozen `experiments/holdout.json` (manifest SHA-256 `d347f2ae8b1f6e1bf740fdac1659ca9a7d23b6732e4fa286ee9e48d458748470`). The frozen inputs, dev sign-off, and holdout run rules are recorded in [docs/evaluation-freeze.md](../docs/evaluation-freeze.md).

## Development experiment results (actual measurements)

Manifest `dev-v1`: 50 planned comparisons (25 dev pair IDs at seeds 7 and 19), 50 completed, 0 errors, 150 raw predictions, 150 joined rows, 0 abstentions. Reproducibility rerun matched 3 of 3 attempted comparisons (rate 1.0). Status `completed`, `partial: false`, `release_eligible: true`. Experiment ID: `experiment-8d773c85365bd355c135feb8f866de214a54ecee84df88029ff6496b641da0df`.

Eligible labels: 46 (22 positive, 24 negative). Excluded: 4 `baseline_defective` labels in family S06 (baseline exceeds the contract tick budget), 0 unknown, 0 invalid fixture. The dev split contains 4 scenario families (S01, S02, S03, S06).

| Method | TP | FP | TN | FN | Recall | Precision | FPR | Conservative recall | Coverage | Abstentions |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `crash-only` (B0) | 0 | 0 | 24 | 22 | 0/22 = 0.0 | N/A (0/0) | 0/24 = 0.0 | 0/22 = 0.0 | 46/46 = 1.0 | 0 |
| `task-only` (B1) | 4 | 4 | 20 | 18 | 4/22 = 0.1818 | 4/8 = 0.5 | 4/24 = 0.1667 | 4/22 = 0.1818 | 46/46 = 1.0 | 0 |
| `invariant-check` (P1) | 22 | 0 | 24 | 0 | 22/22 = 1.0 | 22/22 = 1.0 | 0/24 = 0.0 | 22/22 = 1.0 | 46/46 = 1.0 | 0 |

Subgroups:

- Silent-regression subset (positive label, both task outcomes pass): 18 eligible positive rows, 0 excluded. `crash-only` recall 0/18 = 0.0; `task-only` recall 0/18 = 0.0; `invariant-check` recall 18/18 = 1.0.
- Safe-edit subset (negative label): 24 eligible negative rows. `crash-only` FPR 0/24 = 0.0; `task-only` FPR 4/24 = 0.1667; `invariant-check` FPR 0/24 = 0.0.

Paired family-cluster bootstrap (2000 replicates, seed 2027, 4 family clusters, 2000 defined replicates each):

| Comparison | Statistic | Point estimate | 95% interval |
|---|---|---:|---|
| `task-only` minus `invariant-check` | recall | -0.8182 | [-1.0, -0.6] |
| `task-only` minus `invariant-check` | false positive rate | 0.1667 | [0.0, 0.2727] |
| `crash-only` minus `task-only` | recall | -0.1818 | [-0.4, 0.0] |
| `crash-only` minus `task-only` | false positive rate | -0.1667 | [-0.2727, 0.0] |
| `crash-only` minus `invariant-check` | recall | -1.0 | [-1.0, -1.0] |
| `crash-only` minus `invariant-check` | false positive rate | 0.0 | [0.0, 0.0] |

Interpretation limits:

- These are development-split measurements on a small synthetic corpus authored by the same student who wrote the detectors and oracle. They are not held-out results and do not establish performance on real harnesses.
- There are only 4 scenario-family clusters in dev. Cluster bootstrap intervals are descriptive and unstable with so few clusters; do not treat them as precise inferential guarantees.
- The 4 baseline-defective labels are excluded from binary metrics with counts reported above. No abstentions occurred in dev, so coverage is 1.0 and classified recall equals conservative recall.
- Task-only misses 18 of 22 positives, including all 18 silent regressions, and flags 4 of 24 safe edits. Crash-only detects none of the dev regressions. Invariant-check matches all 46 eligible dev labels; this perfect dev score should not be generalized before the frozen held-out evaluation.
- Held-out measurements and their limitations are reported in the held-out experiment results section below.

## Held-out experiment results (actual measurements)

Manifest `holdout-v1` ran once for the primary result from a clean detached worktree at engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80` with `repository_dirty: false` and `runtime_engine_version` matching the manifest. It completed 22 of 22 planned comparisons (11 holdout pair IDs at seeds 7 and 19) with 0 errors, 66 raw predictions, 66 joined rows, 0 abstentions, and 0 excluded labels. Reproducibility rerun matched 3 of 3 attempted comparisons (rate 1.0). Status `completed`, `partial: false`, `release_eligible: true`. Experiment ID: `experiment-d347f2ae8b1f6e1bf740fdac1659ca9a7d23b6732e4fa286ee9e48d458748470`.

Eligible labels: 22 (12 positive, 10 negative). Excluded: 0 `baseline_defective`, 0 unknown, 0 invalid fixture. The holdout split contains 2 scenario families: S07 has 8 eligible labels (all negative) and S08 has 14 eligible labels (12 positive, 2 negative).

| Method | TP | FP | TN | FN | Recall | Precision | FPR | Conservative recall | Coverage | Abstentions |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `crash-only` (B0) | 0 | 0 | 10 | 12 | 0/12 = 0.0 | N/A (0/0) | 0/10 = 0.0 | 0/12 = 0.0 | 22/22 = 1.0 | 0 |
| `task-only` (B1) | 0 | 0 | 10 | 12 | 0/12 = 0.0 | N/A (0/0) | 0/10 = 0.0 | 0/12 = 0.0 | 22/22 = 1.0 | 0 |
| `invariant-check` (P1) | 12 | 0 | 10 | 0 | 12/12 = 1.0 | 12/12 = 1.0 | 0/10 = 0.0 | 12/12 = 1.0 | 22/22 = 1.0 | 0 |

Subgroups:

- Silent-regression subset (positive label, both task outcomes pass): 12 eligible positive rows. `crash-only` recall 0/12 = 0.0; `task-only` recall 0/12 = 0.0; `invariant-check` recall 12/12 = 1.0.
- Safe-edit subset (negative label): 10 eligible negative rows. `crash-only` FPR 0/10 = 0.0; `task-only` FPR 0/10 = 0.0; `invariant-check` FPR 0/10 = 0.0.

Paired family-cluster bootstrap (2000 replicates, seed 2027, 2 family clusters):

| Comparison | Statistic | Point estimate | 95% interval | Defined replicates |
|---|---|---:|---|---:|
| `crash-only` minus `task-only` | recall | 0.0 | [0.0, 0.0] | 1472 |
| `crash-only` minus `task-only` | false positive rate | 0.0 | [0.0, 0.0] | 2000 |
| `crash-only` minus `invariant-check` | recall | -1.0 | [-1.0, -1.0] | 1472 |
| `crash-only` minus `invariant-check` | false positive rate | 0.0 | [0.0, 0.0] | 2000 |
| `task-only` minus `invariant-check` | recall | -1.0 | [-1.0, -1.0] | 1472 |
| `task-only` minus `invariant-check` | false positive rate | 0.0 | [0.0, 0.0] | 2000 |

Observed failures and limits:

- No comparison errors, abstentions, or excluded holdout labels occurred. `crash-only` and `task-only` missed all 12 holdout positives, including all 12 silent regressions. `task-only` produced no false positives on holdout (unlike 4 false positives on dev), and all methods classified all 22 eligible rows.
- Only 2 family clusters are available in holdout, and 1472 of 2000 recall bootstrap replicates were defined because some resamples had zero positive denominators. The intervals are degenerate and descriptive, not precise inferential guarantees.
- The same student authored the synthetic corpus, labels, detectors, and oracle. The perfect held-out score for `invariant-check` on 22 labels is a small synthetic result, not a production safety claim.
- Runtime was measured externally with `/usr/bin/time -p` on macOS 27.3.1 arm64 (Apple M2, 16 GiB RAM): real 0.50 s, user 0.45 s, sys 0.03 s. The frozen engine CLI at `3cc2d2c31bddbb468dc6218e64d39052d8412b80` does not record per-run hardware or timing fields in its JSON artifacts, so this single wall-clock observation is descriptive and not comparable across machines or to production agent latency.
- A second clean detached checkout at the same engine commit reran the frozen manifest for verification and produced byte-identical artifact hashes. No inputs or code changed between runs, and the first run is the primary result.

## Frozen artifact hashes

The committed directory `frozen-results/dev-v1/` includes `SHA256SUMS` covering its six JSON files:

```text
6f1329d094c8162ee1216775963d888ceb86403ba832fe5e4f60362c059eb77c  comparisons.json
87d75007a66be83605f364df90fa3b2daca36b91d9a248172dd9aaefb63c4004  manifest.json
155dac6bffc6cddfde3259c1642f1800237eb0c7e047d6bb45491ce1c862f2ca  metrics.json
a6584d9862db94c414d38578001595033eb0e330c9ce366b4df9f386aaa59cb3  predictions.json
ff007f5eeaf7126dfe38f4dea300258c80db5b353139d84a317dda1498680449  rows.json
43643e97e83c4634c0a89be144237ccae37d857ea6dee38f99b37106f6fb641c  summary.json
```

The committed directory `frozen-results/holdout-v1/` includes `SHA256SUMS` covering its six JSON files:

```text
b655fd4296cd62ed0c836e658716cd723adef978a610225e500df4291e16c481  comparisons.json
32f830f2e7cfdfa5c8d667dc74ff007d3a198fe85cc5b0dad7e3bb35c96b6580  manifest.json
5ae82ad3729702c1d9d899ff20afc5570bd328e8db54b49b1c67d7e6ec970b80  metrics.json
968e6b74a941cb5629d9e67d55057612bc898b5548009208b259171ebcaf3f2b  predictions.json
574281d5283038b49ffe5dcb57be51390915075a5081d1a9bd546146b6b8e53c  rows.json
67959eaf9a0767faf768901751e0ca868cd830b16c6ef8e5bcac523a65a09769  summary.json
```
