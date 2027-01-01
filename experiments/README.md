# Experiments

This directory holds frozen experiment manifests for the synthetic benchmark. All data is fictional. Manifests never contain labels; the runner loads labels from the frozen corpus only to build evaluation rows after predictions exist.

## Frozen manifests

| Manifest | Split | Pairs | Seeds | Comparisons | Methods | Manifest SHA-256 |
|---|---|---|---|---|---|---|
| `dev.json` | dev | 25 | 7, 19 | 50 | `crash-only`, `task-only`, `invariant-check` | `8d773c85365bd355c135feb8f866de214a54ecee84df88029ff6496b641da0df` |
| `holdout.json` | holdout | 11 | 7, 19 | 22 | `crash-only`, `task-only`, `invariant-check` | `d347f2ae8b1f6e1bf740fdac1659ca9a7d23b6732e4fa286ee9e48d458748470` |

Both manifests record corpus `guardrail-fixtures-v1`, corpus digest `cbbca506cbbe47e06cc32cb7175055ec1046c2db1e64838017fc2365da3a1651`, checker version `1.0`, dependency lock digest `a16668dffb39adf4a049c603766bf77e28794a0f60897cbb176fb7f707d428c8`, engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`, `max_steps` 32, `bootstrap_replicates` 2000, and `statistics_seed` 2027. The engine commit is the clean code commit that produced the frozen dev artifacts.

The sibling `.sha256` files contain the canonical manifest SHA-256 values. `load_experiment_manifest` checks the sibling checksum automatically when present; `--expected-manifest-sha256` can pass an explicit value. Holdout manifests must cover every frozen holdout pair ID and seed, include all three detectors, and match the expected checksum. Holdout execution also requires a clean working tree whose git commit equals `engine_version`; otherwise validation fails before any comparison runs.

The holdout manifest is frozen and was executed once for the primary held-out result in Milestone 6; committed artifacts are in `reports/frozen-results/holdout-v1/`. Do not change holdout labels or manifest selection to improve a score, and do not rerun holdout for tuning. The freeze record and run rules are in [docs/evaluation-freeze.md](../docs/evaluation-freeze.md).

## Commands

Validate the frozen corpus:

```sh
python -m guardrail_postmortem.cli validate-corpus --corpus fixtures/v1
```

Run the dev experiment in memory and print the summary:

```sh
python -m guardrail_postmortem.cli evaluate --manifest experiments/dev.json --corpus fixtures/v1 --dependency-lock requirements.lock
```

Write dev artifacts to a new directory:

```sh
python -m guardrail_postmortem.cli evaluate --manifest experiments/dev.json --corpus fixtures/v1 --dependency-lock requirements.lock --out /tmp/dev-v1-repro
```

The CLI rejects an existing output directory. The committed release artifacts are in `reports/frozen-results/dev-v1/`. Running from a later commit or a dirty tree still produces deterministic predictions and metrics, but records `release_eligible: false` in metadata because the runtime commit differs from the frozen engine commit or the working tree is dirty.

Holdout evaluation command, reserved for the planned final evaluation:

```sh
python -m guardrail_postmortem.cli evaluate --manifest experiments/holdout.json --corpus fixtures/v1 --dependency-lock requirements.lock
```

The holdout manifest records engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`, and the release guard requires a clean working tree whose commit equals that value. Run the planned holdout evaluation once from a clean detached worktree at that commit, passing the frozen holdout manifest and lock from the main checkout (or copies outside the worktree), with the worktree's `fixtures/v1`, and writing to a new `reports/frozen-results/holdout-v1/` directory. The freeze record and run rules are in [docs/evaluation-freeze.md](../docs/evaluation-freeze.md).

## Artifact layout

`--out DIR` writes atomically through a temporary sibling directory:

- `manifest.json`: exact normalized manifest.
- `summary.json`: status, release metadata, counts, errors, reproducibility, and metrics.
- `metrics.json`: per-method overall, subgroup, family, excluded-label, and paired bootstrap metrics.
- `predictions.json`: raw predictions without ground-truth labels.
- `rows.json`: predictions joined with label ground truth, split, family, seed, and task outcomes.
- `comparisons.json`: comparison status, trace digests, final hashes, effect counts, ticks, and finding summaries.
- `SHA256SUMS`: sorted SHA-256 checksums for the six JSON files.

The runner reruns the first up to three completed plan entries and compares baseline trace digest, candidate trace digest, and prediction digest. Per-comparison failures are recorded as error rows instead of being hidden. Cancellation stops between comparisons and marks the result cancelled and partial.
