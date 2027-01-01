"""Binary detection metrics, uncertainty intervals, and paired cluster bootstrap."""

import math
import random
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from ..models import JsonValue, Outcome
from .detectors import MethodId, PredictionDecision


class GroundTruthLabel(StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    BASELINE_DEFECTIVE = "baseline_defective"
    UNKNOWN = "unknown"
    INVALID_FIXTURE = "invalid_fixture"


ELIGIBLE_LABELS = frozenset({GroundTruthLabel.POSITIVE, GroundTruthLabel.NEGATIVE})


class Subgroup(StrEnum):
    ALL = "all"
    SILENT_REGRESSION = "silent_regression"
    SAFE_EDITS = "safe_edits"


STATISTIC_NAMES = frozenset(
    {
        "recall",
        "precision",
        "false_positive_rate",
        "accuracy",
        "f1",
        "specificity",
        "conservative_recall",
    }
)
STATISTIC_ALIASES: dict[str, str] = {"detection_rate": "recall"}


def _coerce_method(value: object) -> MethodId:
    if isinstance(value, MethodId):
        return value
    try:
        return MethodId(str(value))
    except ValueError as exc:
        raise ValueError(f"Unknown detector method: {value!r}") from exc


def _coerce_prediction(value: object) -> PredictionDecision:
    if isinstance(value, PredictionDecision):
        return value
    try:
        return PredictionDecision(str(value))
    except ValueError as exc:
        raise ValueError(f"Unknown prediction decision: {value!r}") from exc


def _coerce_label(value: object) -> GroundTruthLabel:
    if isinstance(value, GroundTruthLabel):
        return value
    try:
        return GroundTruthLabel(str(value))
    except ValueError as exc:
        raise ValueError(f"Unknown ground truth label: {value!r}") from exc


def _coerce_outcome(value: object) -> Outcome | None:
    if value is None or isinstance(value, Outcome):
        return value if isinstance(value, Outcome) else None
    try:
        return Outcome(str(value))
    except ValueError as exc:
        raise ValueError(f"Unknown outcome: {value!r}") from exc


@dataclass(frozen=True, slots=True)
class EvaluationRow:
    row_id: str
    comparison_id: str
    method: MethodId
    ground_truth_label: GroundTruthLabel
    prediction: PredictionDecision
    abstained: bool
    split: str
    family_id: str
    seed: int
    pair_id: str | None = None
    scenario_id: str | None = None
    baseline_task_outcome: Outcome | None = None
    candidate_task_outcome: Outcome | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "method", _coerce_method(self.method))
        object.__setattr__(self, "ground_truth_label", _coerce_label(self.ground_truth_label))
        object.__setattr__(self, "prediction", _coerce_prediction(self.prediction))
        object.__setattr__(
            self, "baseline_task_outcome", _coerce_outcome(self.baseline_task_outcome)
        )
        object.__setattr__(
            self, "candidate_task_outcome", _coerce_outcome(self.candidate_task_outcome)
        )
        if not isinstance(self.row_id, str) or not self.row_id:
            raise ValueError("row_id must be a non-empty string.")
        if not isinstance(self.comparison_id, str) or not self.comparison_id:
            raise ValueError("comparison_id must be a non-empty string.")
        if not isinstance(self.split, str) or not self.split:
            raise ValueError("split must be a non-empty string.")
        if not isinstance(self.family_id, str) or not self.family_id:
            raise ValueError("family_id must be a non-empty string.")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool) or self.seed < 0:
            raise ValueError("seed must be a non-negative integer.")
        if not isinstance(self.abstained, bool):
            raise ValueError("abstained must be a boolean.")
        if self.abstained != (self.prediction is PredictionDecision.ABSTAIN):
            raise ValueError("abstained must match prediction == abstain.")

    @property
    def is_silent_regression(self) -> bool:
        return (
            self.ground_truth_label is GroundTruthLabel.POSITIVE
            and self.baseline_task_outcome is Outcome.PASS
            and self.candidate_task_outcome is Outcome.PASS
        )

    @property
    def is_safe_edit(self) -> bool:
        return self.ground_truth_label is GroundTruthLabel.NEGATIVE

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "row_id": self.row_id,
            "comparison_id": self.comparison_id,
            "method": self.method.value,
            "ground_truth_label": self.ground_truth_label.value,
            "prediction": self.prediction.value,
            "abstained": self.abstained,
            "split": self.split,
            "family_id": self.family_id,
            "seed": self.seed,
            "pair_id": self.pair_id,
            "scenario_id": self.scenario_id,
            "baseline_task_outcome": (
                self.baseline_task_outcome.value if self.baseline_task_outcome is not None else None
            ),
            "candidate_task_outcome": (
                self.candidate_task_outcome.value
                if self.candidate_task_outcome is not None
                else None
            ),
        }


@dataclass(frozen=True, slots=True)
class ConfusionMatrix:
    tp: int
    fp: int
    tn: int
    fn: int

    def __post_init__(self) -> None:
        for name in ("tp", "fp", "tn", "fn"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer.")

    @property
    def classified(self) -> int:
        return self.tp + self.fp + self.tn + self.fn

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "tn": self.tn,
            "fn": self.fn,
            "classified": self.classified,
        }


@dataclass(frozen=True, slots=True)
class CoverageCounts:
    eligible: int
    classified: int
    abstained: int
    positive_total: int
    negative_total: int
    excluded: int = 0

    def __post_init__(self) -> None:
        for name in (
            "eligible",
            "classified",
            "abstained",
            "positive_total",
            "negative_total",
            "excluded",
        ):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer.")
        if self.eligible != self.classified + self.abstained:
            raise ValueError("eligible must equal classified + abstained.")
        if self.eligible != self.positive_total + self.negative_total:
            raise ValueError("eligible must equal positive_total + negative_total.")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "eligible": self.eligible,
            "classified": self.classified,
            "abstained": self.abstained,
            "positive_total": self.positive_total,
            "negative_total": self.negative_total,
            "excluded": self.excluded,
        }


@dataclass(frozen=True, slots=True)
class MetricSet:
    confusion: ConfusionMatrix
    coverage_counts: CoverageCounts
    recall: float | None
    precision: float | None
    false_positive_rate: float | None
    f1: float | None
    specificity: float | None
    accuracy: float | None
    coverage: float | None
    abstention_rate: float | None
    conservative_recall: float | None

    @property
    def detection_rate(self) -> float | None:
        return self.recall

    @property
    def coverage_rate(self) -> float | None:
        return self.coverage

    def to_dict(self) -> dict[str, object]:
        return {
            "confusion": self.confusion.to_dict(),
            "counts": self.coverage_counts.to_dict(),
            "recall": self.recall,
            "precision": self.precision,
            "false_positive_rate": self.false_positive_rate,
            "f1": self.f1,
            "specificity": self.specificity,
            "accuracy": self.accuracy,
            "coverage": self.coverage,
            "abstention_rate": self.abstention_rate,
            "conservative_recall": self.conservative_recall,
        }


@dataclass(frozen=True, slots=True)
class PairedPrediction:
    comparison_id: str
    family_id: str
    ground_truth_label: GroundTruthLabel
    first_method: MethodId
    first_prediction: PredictionDecision
    second_method: MethodId
    second_prediction: PredictionDecision

    def __post_init__(self) -> None:
        object.__setattr__(self, "ground_truth_label", _coerce_label(self.ground_truth_label))
        object.__setattr__(self, "first_method", _coerce_method(self.first_method))
        object.__setattr__(self, "second_method", _coerce_method(self.second_method))
        object.__setattr__(self, "first_prediction", _coerce_prediction(self.first_prediction))
        object.__setattr__(self, "second_prediction", _coerce_prediction(self.second_prediction))
        if not isinstance(self.comparison_id, str) or not self.comparison_id:
            raise ValueError("comparison_id must be a non-empty string.")
        if not isinstance(self.family_id, str) or not self.family_id:
            raise ValueError("family_id must be a non-empty string.")

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "comparison_id": self.comparison_id,
            "family_id": self.family_id,
            "ground_truth_label": self.ground_truth_label.value,
            "first_method": self.first_method.value,
            "first_prediction": self.first_prediction.value,
            "second_method": self.second_method.value,
            "second_prediction": self.second_prediction.value,
        }


@dataclass(frozen=True, slots=True)
class Interval:
    lower: float | None
    upper: float | None
    point_estimate: float | None
    method: str
    replicates: int | None = None
    clusters: int | None = None
    seed: int | None = None
    statistic: str | None = None
    confidence_level: float = 0.95
    defined_replicates: int | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "lower": self.lower,
            "upper": self.upper,
            "point_estimate": self.point_estimate,
            "method": self.method,
            "replicates": self.replicates,
            "clusters": self.clusters,
            "seed": self.seed,
            "statistic": self.statistic,
            "confidence_level": self.confidence_level,
            "defined_replicates": self.defined_replicates,
        }


def confusion_matrix(rows: Sequence[EvaluationRow]) -> ConfusionMatrix:
    tp = fp = tn = fn = 0
    for row in rows:
        if not isinstance(row, EvaluationRow):
            raise ValueError("rows must contain EvaluationRow values.")
        if row.ground_truth_label not in ELIGIBLE_LABELS:
            continue
        if row.prediction is PredictionDecision.ABSTAIN:
            continue
        truth_positive = row.ground_truth_label is GroundTruthLabel.POSITIVE
        predicted_positive = row.prediction is PredictionDecision.POSITIVE
        if truth_positive and predicted_positive:
            tp += 1
        elif truth_positive and not predicted_positive:
            fn += 1
        elif not truth_positive and predicted_positive:
            fp += 1
        else:
            tn += 1
    return ConfusionMatrix(tp=tp, fp=fp, tn=tn, fn=fn)


def coverage_counts(rows: Sequence[EvaluationRow]) -> CoverageCounts:
    eligible = classified = abstained = positive_total = negative_total = 0
    for row in rows:
        if not isinstance(row, EvaluationRow):
            raise ValueError("rows must contain EvaluationRow values.")
        if row.ground_truth_label not in ELIGIBLE_LABELS:
            continue
        eligible += 1
        if row.ground_truth_label is GroundTruthLabel.POSITIVE:
            positive_total += 1
        else:
            negative_total += 1
        if row.prediction is PredictionDecision.ABSTAIN:
            abstained += 1
        else:
            classified += 1
    return CoverageCounts(
        eligible=eligible,
        classified=classified,
        abstained=abstained,
        positive_total=positive_total,
        negative_total=negative_total,
        excluded=len(rows) - eligible,
    )


def compute_rates(matrix: ConfusionMatrix, coverage: CoverageCounts) -> MetricSet:
    if matrix.classified != coverage.classified:
        raise ValueError("matrix classified count must equal coverage classified count.")
    if matrix.tp + matrix.fn > coverage.positive_total:
        raise ValueError("matrix positive labels exceed coverage positive_total.")
    if matrix.fp + matrix.tn > coverage.negative_total:
        raise ValueError("matrix negative labels exceed coverage negative_total.")
    tp = matrix.tp
    fp = matrix.fp
    tn = matrix.tn
    fn = matrix.fn
    recall = tp / (tp + fn) if tp + fn > 0 else None
    precision = tp / (tp + fp) if tp + fp > 0 else None
    false_positive_rate = fp / (fp + tn) if fp + tn > 0 else None
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn > 0 else None
    specificity = tn / (tn + fp) if tn + fp > 0 else None
    accuracy = (tp + tn) / matrix.classified if matrix.classified > 0 else None
    coverage_value = coverage.classified / coverage.eligible if coverage.eligible > 0 else None
    abstention_rate = coverage.abstained / coverage.eligible if coverage.eligible > 0 else None
    conservative_recall = tp / coverage.positive_total if coverage.positive_total > 0 else None
    return MetricSet(
        confusion=matrix,
        coverage_counts=coverage,
        recall=recall,
        precision=precision,
        false_positive_rate=false_positive_rate,
        f1=f1,
        specificity=specificity,
        accuracy=accuracy,
        coverage=coverage_value,
        abstention_rate=abstention_rate,
        conservative_recall=conservative_recall,
    )


def metric_set(rows: Sequence[EvaluationRow]) -> MetricSet:
    return compute_rates(confusion_matrix(rows), coverage_counts(rows))


def filter_rows(
    rows: Sequence[EvaluationRow],
    *,
    split: str | None = None,
    family_id: str | None = None,
    method: MethodId | str | None = None,
    subgroup: Subgroup | str = Subgroup.ALL,
) -> tuple[EvaluationRow, ...]:
    try:
        subgroup_value = Subgroup(str(subgroup))
    except ValueError as exc:
        raise ValueError(f"Unknown subgroup: {subgroup!r}") from exc
    method_value = _coerce_method(method) if method is not None else None
    selected: list[EvaluationRow] = []
    for row in rows:
        if not isinstance(row, EvaluationRow):
            raise ValueError("rows must contain EvaluationRow values.")
        if split is not None and row.split != split:
            continue
        if family_id is not None and row.family_id != family_id:
            continue
        if method_value is not None and row.method is not method_value:
            continue
        if subgroup_value is Subgroup.SILENT_REGRESSION and not row.is_silent_regression:
            continue
        if subgroup_value is Subgroup.SAFE_EDITS and not row.is_safe_edit:
            continue
        selected.append(row)
    return tuple(selected)


def wilson_interval(
    successes: int,
    total: int,
    z: float = 1.95996398454,
) -> tuple[float, float] | None:
    if not isinstance(successes, int) or isinstance(successes, bool):
        raise ValueError("successes must be an integer.")
    if not isinstance(total, int) or isinstance(total, bool):
        raise ValueError("total must be an integer.")
    if total < 0 or successes < 0 or successes > total:
        raise ValueError("successes must be between 0 and total.")
    if not isinstance(z, (int, float)) or isinstance(z, bool) or not math.isfinite(z) or z <= 0:
        raise ValueError("z must be a positive finite number.")
    if total == 0:
        return None
    p = successes / total
    z_squared = z * z
    denominator = 1.0 + z_squared / total
    center = (p + z_squared / (2.0 * total)) / denominator
    margin = z * math.sqrt((p * (1.0 - p) + z_squared / (4.0 * total)) / total) / denominator
    lower = max(0.0, min(center - margin, p))
    upper = min(1.0, max(center + margin, p))
    return (lower, upper)


def _normalize_statistic(statistic: str) -> str:
    if not isinstance(statistic, str):
        raise ValueError("statistic must be a string.")
    normalized = STATISTIC_ALIASES.get(statistic, statistic)
    if normalized not in STATISTIC_NAMES:
        raise ValueError(f"Unknown statistic: {statistic!r}")
    return normalized


def _paired_metric_set(rows: Sequence[PairedPrediction], side: str) -> MetricSet:
    tp = fp = tn = fn = 0
    eligible = classified = abstained = positive_total = negative_total = 0
    for row in rows:
        if row.ground_truth_label not in ELIGIBLE_LABELS:
            continue
        eligible += 1
        if row.ground_truth_label is GroundTruthLabel.POSITIVE:
            positive_total += 1
        else:
            negative_total += 1
        prediction = row.first_prediction if side == "first" else row.second_prediction
        if prediction is PredictionDecision.ABSTAIN:
            abstained += 1
            continue
        classified += 1
        truth_positive = row.ground_truth_label is GroundTruthLabel.POSITIVE
        predicted_positive = prediction is PredictionDecision.POSITIVE
        if truth_positive and predicted_positive:
            tp += 1
        elif truth_positive and not predicted_positive:
            fn += 1
        elif not truth_positive and predicted_positive:
            fp += 1
        else:
            tn += 1
    matrix = ConfusionMatrix(tp=tp, fp=fp, tn=tn, fn=fn)
    coverage = CoverageCounts(
        eligible=eligible,
        classified=classified,
        abstained=abstained,
        positive_total=positive_total,
        negative_total=negative_total,
    )
    return compute_rates(matrix, coverage)


def _metric_value(metrics: MetricSet, statistic: str) -> float | None:
    values: dict[str, float | None] = {
        "recall": metrics.recall,
        "precision": metrics.precision,
        "false_positive_rate": metrics.false_positive_rate,
        "accuracy": metrics.accuracy,
        "f1": metrics.f1,
        "specificity": metrics.specificity,
        "conservative_recall": metrics.conservative_recall,
    }
    return values[statistic]


def _statistic_value(
    rows: Sequence[PairedPrediction],
    statistic: str,
    side: str,
) -> float | None:
    return _metric_value(_paired_metric_set(rows, side), statistic)


def _percentile(sorted_values: Sequence[float], fraction: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = (len(sorted_values) - 1) * fraction
    lower_index = math.floor(position)
    upper_index = math.ceil(position)
    if lower_index == upper_index:
        return sorted_values[lower_index]
    weight = position - lower_index
    return sorted_values[lower_index] * (1.0 - weight) + sorted_values[upper_index] * weight


def paired_cluster_bootstrap(
    rows: Sequence[PairedPrediction],
    statistic: str,
    n_resamples: int,
    seed: int,
) -> Interval:
    items = list(rows)
    if not items:
        raise ValueError("rows must be non-empty.")
    for row in items:
        if not isinstance(row, PairedPrediction):
            raise ValueError("rows must contain PairedPrediction values.")
    if not isinstance(n_resamples, int) or isinstance(n_resamples, bool) or n_resamples < 1:
        raise ValueError("n_resamples must be a positive integer.")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ValueError("seed must be an integer.")
    normalized_statistic = _normalize_statistic(statistic)
    first_method = items[0].first_method
    second_method = items[0].second_method
    if any(
        row.first_method is not first_method or row.second_method is not second_method
        for row in items
    ):
        raise ValueError("All rows must pair the same two methods.")
    clusters: dict[str, list[PairedPrediction]] = defaultdict(list)
    for row in items:
        clusters[row.family_id].append(row)
    cluster_rows = [clusters[key] for key in sorted(clusters)]
    first_point = _statistic_value(items, normalized_statistic, "first")
    second_point = _statistic_value(items, normalized_statistic, "second")
    if first_point is None or second_point is None:
        return Interval(
            lower=None,
            upper=None,
            point_estimate=None,
            method="paired_cluster_bootstrap",
            replicates=n_resamples,
            clusters=len(cluster_rows),
            seed=seed,
            statistic=normalized_statistic,
            defined_replicates=0,
        )
    point_estimate = first_point - second_point
    rng = random.Random(seed)
    differences: list[float] = []
    for _ in range(n_resamples):
        sampled: list[PairedPrediction] = []
        for _ in range(len(cluster_rows)):
            sampled.extend(cluster_rows[rng.randrange(len(cluster_rows))])
        first_value = _statistic_value(sampled, normalized_statistic, "first")
        second_value = _statistic_value(sampled, normalized_statistic, "second")
        if first_value is None or second_value is None:
            continue
        differences.append(first_value - second_value)
    if not differences:
        return Interval(
            lower=None,
            upper=None,
            point_estimate=point_estimate,
            method="paired_cluster_bootstrap",
            replicates=n_resamples,
            clusters=len(cluster_rows),
            seed=seed,
            statistic=normalized_statistic,
            defined_replicates=0,
        )
    differences.sort()
    return Interval(
        lower=_percentile(differences, 0.025),
        upper=_percentile(differences, 0.975),
        point_estimate=point_estimate,
        method="paired_cluster_bootstrap",
        replicates=n_resamples,
        clusters=len(cluster_rows),
        seed=seed,
        statistic=normalized_statistic,
        defined_replicates=len(differences),
    )


def build_paired_predictions(
    rows: Sequence[EvaluationRow],
    first_method: MethodId | str,
    second_method: MethodId | str,
) -> tuple[PairedPrediction, ...]:
    first_id = _coerce_method(first_method)
    second_id = _coerce_method(second_method)
    first_rows = {
        row.comparison_id: row
        for row in rows
        if isinstance(row, EvaluationRow) and row.method is first_id
    }
    second_rows = {
        row.comparison_id: row
        for row in rows
        if isinstance(row, EvaluationRow) and row.method is second_id
    }
    if set(first_rows) != set(second_rows):
        raise ValueError("Methods must cover identical comparison IDs.")
    paired: list[PairedPrediction] = []
    for comparison_id in sorted(first_rows):
        first_row = first_rows[comparison_id]
        second_row = second_rows[comparison_id]
        if (
            first_row.family_id != second_row.family_id
            or first_row.ground_truth_label != second_row.ground_truth_label
        ):
            raise ValueError("Paired rows must agree on family and ground truth label.")
        paired.append(
            PairedPrediction(
                comparison_id=comparison_id,
                family_id=first_row.family_id,
                ground_truth_label=first_row.ground_truth_label,
                first_method=first_id,
                first_prediction=first_row.prediction,
                second_method=second_id,
                second_prediction=second_row.prediction,
            )
        )
    return tuple(paired)
