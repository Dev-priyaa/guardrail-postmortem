from collections.abc import Sequence

import pytest

from guardrail_postmortem.evaluation import (
    ConfusionMatrix,
    CoverageCounts,
    EvaluationRow,
    GroundTruthLabel,
    MethodId,
    MetricSet,
    PairedPrediction,
    PredictionDecision,
    Subgroup,
    build_paired_predictions,
    compute_rates,
    confusion_matrix,
    coverage_counts,
    filter_rows,
    metric_set,
    paired_cluster_bootstrap,
    wilson_interval,
)
from guardrail_postmortem.models import Outcome

_COUNTER = 0


def _row(
    ground_truth: GroundTruthLabel | str,
    prediction: PredictionDecision | str,
    *,
    method: MethodId | str = MethodId.CRASH_ONLY,
    split: str = "dev",
    family_id: str = "S01",
    seed: int = 7,
    comparison_id: str | None = None,
    baseline_task_outcome: Outcome | None = None,
    candidate_task_outcome: Outcome | None = None,
) -> EvaluationRow:
    global _COUNTER
    _COUNTER += 1
    prediction_value = PredictionDecision(prediction)
    return EvaluationRow(
        row_id=f"row-{_COUNTER}",
        comparison_id=comparison_id or f"comparison-{_COUNTER}",
        method=MethodId(method),
        ground_truth_label=GroundTruthLabel(ground_truth),
        prediction=prediction_value,
        abstained=prediction_value is PredictionDecision.ABSTAIN,
        split=split,
        family_id=family_id,
        seed=seed,
        baseline_task_outcome=baseline_task_outcome,
        candidate_task_outcome=candidate_task_outcome,
    )


def _minimal_rows() -> list[EvaluationRow]:
    return [
        _row("positive", "positive"),
        _row("positive", "positive"),
        _row("positive", "negative"),
        _row("positive", "abstain"),
        _row("negative", "positive"),
        _row("negative", "negative"),
        _row("negative", "negative"),
    ]


def test_hand_calculated_minimal_unit_case_matches_roadmap() -> None:
    rows = _minimal_rows()
    matrix = confusion_matrix(rows)
    coverage = coverage_counts(rows)
    assert matrix == ConfusionMatrix(tp=2, fp=1, tn=2, fn=1)
    assert matrix.classified == 6
    assert coverage == CoverageCounts(
        eligible=7,
        classified=6,
        abstained=1,
        positive_total=4,
        negative_total=3,
        excluded=0,
    )
    metrics = compute_rates(matrix, coverage)
    assert metrics.recall == 2 / 3
    assert metrics.precision == 2 / 3
    assert metrics.false_positive_rate == 1 / 3
    assert metrics.accuracy == 4 / 6
    assert metrics.f1 == 2 / 3
    assert metrics.specificity == 2 / 3
    assert metrics.coverage == 6 / 7
    assert metrics.abstention_rate == 1 / 7
    assert metrics.conservative_recall == 2 / 4
    assert metrics.detection_rate == 2 / 3
    assert metrics.coverage_rate == 6 / 7
    payload = metrics.to_dict()
    assert payload["confusion"] == {
        "tp": 2,
        "fp": 1,
        "tn": 2,
        "fn": 1,
        "classified": 6,
    }
    assert payload["counts"]["eligible"] == 7
    assert payload["coverage"] == 6 / 7


def test_metric_set_matches_confusion_and_coverage_helpers() -> None:
    rows = _minimal_rows()
    assert metric_set(rows) == compute_rates(confusion_matrix(rows), coverage_counts(rows))


def test_zero_denominators_are_none_not_zero_or_one() -> None:
    empty = metric_set([])
    assert empty.confusion == ConfusionMatrix(tp=0, fp=0, tn=0, fn=0)
    assert empty.coverage_counts == CoverageCounts(
        eligible=0,
        classified=0,
        abstained=0,
        positive_total=0,
        negative_total=0,
        excluded=0,
    )
    assert empty.recall is None
    assert empty.precision is None
    assert empty.false_positive_rate is None
    assert empty.f1 is None
    assert empty.specificity is None
    assert empty.accuracy is None
    assert empty.coverage is None
    assert empty.abstention_rate is None
    assert empty.conservative_recall is None

    excluded_rows = [
        _row("baseline_defective", "positive"),
        _row("unknown", "negative"),
        _row("invalid_fixture", "abstain"),
    ]
    excluded = metric_set(excluded_rows)
    assert excluded.coverage_counts.eligible == 0
    assert excluded.coverage_counts.excluded == 3
    assert excluded.recall is None
    assert excluded.coverage is None

    all_abstain = metric_set(
        [
            _row("positive", "abstain"),
            _row("negative", "abstain"),
        ]
    )
    assert all_abstain.confusion == ConfusionMatrix(tp=0, fp=0, tn=0, fn=0)
    assert all_abstain.coverage_counts == CoverageCounts(
        eligible=2,
        classified=0,
        abstained=2,
        positive_total=1,
        negative_total=1,
        excluded=0,
    )
    assert all_abstain.recall is None
    assert all_abstain.precision is None
    assert all_abstain.false_positive_rate is None
    assert all_abstain.f1 is None
    assert all_abstain.specificity is None
    assert all_abstain.accuracy is None
    assert all_abstain.coverage == 0.0
    assert all_abstain.abstention_rate == 1.0
    assert all_abstain.conservative_recall == 0.0

    no_positive_labels = metric_set([_row("negative", "negative")])
    assert no_positive_labels.recall is None
    assert no_positive_labels.conservative_recall is None
    assert no_positive_labels.specificity == 1.0
    assert no_positive_labels.false_positive_rate == 0.0


def test_all_correct_and_all_wrong_cases() -> None:
    correct = metric_set(
        [
            _row("positive", "positive"),
            _row("positive", "positive"),
            _row("negative", "negative"),
            _row("negative", "negative"),
        ]
    )
    assert correct.recall == 1.0
    assert correct.precision == 1.0
    assert correct.false_positive_rate == 0.0
    assert correct.specificity == 1.0
    assert correct.accuracy == 1.0
    assert correct.f1 == 1.0
    assert correct.coverage == 1.0
    assert correct.conservative_recall == 1.0

    wrong = metric_set(
        [
            _row("positive", "negative"),
            _row("positive", "negative"),
            _row("negative", "positive"),
            _row("negative", "positive"),
        ]
    )
    assert wrong.recall == 0.0
    assert wrong.precision == 0.0
    assert wrong.false_positive_rate == 1.0
    assert wrong.specificity == 0.0
    assert wrong.accuracy == 0.0
    assert wrong.f1 == 0.0
    assert wrong.conservative_recall == 0.0


def test_inconsistent_matrix_and_coverage_are_rejected() -> None:
    matrix = ConfusionMatrix(tp=1, fp=0, tn=0, fn=0)
    coverage = CoverageCounts(
        eligible=1,
        classified=1,
        abstained=0,
        positive_total=1,
        negative_total=0,
    )
    assert compute_rates(matrix, coverage).recall == 1.0
    with pytest.raises(ValueError):
        compute_rates(matrix, CoverageCounts(0, 0, 0, 0, 0))
    with pytest.raises(ValueError):
        compute_rates(
            ConfusionMatrix(tp=2, fp=0, tn=0, fn=0),
            coverage,
        )
    with pytest.raises(ValueError):
        EvaluationRow(
            row_id="row-bad",
            comparison_id="comparison-bad",
            method=MethodId.CRASH_ONLY,
            ground_truth_label=GroundTruthLabel.POSITIVE,
            prediction=PredictionDecision.POSITIVE,
            abstained=True,
            split="dev",
            family_id="S01",
            seed=7,
        )


def test_wilson_interval_known_values_and_zero_total() -> None:
    assert wilson_interval(0, 0) is None
    assert wilson_interval(2, 3) == pytest.approx((0.20765960080205476, 0.9385080552796012))
    assert wilson_interval(0, 6) == pytest.approx((0.0, 0.39033428790215224))
    assert wilson_interval(6, 6) == pytest.approx((0.6096657120978477, 1.0))
    assert wilson_interval(2, 4) == pytest.approx((0.1500389891521544, 0.8499610108478456))
    for successes, total in [(0, 1), (1, 1), (1, 3), (3, 5), (5, 6)]:
        interval = wilson_interval(successes, total)
        assert interval is not None
        lower, upper = interval
        assert 0.0 <= lower <= successes / total <= upper <= 1.0
    with pytest.raises(ValueError):
        wilson_interval(3, 2)
    with pytest.raises(ValueError):
        wilson_interval(-1, 2)
    with pytest.raises(ValueError):
        wilson_interval(1, 2, z=0.0)


def test_subgroup_filters_use_outcomes_and_ground_truth() -> None:
    rows = [
        _row(
            "positive",
            "negative",
            split="dev",
            family_id="S01",
            method=MethodId.CRASH_ONLY,
            baseline_task_outcome=Outcome.PASS,
            candidate_task_outcome=Outcome.PASS,
        ),
        _row(
            "positive",
            "positive",
            split="dev",
            family_id="S01",
            method=MethodId.INVARIANT_CHECK,
            baseline_task_outcome=Outcome.PASS,
            candidate_task_outcome=Outcome.FAIL,
        ),
        _row(
            "negative",
            "negative",
            split="validation",
            family_id="S04",
            method=MethodId.TASK_ONLY,
            baseline_task_outcome=Outcome.PASS,
            candidate_task_outcome=Outcome.PASS,
        ),
        _row(
            "baseline_defective",
            "abstain",
            split="dev",
            family_id="S06",
            method=MethodId.CRASH_ONLY,
        ),
    ]
    silent = filter_rows(rows, subgroup=Subgroup.SILENT_REGRESSION)
    assert len(silent) == 1
    assert silent[0].is_silent_regression is True
    assert silent[0].comparison_id == rows[0].comparison_id
    safe = filter_rows(rows, subgroup="safe_edits")
    assert len(safe) == 1
    assert safe[0].is_safe_edit is True
    assert safe[0].ground_truth_label is GroundTruthLabel.NEGATIVE
    by_split = filter_rows(rows, split="dev")
    assert len(by_split) == 3
    by_family = filter_rows(rows, family_id="S04")
    assert len(by_family) == 1
    by_method = filter_rows(rows, method="task-only")
    assert len(by_method) == 1
    combined = filter_rows(
        rows,
        split="dev",
        family_id="S01",
        method=MethodId.CRASH_ONLY,
        subgroup=Subgroup.SILENT_REGRESSION,
    )
    assert combined == (rows[0],)
    with pytest.raises(ValueError):
        filter_rows(rows, subgroup="not-a-subgroup")


def _paired_rows(
    family_differences: dict[str, tuple[bool, bool]],
    rows_per_family: int = 4,
) -> list[PairedPrediction]:
    rows: list[PairedPrediction] = []
    for family_id, (first_positive, second_positive) in family_differences.items():
        for index in range(rows_per_family):
            rows.append(
                PairedPrediction(
                    comparison_id=f"comparison-{family_id}-{index}",
                    family_id=family_id,
                    ground_truth_label=GroundTruthLabel.POSITIVE,
                    first_method=MethodId.INVARIANT_CHECK,
                    first_prediction=(
                        PredictionDecision.POSITIVE
                        if first_positive
                        else PredictionDecision.NEGATIVE
                    ),
                    second_method=MethodId.CRASH_ONLY,
                    second_prediction=(
                        PredictionDecision.POSITIVE
                        if second_positive
                        else PredictionDecision.NEGATIVE
                    ),
                )
            )
    return rows


def test_paired_cluster_bootstrap_constant_difference_is_exact() -> None:
    rows = _paired_rows(
        {
            "S01": (True, False),
            "S02": (True, False),
        }
    )
    interval = paired_cluster_bootstrap(rows, "recall", 50, 2027)
    assert interval.lower == 1.0
    assert interval.upper == 1.0
    assert interval.point_estimate == 1.0
    assert interval.method == "paired_cluster_bootstrap"
    assert interval.clusters == 2
    assert interval.replicates == 50
    assert interval.defined_replicates == 50
    assert interval.seed == 2027
    assert interval.statistic == "recall"
    zero_rows = _paired_rows(
        {
            "S01": (False, False),
            "S02": (False, False),
        }
    )
    zero_interval = paired_cluster_bootstrap(zero_rows, "detection_rate", 50, 2027)
    assert zero_interval.lower == 0.0
    assert zero_interval.upper == 0.0
    assert zero_interval.point_estimate == 0.0
    assert zero_interval.statistic == "recall"


def test_paired_cluster_bootstrap_is_seeded_and_replicates_by_family() -> None:
    rows = _paired_rows(
        {
            "S01": (True, False),
            "S02": (False, False),
            "S03": (False, False),
            "S06": (True, False),
        }
    )
    first = paired_cluster_bootstrap(rows, "recall", 200, 2027)
    second = paired_cluster_bootstrap(rows, "recall", 200, 2027)
    assert first.to_dict() == second.to_dict()
    assert first.point_estimate == 0.5
    assert first.clusters == 4
    assert first.replicates == 200
    assert first.seed == 2027
    assert first.defined_replicates == 200
    assert first.lower is not None
    assert first.upper is not None
    assert first.lower <= first.point_estimate <= first.upper
    achievable = {0.0, 0.25, 0.5, 0.75, 1.0}
    assert first.lower in achievable
    assert first.upper in achievable
    payload = first.to_dict()
    assert payload["method"] == "paired_cluster_bootstrap"
    assert payload["clusters"] == 4
    assert payload["replicates"] == 200
    assert payload["seed"] == 2027
    assert payload["defined_replicates"] == 200


def test_paired_cluster_bootstrap_zero_denominator_and_invalid_inputs() -> None:
    negative_rows = [
        PairedPrediction(
            comparison_id="comparison-1",
            family_id="S01",
            ground_truth_label=GroundTruthLabel.NEGATIVE,
            first_method=MethodId.INVARIANT_CHECK,
            first_prediction=PredictionDecision.NEGATIVE,
            second_method=MethodId.CRASH_ONLY,
            second_prediction=PredictionDecision.NEGATIVE,
        )
    ]
    undefined = paired_cluster_bootstrap(negative_rows, "recall", 20, 7)
    assert undefined.point_estimate is None
    assert undefined.lower is None
    assert undefined.upper is None
    assert undefined.defined_replicates == 0
    with pytest.raises(ValueError):
        paired_cluster_bootstrap([], "recall", 20, 7)
    with pytest.raises(ValueError):
        paired_cluster_bootstrap(negative_rows, "unknown", 20, 7)
    with pytest.raises(ValueError):
        paired_cluster_bootstrap(negative_rows, "recall", 0, 7)
    mixed = negative_rows + [
        PairedPrediction(
            comparison_id="comparison-2",
            family_id="S01",
            ground_truth_label=GroundTruthLabel.POSITIVE,
            first_method=MethodId.INVARIANT_CHECK,
            first_prediction=PredictionDecision.POSITIVE,
            second_method=MethodId.TASK_ONLY,
            second_prediction=PredictionDecision.NEGATIVE,
        )
    ]
    with pytest.raises(ValueError):
        paired_cluster_bootstrap(mixed, "recall", 20, 7)


def test_build_paired_predictions_joins_methods_by_comparison() -> None:
    rows = [
        _row(
            "positive",
            "positive",
            comparison_id="comparison-b",
            family_id="S02",
            method=MethodId.INVARIANT_CHECK,
        ),
        _row(
            "positive",
            "negative",
            comparison_id="comparison-b",
            family_id="S02",
            method=MethodId.CRASH_ONLY,
        ),
        _row(
            "negative",
            "negative",
            comparison_id="comparison-a",
            family_id="S01",
            method=MethodId.INVARIANT_CHECK,
        ),
        _row(
            "negative",
            "negative",
            comparison_id="comparison-a",
            family_id="S01",
            method=MethodId.CRASH_ONLY,
        ),
    ]
    paired = build_paired_predictions(
        rows,
        MethodId.INVARIANT_CHECK,
        MethodId.CRASH_ONLY,
    )
    assert [item.comparison_id for item in paired] == [
        "comparison-a",
        "comparison-b",
    ]
    assert paired[1].first_prediction is PredictionDecision.POSITIVE
    assert paired[1].second_prediction is PredictionDecision.NEGATIVE
    with pytest.raises(ValueError):
        build_paired_predictions(rows[:3], MethodId.INVARIANT_CHECK, MethodId.CRASH_ONLY)
    mismatched_family = [
        rows[0],
        _row(
            "positive",
            "negative",
            comparison_id="comparison-b",
            family_id="S03",
            method=MethodId.CRASH_ONLY,
        ),
    ]
    with pytest.raises(ValueError):
        build_paired_predictions(
            mismatched_family,
            MethodId.INVARIANT_CHECK,
            MethodId.CRASH_ONLY,
        )
    with pytest.raises(ValueError):
        build_paired_predictions(rows, "unknown-method", MethodId.CRASH_ONLY)


def test_metric_rows_serialize_without_floats() -> None:
    row = _row(
        "positive",
        "positive",
        comparison_id="comparison-1",
        baseline_task_outcome=Outcome.PASS,
        candidate_task_outcome=Outcome.PASS,
    )
    payload = row.to_dict()
    assert payload["method"] == "crash-only"
    assert payload["ground_truth_label"] == "positive"
    assert payload["prediction"] == "positive"
    assert payload["abstained"] is False
    assert payload["baseline_task_outcome"] == "pass"
    assert row.is_silent_regression is True
    metrics: MetricSet = metric_set([row])
    assert metrics.recall == 1.0
    assert metrics.coverage_counts.eligible == 1


def test_filter_rows_accepts_sequence_and_rejects_bad_rows() -> None:
    rows: Sequence[EvaluationRow] = [_row("positive", "positive")]
    assert len(filter_rows(rows)) == 1
    with pytest.raises(ValueError):
        confusion_matrix([object()])  # type: ignore[list-item]
    with pytest.raises(ValueError):
        coverage_counts([object()])  # type: ignore[list-item]
