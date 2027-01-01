# Frozen dev-v1 experiment artifacts

Generated from a clean working tree at engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80` using manifest `experiments/dev.json` (canonical manifest SHA-256 `8d773c85365bd355c135feb8f866de214a54ecee84df88029ff6496b641da0df`).

- Experiment ID: `experiment-8d773c85365bd355c135feb8f866de214a54ecee84df88029ff6496b641da0df`
- Status: `completed`, `partial: false`, `release_eligible: true`
- Counts: 50 planned comparisons, 50 completed, 0 errors, 150 predictions, 150 joined rows
- Reproducibility rerun: 3 attempted, 3 matched, rate 1.0
- Split: dev only. Holdout was not run.

Files: `manifest.json`, `summary.json`, `metrics.json`, `predictions.json`, `rows.json`, `comparisons.json`, and `SHA256SUMS`. Verify checksums with `shasum -a 256 -c SHA256SUMS` on macOS or `sha256sum -c SHA256SUMS` on Linux.

Reproduce into a new directory:

```sh
python -m guardrail_postmortem.cli evaluate --manifest experiments/dev.json --corpus fixtures/v1 --dependency-lock requirements.lock --out /tmp/dev-v1-repro
```

The frozen artifacts were produced at engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`. Running the command from a different commit or dirty tree records `release_eligible: false` while predictions and metrics remain deterministic. See `reports/README.md` for the measured table, intervals, and limitations.
