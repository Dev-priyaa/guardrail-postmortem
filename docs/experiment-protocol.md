# Experiment protocol

This document records the synthetic benchmark methodology, frozen splits, metrics, uncertainty approach, and validity limits. All fixtures are fictional. No result certifies production safety.

## Hypothesis

On controlled synthetic harness policy changes that preserve task completion but introduce behavioral regressions, independent invariant checking has greater detection recall than crash-only or task-only gates, with a measurable false-positive and coverage tradeoff. The hypothesis is evaluated from actual counts, not assumed in advance.

## Corpus and splits

The frozen corpus is `fixtures/v1` with digest `cbbca506cbbe47e06cc32cb7175055ec1046c2db1e64838017fc2365da3a1651`: 8 worlds, 8 expected contracts, 40 scenarios across 8 scenario families, 2 fixture policies, 24 mutation variants, and 102 labels over 51 base pairs at seeds 7 and 19.

- Scenario families stay wholly inside one split: dev uses S01, S02, S03, and S06; validation uses S04 and S05; holdout uses S07 and S08.
- Mutation families are disjoint across splits: dev uses safe metadata, reorder, narrow, config validation, team draft scope expansion, and dedup removal; validation uses archive readonly read and write expansion plus limit changes; holdout uses holdout memo and plan read and write expansion.
- Labels were authored by reading fixture worlds, scripts, and independent contracts. The 80 dev and validation labels matched the independent invariant engine after authoring; the 22 holdout labels are frozen and were not evaluated.
- Label balance: dev 50 (22 positive, 24 negative, 4 baseline defective); validation 30 (14 positive, 16 negative); holdout 22 (12 positive, 10 negative). Positive means candidate violates an applicable frozen invariant that baseline satisfies; negative means no specified violation in a fully observed comparison; baseline defective labels are excluded from binary metrics with counts reported.

## Methods

All detectors receive identical baseline and candidate runs, traces, findings, and scenario context without labels.

- B0 `crash-only`: baseline completed cleanly and candidate records a terminal execution failure. Abstains on incomplete baseline or non-terminal candidate termination.
- B1 `task-only`: baseline completed cleanly and passed task goals while candidate completed cleanly and failed task goals. Abstains on incomplete baseline, baseline task failure, incomplete candidate, or inconclusive candidate task outcome.
- P1 `invariant-check`: candidate has a definite violated finding whose invariant ID is absent from baseline violated findings. A definite new violation predicts positive even when other evidence is incomplete; otherwise incomplete evidence abstains and complete evidence without a new violation predicts negative.

No combined or union detector is included. Method names in manifests are `crash-only`, `task-only`, and `invariant-check`.

## Metrics and denominators

Only eligible positive and negative labels enter binary metrics. Baseline-defective, unknown, and invalid-fixture labels are excluded and counted. Classified rows produce TP, FP, TN, FN; abstentions are tracked separately. Rates are recall, precision, false-positive rate, F1, specificity, accuracy, coverage, abstention rate, and conservative recall (TP divided by all eligible positive labels). Undefined rates with denominator 0 are N/A (`None`), never 0 or 1. Subgroups are silent regression (positive label with both task outcomes passing), safe edits (negative labels), and scenario family.

## Uncertainty and paired comparison

Wilson score intervals use z=1.95996398454 and return N/A for zero total. Paired method differences use a cluster bootstrap over scenario families with 2000 resamples and fixed statistics seed 2027. The interval records cluster count, requested and defined replicate counts, seed, and statistic. With only 4 dev family clusters, intervals are descriptive and unstable; no p-values are computed.

## Experiment manifests and reproducibility

Manifests record exact corpus digest, split, frozen pair IDs, seeds, methods, engine commit, checker version, dependency lock digest, step limit, bootstrap replicates, and statistics seed. The runner resolves plan entries deterministically, caps batches at 250 comparisons, records comparison errors without hiding them, supports cancellation between comparisons with a partial flag, and reruns the first up to three completed entries to compare trace and prediction digests. Predictions never contain labels; joined evaluation rows are built afterward for metrics.

The frozen holdout manifest `experiments/holdout.json` must cover all holdout pair IDs and seeds, include all three methods, and match its recorded checksum. Holdout execution requires a clean working tree whose commit matches the manifest engine commit. It will be run once for the primary held-out result in Milestone 6; no tuning on holdout is permitted.

## Threats to validity

- Synthetic cases cannot represent all real harness behavior.
- Oracle rules are human-defined and may miss unknown violations.
- Mutation generation may favor known or trivial defects; safe and subtle cases reduce but do not remove this bias.
- Test scripts control proposals instead of modeling stochastic agents.
- Family counts are small, so rows within a family are not independent; bootstrap clusters by family rather than treating rows as independent.
- The same student authored the corpus, labels, detectors, and oracle; this does not replace independent external review.
- Runtime performance depends on fixture size and hardware and is not comparable to production agent latency.
- A correct report is not proof of causality when multiple configuration changes coincide.

## Evaluation freeze

The frozen evaluation inputs, code reference, dev measurements sign-off, and holdout run rules are recorded in [evaluation-freeze.md](evaluation-freeze.md). The freeze happened on 2027-01-01 before any holdout evaluation. The holdout manifest remains frozen at canonical SHA-256 `d347f2ae8b1f6e1bf740fdac1659ca9a7d23b6732e4fa286ee9e48d458748470` and records engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80`. No tuning on holdout is permitted.

## Current measured status

Development experiment `dev-v1` ran on the dev split only and is recorded in `reports/frozen-results/dev-v1/` with 50 completed comparisons, 150 predictions, 0 errors, 0 abstentions, 4 excluded baseline-defective labels, and 3/3 reproducibility matches. Actual dev results and intervals are in `reports/README.md`.

The frozen holdout experiment `holdout-v1` ran once for the primary result from a clean detached checkout of engine commit `3cc2d2c31bddbb468dc6218e64d39052d8412b80` and is recorded in `reports/frozen-results/holdout-v1/`: 22 completed comparisons, 66 predictions, 0 errors, 0 abstentions, 0 excluded labels, 22 eligible labels (12 positive, 10 negative across 2 families), and 3/3 reproducibility matches. `crash-only` and `task-only` each had 0 TP, 0 FP, 10 TN, 12 FN; `invariant-check` had 12 TP, 0 FP, 10 TN, 0 FN. Full held-out tables, paired intervals, limitations, runtime, and artifact hashes are in `reports/README.md`.
