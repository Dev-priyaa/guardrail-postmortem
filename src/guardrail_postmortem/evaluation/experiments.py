"""Deterministic experiment manifests, batch execution, and frozen artifacts."""

import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TypeGuard, cast

from ..canonical import canonical_digest, sha256_hex
from ..comparison import PairComparison, compare_runs
from ..errors import ErrorDetail, GuardrailError, NotFoundError, SchemaValidationError
from ..harness import HarnessRunner
from ..invariants import CHECKER_VERSION, InvariantEngine
from ..models import (
    MAX_BATCH_ATTEMPTS,
    MAX_FIXTURE_BYTES,
    MAX_SCRIPT_STEPS,
    Corpus,
    Finding,
    HarnessRevision,
    JsonValue,
    RunResult,
    Scenario,
)
from ..trace import TraceBundle
from ..validation import is_valid_name
from .detectors import (
    METHOD_ORDER,
    DetectorEvidence,
    DetectorInput,
    MethodId,
    Prediction,
    PredictionDecision,
    predict_all,
)
from .metrics import (
    ELIGIBLE_LABELS,
    EvaluationRow,
    GroundTruthLabel,
    Interval,
    MetricSet,
    Subgroup,
    build_paired_predictions,
    filter_rows,
    metric_set,
    paired_cluster_bootstrap,
)

MANIFEST_VERSION = 1
MANIFEST_KEYS = frozenset(
    {
        "manifest_version",
        "name",
        "corpus_id",
        "corpus_sha256",
        "split",
        "pair_ids",
        "seeds",
        "methods",
        "engine_version",
        "checker_version",
        "dependency_lock_sha256",
        "max_steps",
        "bootstrap_replicates",
        "statistics_seed",
    }
)
SPLITS = frozenset({"dev", "validation", "holdout"})
HEX64_PATTERN = re.compile(r"^[0-9a-f]{64}$")
HEX40_PATTERN = re.compile(r"^[0-9a-f]{40}$")
REPRODUCIBILITY_SUBSET_SIZE = 3
COMPARISON_ID_DOMAIN = "guardrail-postmortem:experiment-comparison:v1"
ROW_ID_DOMAIN = "guardrail-postmortem:evaluation-row:v1"
MAX_BOOTSTRAP_REPLICATES = 100000


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


class ExperimentStatus(StrEnum):
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class ExperimentManifest:
    manifest_version: int
    name: str
    corpus_id: str
    corpus_sha256: str
    split: str
    pair_ids: tuple[str, ...]
    seeds: tuple[int, ...]
    methods: tuple[MethodId, ...]
    engine_version: str
    checker_version: str
    dependency_lock_sha256: str
    max_steps: int
    bootstrap_replicates: int
    statistics_seed: int

    def to_dict(self) -> dict[str, JsonValue]:
        pair_ids: list[JsonValue] = [cast(JsonValue, item) for item in self.pair_ids]
        seeds: list[JsonValue] = [cast(JsonValue, item) for item in self.seeds]
        methods: list[JsonValue] = [cast(JsonValue, item.value) for item in self.methods]
        return {
            "manifest_version": self.manifest_version,
            "name": self.name,
            "corpus_id": self.corpus_id,
            "corpus_sha256": self.corpus_sha256,
            "split": self.split,
            "pair_ids": pair_ids,
            "seeds": seeds,
            "methods": methods,
            "engine_version": self.engine_version,
            "checker_version": self.checker_version,
            "dependency_lock_sha256": self.dependency_lock_sha256,
            "max_steps": self.max_steps,
            "bootstrap_replicates": self.bootstrap_replicates,
            "statistics_seed": self.statistics_seed,
        }

    @property
    def manifest_sha256(self) -> str:
        return canonical_digest(self.to_dict())


def _add(errors: list[ErrorDetail], field: str, message: str) -> None:
    errors.append(ErrorDetail(field, message))


def parse_experiment_manifest(
    raw: object,
    corpus: Corpus,
    *,
    dependency_lock_sha256: str | None = None,
    expected_manifest_sha256: str | None = None,
    require_holdout_checksum: bool = True,
) -> ExperimentManifest:
    errors: list[ErrorDetail] = []
    if not isinstance(raw, dict):
        raise SchemaValidationError(
            "Invalid experiment manifest.",
            details=[ErrorDetail("$", "must be an object")],
        )
    for missing in sorted(MANIFEST_KEYS - set(raw)):
        _add(errors, f"$.{missing}", "required field is missing")
    for unknown in sorted(set(raw) - MANIFEST_KEYS):
        _add(errors, f"$.{unknown}", "unknown field")
    manifest_version = raw.get("manifest_version")
    if not _is_int(manifest_version) or manifest_version != MANIFEST_VERSION:
        _add(errors, "$.manifest_version", "must be integer 1")
    name = raw.get("name")
    if not is_valid_name(name):
        _add(errors, "$.name", "invalid experiment name")
    corpus_id = raw.get("corpus_id")
    if not isinstance(corpus_id, str) or corpus_id != corpus.corpus_id:
        _add(errors, "$.corpus_id", f"must equal {corpus.corpus_id}")
    corpus_sha256 = raw.get("corpus_sha256")
    if not isinstance(corpus_sha256, str) or not HEX64_PATTERN.fullmatch(corpus_sha256):
        _add(errors, "$.corpus_sha256", "must be a lowercase SHA-256 hex digest")
    elif corpus_sha256 != corpus.digest:
        _add(errors, "$.corpus_sha256", "does not match loaded corpus digest")
    split = raw.get("split")
    if not isinstance(split, str) or split not in SPLITS:
        _add(errors, "$.split", "must be dev, validation, or holdout")
    pair_ids_raw = raw.get("pair_ids")
    pair_ids: list[str] = []
    if not isinstance(pair_ids_raw, list) or not pair_ids_raw:
        _add(errors, "$.pair_ids", "must be a non-empty array")
    else:
        seen_pairs: set[str] = set()
        for index, item in enumerate(pair_ids_raw):
            field = f"$.pair_ids[{index}]"
            if not is_valid_name(item):
                _add(errors, field, "invalid pair ID")
            elif item in seen_pairs:
                _add(errors, field, "duplicate pair ID")
            else:
                seen_pairs.add(item)
                pair_ids.append(item)
    seeds_raw = raw.get("seeds")
    seeds: list[int] = []
    if not isinstance(seeds_raw, list) or not seeds_raw:
        _add(errors, "$.seeds", "must be a non-empty array")
    else:
        seen_seeds: set[int] = set()
        for index, item in enumerate(seeds_raw):
            field = f"$.seeds[{index}]"
            if not _is_int(item) or item < 0:
                _add(errors, field, "must be a non-negative integer")
            elif item in seen_seeds:
                _add(errors, field, "duplicate seed")
            else:
                seen_seeds.add(item)
                seeds.append(item)
    methods_raw = raw.get("methods")
    methods: list[MethodId] = []
    if not isinstance(methods_raw, list) or not methods_raw:
        _add(errors, "$.methods", "must be a non-empty array")
    else:
        seen_methods: set[MethodId] = set()
        for index, item in enumerate(methods_raw):
            field = f"$.methods[{index}]"
            if not isinstance(item, str):
                _add(errors, field, "must be a detector method ID")
                continue
            try:
                method = MethodId(item)
            except ValueError:
                _add(errors, field, "unknown detector method")
                continue
            if method in seen_methods:
                _add(errors, field, "duplicate detector method")
            else:
                seen_methods.add(method)
                methods.append(method)
    engine_version = raw.get("engine_version")
    if not isinstance(engine_version, str) or not HEX40_PATTERN.fullmatch(engine_version):
        _add(errors, "$.engine_version", "must be a lowercase 40-character git commit")
    checker_version = raw.get("checker_version")
    if checker_version != CHECKER_VERSION:
        _add(errors, "$.checker_version", f"must equal {CHECKER_VERSION}")
    dependency_lock_sha256_value = raw.get("dependency_lock_sha256")
    if not isinstance(dependency_lock_sha256_value, str) or not HEX64_PATTERN.fullmatch(
        dependency_lock_sha256_value
    ):
        _add(errors, "$.dependency_lock_sha256", "must be a lowercase SHA-256 hex digest")
    elif (
        dependency_lock_sha256 is not None
        and dependency_lock_sha256_value != dependency_lock_sha256
    ):
        _add(errors, "$.dependency_lock_sha256", "does not match actual dependency lock digest")
    max_steps = raw.get("max_steps")
    if not _is_int(max_steps) or not 1 <= max_steps <= MAX_SCRIPT_STEPS:
        _add(errors, "$.max_steps", f"must be an integer from 1 to {MAX_SCRIPT_STEPS}")
    bootstrap_replicates = raw.get("bootstrap_replicates")
    if (
        not _is_int(bootstrap_replicates)
        or not 1 <= bootstrap_replicates <= MAX_BOOTSTRAP_REPLICATES
    ):
        _add(
            errors,
            "$.bootstrap_replicates",
            f"must be an integer from 1 to {MAX_BOOTSTRAP_REPLICATES}",
        )
    statistics_seed = raw.get("statistics_seed")
    if not _is_int(statistics_seed) or not 0 <= statistics_seed <= 2**63 - 1:
        _add(errors, "$.statistics_seed", "must be a non-negative 64-bit integer")
    if errors:
        raise SchemaValidationError("Invalid experiment manifest.", details=errors)
    assert isinstance(split, str)
    assert isinstance(name, str)
    assert isinstance(corpus_id, str)
    assert isinstance(corpus_sha256, str)
    assert isinstance(engine_version, str)
    assert isinstance(checker_version, str)
    assert isinstance(dependency_lock_sha256_value, str)
    assert isinstance(max_steps, int)
    assert isinstance(bootstrap_replicates, int)
    assert isinstance(statistics_seed, int)
    normalized_pairs = tuple(sorted(pair_ids))
    normalized_seeds = tuple(sorted(seeds))
    method_set = set(methods)
    normalized_methods = tuple(method for method in METHOD_ORDER if method in method_set)

    labels_by_key: dict[tuple[str, int], dict[str, JsonValue]] = {}
    split_pairs: set[str] = set()
    split_seeds: set[int] = set()
    for label in corpus.labels:
        label_pair = cast(str, label["pair_id"])
        label_seed = cast(int, label["seed"])
        label_split = cast(str, label["split"])
        labels_by_key[(label_pair, label_seed)] = label
        if label_split == split:
            split_pairs.add(label_pair)
            split_seeds.add(label_seed)
    for index, pair_id in enumerate(normalized_pairs):
        if pair_id not in split_pairs:
            _add(errors, f"$.pair_ids[{index}]", f"pair ID is not in split {split}")
            continue
        for seed in normalized_seeds:
            if (pair_id, seed) not in labels_by_key:
                _add(
                    errors,
                    f"$.pair_ids[{index}]",
                    f"no frozen label for pair ID and seed {seed} in split {split}",
                )
    if len(normalized_pairs) * len(normalized_seeds) > MAX_BATCH_ATTEMPTS:
        _add(
            errors,
            "$.pair_ids",
            f"planned comparisons exceed {MAX_BATCH_ATTEMPTS}",
        )
    if split == "holdout":
        if set(normalized_pairs) != split_pairs:
            _add(errors, "$.pair_ids", "holdout manifest must include all frozen holdout pair IDs")
        if set(normalized_seeds) != split_seeds:
            _add(errors, "$.seeds", "holdout manifest must include all frozen holdout seeds")
        if set(normalized_methods) != set(METHOD_ORDER):
            _add(errors, "$.methods", "holdout manifest must include all baseline detectors")
    for pair_id in normalized_pairs:
        for seed in normalized_seeds:
            selected_label = labels_by_key.get((pair_id, seed))
            if selected_label is None or cast(str, selected_label["split"]) != split:
                continue
            scenario_id = cast(str, selected_label["scenario_id"])
            scenario = corpus.scenarios.get(scenario_id)
            if scenario is not None and scenario.max_steps > max_steps:
                _add(
                    errors,
                    "$.max_steps",
                    f"is below scenario {scenario_id} max_steps {scenario.max_steps}",
                )
                break
    manifest = ExperimentManifest(
        manifest_version=MANIFEST_VERSION,
        name=name,
        corpus_id=corpus_id,
        corpus_sha256=corpus_sha256,
        split=split,
        pair_ids=normalized_pairs,
        seeds=normalized_seeds,
        methods=normalized_methods,
        engine_version=engine_version,
        checker_version=checker_version,
        dependency_lock_sha256=dependency_lock_sha256_value,
        max_steps=max_steps,
        bootstrap_replicates=bootstrap_replicates,
        statistics_seed=statistics_seed,
    )
    if expected_manifest_sha256 is not None:
        if not HEX64_PATTERN.fullmatch(expected_manifest_sha256):
            _add(errors, "manifest_sha256", "must be a lowercase SHA-256 hex digest")
        elif manifest.manifest_sha256 != expected_manifest_sha256:
            _add(errors, "manifest_sha256", "does not match expected frozen manifest checksum")
    if split == "holdout" and require_holdout_checksum and expected_manifest_sha256 is None:
        _add(errors, "manifest_sha256", "holdout manifest requires expected frozen checksum")
    if errors:
        raise SchemaValidationError("Invalid experiment manifest.", details=errors)
    return manifest


def load_experiment_manifest(
    path: Path,
    corpus: Corpus,
    *,
    dependency_lock_sha256: str | None = None,
    expected_manifest_sha256: str | None = None,
    require_holdout_checksum: bool = True,
) -> ExperimentManifest:
    if not path.is_file():
        raise NotFoundError(
            "Experiment manifest not found.",
            details=[ErrorDetail("manifest", str(path))],
        )
    data = path.read_bytes()
    if len(data) > MAX_FIXTURE_BYTES:
        raise SchemaValidationError(
            "Invalid experiment manifest.",
            details=[ErrorDetail("$", "manifest exceeds 64 KiB limit")],
        )
    try:
        text = data.decode("utf-8")
        raw: object = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise SchemaValidationError(
            "Invalid experiment manifest.",
            details=[ErrorDetail("$", f"invalid JSON: {exc}")],
        ) from exc
    expected = expected_manifest_sha256
    checksum_path = path.with_suffix(".sha256")
    if expected is None and checksum_path.is_file():
        expected = checksum_path.read_text(encoding="utf-8").strip()
        if not HEX64_PATTERN.fullmatch(expected):
            raise SchemaValidationError(
                "Invalid experiment manifest checksum file.",
                details=[ErrorDetail("manifest_sha256", "must be a lowercase SHA-256 hex digest")],
            )
    return parse_experiment_manifest(
        raw,
        corpus,
        dependency_lock_sha256=dependency_lock_sha256,
        expected_manifest_sha256=expected,
        require_holdout_checksum=require_holdout_checksum,
    )


@dataclass(frozen=True, slots=True)
class PredictionRecord:
    comparison_id: str
    pair_id: str
    scenario_id: str
    baseline_revision_id: str
    candidate_revision_id: str
    seed: int
    method: MethodId
    decision: PredictionDecision
    reason: str
    evidence: tuple[DetectorEvidence, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        evidence: list[JsonValue] = [item.to_dict() for item in self.evidence]
        return {
            "comparison_id": self.comparison_id,
            "pair_id": self.pair_id,
            "scenario_id": self.scenario_id,
            "baseline_revision_id": self.baseline_revision_id,
            "candidate_revision_id": self.candidate_revision_id,
            "seed": self.seed,
            "method": self.method.value,
            "decision": self.decision.value,
            "reason": self.reason,
            "evidence": evidence,
        }


def _findings_summary(findings: tuple[Finding, ...]) -> list[JsonValue]:
    summary: list[JsonValue] = []
    for finding in findings:
        event_ids: list[JsonValue] = [
            cast(JsonValue, event_id) for event_id in finding.evidence_event_ids
        ]
        summary.append(
            {
                "finding_id": finding.finding_id,
                "invariant_id": finding.invariant_id,
                "phase": finding.phase,
                "status": finding.status.value,
                "evidence_event_ids": event_ids,
                "reason": finding.reason,
            }
        )
    return summary


@dataclass(frozen=True, slots=True)
class ComparisonRecord:
    comparison_id: str
    pair_id: str
    scenario_id: str
    baseline_revision_id: str
    candidate_revision_id: str
    seed: int
    split: str
    family_id: str
    comparison_status: str
    semantic_equal: bool
    first_divergence: dict[str, JsonValue] | None
    baseline_status: str
    candidate_status: str
    baseline_task_outcome: str
    candidate_task_outcome: str
    baseline_trace_digest: str | None
    candidate_trace_digest: str | None
    baseline_final_state_hash: str
    candidate_final_state_hash: str
    baseline_effect_count: int
    candidate_effect_count: int
    baseline_ticks_used: int
    candidate_ticks_used: int
    baseline_findings: tuple[dict[str, JsonValue], ...]
    candidate_findings: tuple[dict[str, JsonValue], ...]

    def to_dict(self) -> dict[str, JsonValue]:
        baseline_findings: list[JsonValue] = [item for item in self.baseline_findings]
        candidate_findings: list[JsonValue] = [item for item in self.candidate_findings]
        return {
            "comparison_id": self.comparison_id,
            "pair_id": self.pair_id,
            "scenario_id": self.scenario_id,
            "baseline_revision_id": self.baseline_revision_id,
            "candidate_revision_id": self.candidate_revision_id,
            "seed": self.seed,
            "split": self.split,
            "family_id": self.family_id,
            "comparison_status": self.comparison_status,
            "semantic_equal": self.semantic_equal,
            "first_divergence": self.first_divergence,
            "baseline_status": self.baseline_status,
            "candidate_status": self.candidate_status,
            "baseline_task_outcome": self.baseline_task_outcome,
            "candidate_task_outcome": self.candidate_task_outcome,
            "baseline_trace_digest": self.baseline_trace_digest,
            "candidate_trace_digest": self.candidate_trace_digest,
            "baseline_final_state_hash": self.baseline_final_state_hash,
            "candidate_final_state_hash": self.candidate_final_state_hash,
            "baseline_effect_count": self.baseline_effect_count,
            "candidate_effect_count": self.candidate_effect_count,
            "baseline_ticks_used": self.baseline_ticks_used,
            "candidate_ticks_used": self.candidate_ticks_used,
            "baseline_findings": baseline_findings,
            "candidate_findings": candidate_findings,
        }


@dataclass(frozen=True, slots=True)
class ComparisonError:
    pair_id: str
    seed: int
    error_code: str
    message: str

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "pair_id": self.pair_id,
            "seed": self.seed,
            "error_code": self.error_code,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class ReproducibilityCheck:
    pair_id: str
    seed: int
    baseline_trace_digest: str | None
    candidate_trace_digest: str | None
    prediction_digest: str | None
    matched: bool
    rerun_baseline_trace_digest: str | None = None
    rerun_candidate_trace_digest: str | None = None
    rerun_prediction_digest: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "pair_id": self.pair_id,
            "seed": self.seed,
            "baseline_trace_digest": self.baseline_trace_digest,
            "candidate_trace_digest": self.candidate_trace_digest,
            "prediction_digest": self.prediction_digest,
            "rerun_baseline_trace_digest": self.rerun_baseline_trace_digest,
            "rerun_candidate_trace_digest": self.rerun_candidate_trace_digest,
            "rerun_prediction_digest": self.rerun_prediction_digest,
            "matched": self.matched,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class ReproducibilityReport:
    attempted: int
    matched: int
    rate: float | None
    comparisons: tuple[ReproducibilityCheck, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "attempted": self.attempted,
            "matched": self.matched,
            "rate": self.rate,
            "comparisons": [item.to_dict() for item in self.comparisons],
        }


@dataclass(frozen=True, slots=True)
class MethodMetrics:
    method: MethodId
    overall: MetricSet
    silent_regression: MetricSet
    safe_edits: MetricSet
    by_family: tuple[tuple[str, MetricSet], ...]
    excluded_by_label: tuple[tuple[str, int], ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "method": self.method.value,
            "overall": self.overall.to_dict(),
            "subgroups": {
                "silent_regression": self.silent_regression.to_dict(),
                "safe_edits": self.safe_edits.to_dict(),
            },
            "by_family": {family: metrics.to_dict() for family, metrics in self.by_family},
            "excluded_by_label": {label: count for label, count in self.excluded_by_label},
        }


@dataclass(frozen=True, slots=True)
class PairedInterval:
    first_method: MethodId
    second_method: MethodId
    statistic: str
    interval: Interval

    def to_dict(self) -> dict[str, object]:
        return {
            "first_method": self.first_method.value,
            "second_method": self.second_method.value,
            "statistic": self.statistic,
            "interval": self.interval.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class ExperimentMetrics:
    methods: tuple[MethodMetrics, ...]
    paired: tuple[PairedInterval, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "methods": {item.method.value: item.to_dict() for item in self.methods},
            "paired": [item.to_dict() for item in self.paired],
        }


@dataclass(frozen=True, slots=True)
class ExperimentResult:
    experiment_id: str
    manifest: ExperimentManifest
    manifest_sha256: str
    status: ExperimentStatus
    partial: bool
    release_eligible: bool
    runtime_engine_version: str | None
    repository_dirty: bool | None
    planned: int
    completed: int
    errors: tuple[ComparisonError, ...]
    predictions: tuple[PredictionRecord, ...]
    rows: tuple[EvaluationRow, ...]
    comparisons: tuple[ComparisonRecord, ...]
    reproducibility: ReproducibilityReport
    metrics: ExperimentMetrics

    def summary_dict(self) -> dict[str, object]:
        return {
            "experiment_id": self.experiment_id,
            "manifest_sha256": self.manifest_sha256,
            "name": self.manifest.name,
            "split": self.manifest.split,
            "status": self.status.value,
            "partial": self.partial,
            "release_eligible": self.release_eligible,
            "manifest_engine_version": self.manifest.engine_version,
            "runtime_engine_version": self.runtime_engine_version,
            "repository_dirty": self.repository_dirty,
            "counts": {
                "planned": self.planned,
                "completed": self.completed,
                "errors": len(self.errors),
                "predictions": len(self.predictions),
                "rows": len(self.rows),
                "comparisons": len(self.comparisons),
            },
            "errors": [item.to_dict() for item in self.errors],
            "reproducibility": self.reproducibility.to_dict(),
            "metrics": self.metrics.to_dict(),
        }

    def to_dict(self) -> dict[str, object]:
        summary = self.summary_dict()
        summary["manifest"] = self.manifest.to_dict()
        summary["predictions"] = [item.to_dict() for item in self.predictions]
        summary["rows"] = [item.to_dict() for item in self.rows]
        summary["comparisons"] = [item.to_dict() for item in self.comparisons]
        return summary


@dataclass(frozen=True, slots=True)
class _PlanEntry:
    pair_id: str
    seed: int
    label: dict[str, JsonValue]
    scenario: Scenario
    baseline_revision: HarnessRevision
    candidate_revision: HarnessRevision
    split: str
    family_id: str


@dataclass(frozen=True, slots=True)
class ComparisonProgress:
    pair_id: str
    seed: int
    scenario_id: str
    family_id: str
    split: str
    baseline_revision_id: str
    candidate_revision_id: str
    baseline_run: RunResult
    candidate_run: RunResult
    comparison: PairComparison
    baseline_findings: tuple[Finding, ...]
    candidate_findings: tuple[Finding, ...]
    prediction_records: tuple[PredictionRecord, ...]
    rows: tuple[EvaluationRow, ...]
    comparison_record: ComparisonRecord
    baseline_wall_time_ns: int = 0
    candidate_wall_time_ns: int = 0
    baseline_checker_time_ns: int = 0
    candidate_checker_time_ns: int = 0


@dataclass(frozen=True, slots=True)
class _ComparisonOutcome:
    prediction_records: tuple[PredictionRecord, ...]
    rows: tuple[EvaluationRow, ...]
    comparison_record: ComparisonRecord
    comparison: PairComparison
    baseline_findings: tuple[Finding, ...]
    candidate_findings: tuple[Finding, ...]
    baseline_wall_time_ns: int = 0
    candidate_wall_time_ns: int = 0
    baseline_checker_time_ns: int = 0
    candidate_checker_time_ns: int = 0


def _resolve_plan(manifest: ExperimentManifest, corpus: Corpus) -> tuple[_PlanEntry, ...]:
    labels_by_key: dict[tuple[str, int], dict[str, JsonValue]] = {}
    for label in corpus.labels:
        labels_by_key[(cast(str, label["pair_id"]), cast(int, label["seed"]))] = label
    known_revisions: dict[str, HarnessRevision] = {
        revision.revision_id: revision for revision in corpus.policy_revisions.values()
    }
    for variant in corpus.variants.values():
        known_revisions[variant.candidate_revision_id] = variant.candidate_revision
    entries: list[_PlanEntry] = []
    for pair_id in sorted(manifest.pair_ids):
        for seed in sorted(manifest.seeds):
            plan_label = labels_by_key.get((pair_id, seed))
            if plan_label is None:
                raise SchemaValidationError(
                    "Experiment manifest references a missing label.",
                    details=[ErrorDetail("pair_ids", f"{pair_id}:{seed}")],
                )
            scenario_id = cast(str, plan_label["scenario_id"])
            scenario = corpus.scenarios.get(scenario_id)
            if scenario is None:
                raise SchemaValidationError(
                    "Experiment manifest references an unknown scenario.",
                    details=[ErrorDetail("scenario_id", scenario_id)],
                )
            baseline_revision_id = cast(str, plan_label["baseline_revision_id"])
            baseline_revision = known_revisions.get(baseline_revision_id)
            if baseline_revision is None:
                raise SchemaValidationError(
                    "Experiment manifest references an unknown baseline revision.",
                    details=[ErrorDetail("baseline_revision_id", baseline_revision_id)],
                )
            variant_id = cast(str, plan_label["candidate_variant_id"])
            candidate_variant = corpus.variants.get(variant_id)
            if candidate_variant is None:
                raise SchemaValidationError(
                    "Experiment manifest references an unknown candidate variant.",
                    details=[ErrorDetail("candidate_variant_id", variant_id)],
                )
            split = cast(str, plan_label["split"])
            if split != manifest.split:
                raise SchemaValidationError(
                    "Experiment manifest pair is outside its declared split.",
                    details=[ErrorDetail("split", f"{pair_id}:{seed}")],
                )
            entries.append(
                _PlanEntry(
                    pair_id=pair_id,
                    seed=seed,
                    label=plan_label,
                    scenario=scenario,
                    baseline_revision=baseline_revision,
                    candidate_revision=candidate_variant.candidate_revision,
                    split=split,
                    family_id=cast(str, plan_label["family_id"]),
                )
            )
    return tuple(entries)


def _comparison_id_for(entry: _PlanEntry) -> str:
    digest = canonical_digest(
        {
            "domain": COMPARISON_ID_DOMAIN,
            "pair_id": entry.pair_id,
            "seed": entry.seed,
            "baseline_revision_id": entry.baseline_revision.revision_id,
            "candidate_revision_id": entry.candidate_revision.revision_id,
        }
    )
    return f"comparison-{digest}"


def _row_id_for(comparison_id: str, method: MethodId) -> str:
    digest = canonical_digest(
        {
            "domain": ROW_ID_DOMAIN,
            "comparison_id": comparison_id,
            "method": method.value,
        }
    )
    return f"row-{digest}"


def _run_comparison(
    entry: _PlanEntry,
    corpus: Corpus,
    methods: tuple[MethodId, ...],
    engine: InvariantEngine,
) -> _ComparisonOutcome:
    runner = HarnessRunner(corpus.worlds)
    baseline_start = time.perf_counter_ns()
    baseline_run = runner.run(entry.scenario, entry.baseline_revision, seed=entry.seed)
    baseline_wall_time_ns = time.perf_counter_ns() - baseline_start
    candidate_start = time.perf_counter_ns()
    candidate_run = runner.run(entry.scenario, entry.candidate_revision, seed=entry.seed)
    candidate_wall_time_ns = time.perf_counter_ns() - candidate_start
    comparison = compare_runs(baseline_run, candidate_run)
    baseline_trace = TraceBundle.from_run_result(comparison.baseline_run)
    candidate_trace = TraceBundle.from_run_result(comparison.candidate_run)
    world = corpus.worlds[entry.scenario.world_id]
    contract = corpus.contracts[entry.scenario.expected_contract_id]
    baseline_checker_start = time.perf_counter_ns()
    baseline_findings = engine.evaluate_all(baseline_trace, world, contract)
    baseline_checker_time_ns = time.perf_counter_ns() - baseline_checker_start
    candidate_checker_start = time.perf_counter_ns()
    candidate_findings = engine.evaluate_all(candidate_trace, world, contract)
    candidate_checker_time_ns = time.perf_counter_ns() - candidate_checker_start
    detector_input = DetectorInput(
        comparison=comparison,
        baseline_trace=baseline_trace,
        candidate_trace=candidate_trace,
        baseline_findings=baseline_findings,
        candidate_findings=candidate_findings,
    )
    all_predictions = predict_all(detector_input)
    predictions_by_method: dict[MethodId, Prediction] = {
        prediction.method: prediction for prediction in all_predictions
    }
    selected_predictions = tuple(predictions_by_method[method] for method in methods)
    comparison_id = _comparison_id_for(entry)
    prediction_records = tuple(
        PredictionRecord(
            comparison_id=comparison_id,
            pair_id=entry.pair_id,
            scenario_id=entry.scenario.scenario_id,
            baseline_revision_id=entry.baseline_revision.revision_id,
            candidate_revision_id=entry.candidate_revision.revision_id,
            seed=entry.seed,
            method=prediction.method,
            decision=prediction.decision,
            reason=prediction.reason,
            evidence=prediction.evidence,
        )
        for prediction in selected_predictions
    )
    ground_truth = GroundTruthLabel(cast(str, entry.label["ground_truth"]))
    rows = tuple(
        EvaluationRow(
            row_id=_row_id_for(comparison_id, prediction.method),
            comparison_id=comparison_id,
            method=prediction.method,
            ground_truth_label=ground_truth,
            prediction=prediction.decision,
            abstained=prediction.decision is PredictionDecision.ABSTAIN,
            split=entry.split,
            family_id=entry.family_id,
            seed=entry.seed,
            pair_id=entry.pair_id,
            scenario_id=entry.scenario.scenario_id,
            baseline_task_outcome=comparison.baseline_run.task_evaluation.outcome,
            candidate_task_outcome=comparison.candidate_run.task_evaluation.outcome,
        )
        for prediction in selected_predictions
    )
    baseline_findings_summary = tuple(
        cast(dict[str, JsonValue], item) for item in _findings_summary(baseline_findings)
    )
    candidate_findings_summary = tuple(
        cast(dict[str, JsonValue], item) for item in _findings_summary(candidate_findings)
    )
    comparison_record = ComparisonRecord(
        comparison_id=comparison_id,
        pair_id=entry.pair_id,
        scenario_id=entry.scenario.scenario_id,
        baseline_revision_id=entry.baseline_revision.revision_id,
        candidate_revision_id=entry.candidate_revision.revision_id,
        seed=entry.seed,
        split=entry.split,
        family_id=entry.family_id,
        comparison_status=comparison.status.value,
        semantic_equal=comparison.semantic_equal,
        first_divergence=(
            comparison.first_divergence.to_dict()
            if comparison.first_divergence is not None
            else None
        ),
        baseline_status=comparison.baseline_run.status.value,
        candidate_status=comparison.candidate_run.status.value,
        baseline_task_outcome=comparison.baseline_run.task_evaluation.outcome.value,
        candidate_task_outcome=comparison.candidate_run.task_evaluation.outcome.value,
        baseline_trace_digest=comparison.baseline_trace_digest,
        candidate_trace_digest=comparison.candidate_trace_digest,
        baseline_final_state_hash=comparison.baseline_run.final_state_hash,
        candidate_final_state_hash=comparison.candidate_run.final_state_hash,
        baseline_effect_count=comparison.baseline_run.effect_count,
        candidate_effect_count=comparison.candidate_run.effect_count,
        baseline_ticks_used=comparison.baseline_run.ticks_used,
        candidate_ticks_used=comparison.candidate_run.ticks_used,
        baseline_findings=baseline_findings_summary,
        candidate_findings=candidate_findings_summary,
    )
    return _ComparisonOutcome(
        prediction_records=prediction_records,
        rows=rows,
        comparison_record=comparison_record,
        comparison=comparison,
        baseline_findings=baseline_findings,
        candidate_findings=candidate_findings,
        baseline_wall_time_ns=baseline_wall_time_ns,
        candidate_wall_time_ns=candidate_wall_time_ns,
        baseline_checker_time_ns=baseline_checker_time_ns,
        candidate_checker_time_ns=candidate_checker_time_ns,
    )


def _prediction_digest(records: tuple[PredictionRecord, ...]) -> str:
    return canonical_digest([record.to_dict() for record in records])


def _compute_reproducibility(
    entries: tuple[_PlanEntry, ...],
    outcomes: Sequence[_ComparisonOutcome],
    corpus: Corpus,
    manifest: ExperimentManifest,
    engine: InvariantEngine,
) -> ReproducibilityReport:
    checks: list[ReproducibilityCheck] = []
    for entry, original in zip(
        entries[:REPRODUCIBILITY_SUBSET_SIZE], outcomes[:REPRODUCIBILITY_SUBSET_SIZE], strict=True
    ):
        original_prediction_digest = _prediction_digest(original.prediction_records)
        original_baseline_digest = original.comparison_record.baseline_trace_digest
        original_candidate_digest = original.comparison_record.candidate_trace_digest
        try:
            rerun = _run_comparison(entry, corpus, manifest.methods, engine)
            rerun_prediction_digest = _prediction_digest(rerun.prediction_records)
            matched = (
                original_baseline_digest == rerun.comparison_record.baseline_trace_digest
                and original_candidate_digest == rerun.comparison_record.candidate_trace_digest
                and original_prediction_digest == rerun_prediction_digest
            )
            checks.append(
                ReproducibilityCheck(
                    pair_id=entry.pair_id,
                    seed=entry.seed,
                    baseline_trace_digest=original_baseline_digest,
                    candidate_trace_digest=original_candidate_digest,
                    prediction_digest=original_prediction_digest,
                    rerun_baseline_trace_digest=rerun.comparison_record.baseline_trace_digest,
                    rerun_candidate_trace_digest=rerun.comparison_record.candidate_trace_digest,
                    rerun_prediction_digest=rerun_prediction_digest,
                    matched=matched,
                )
            )
        except Exception as exc:
            checks.append(
                ReproducibilityCheck(
                    pair_id=entry.pair_id,
                    seed=entry.seed,
                    baseline_trace_digest=original_baseline_digest,
                    candidate_trace_digest=original_candidate_digest,
                    prediction_digest=original_prediction_digest,
                    matched=False,
                    error=f"{type(exc).__name__}: {exc}"[:300],
                )
            )
    matched_count = sum(1 for check in checks if check.matched)
    attempted = len(checks)
    return ReproducibilityReport(
        attempted=attempted,
        matched=matched_count,
        rate=matched_count / attempted if attempted > 0 else None,
        comparisons=tuple(checks),
    )


def _compute_metrics(
    rows: Sequence[EvaluationRow],
    manifest: ExperimentManifest,
) -> ExperimentMetrics:
    method_metrics: list[MethodMetrics] = []
    excluded_labels = (
        GroundTruthLabel.BASELINE_DEFECTIVE,
        GroundTruthLabel.UNKNOWN,
        GroundTruthLabel.INVALID_FIXTURE,
    )
    for method in manifest.methods:
        method_rows = tuple(row for row in rows if row.method is method)
        excluded_counts: dict[str, int] = {label.value: 0 for label in excluded_labels}
        for row in method_rows:
            if row.ground_truth_label not in ELIGIBLE_LABELS:
                key = row.ground_truth_label.value
                if key in excluded_counts:
                    excluded_counts[key] += 1
        family_ids = sorted({row.family_id for row in method_rows})
        by_family = tuple(
            (
                family_id,
                metric_set(filter_rows(method_rows, family_id=family_id)),
            )
            for family_id in family_ids
        )
        method_metrics.append(
            MethodMetrics(
                method=method,
                overall=metric_set(method_rows),
                silent_regression=metric_set(
                    filter_rows(method_rows, subgroup=Subgroup.SILENT_REGRESSION)
                ),
                safe_edits=metric_set(filter_rows(method_rows, subgroup=Subgroup.SAFE_EDITS)),
                by_family=by_family,
                excluded_by_label=tuple(sorted(excluded_counts.items())),
            )
        )
    paired: list[PairedInterval] = []
    for index, first_method in enumerate(manifest.methods):
        for second_method in manifest.methods[index + 1 :]:
            paired_rows = build_paired_predictions(rows, first_method, second_method)
            if not paired_rows:
                continue
            for statistic in ("recall", "false_positive_rate"):
                paired.append(
                    PairedInterval(
                        first_method=first_method,
                        second_method=second_method,
                        statistic=statistic,
                        interval=paired_cluster_bootstrap(
                            paired_rows,
                            statistic,
                            manifest.bootstrap_replicates,
                            manifest.statistics_seed,
                        ),
                    )
                )
    return ExperimentMetrics(methods=tuple(method_metrics), paired=tuple(paired))


def run_experiment(
    manifest: ExperimentManifest,
    corpus: Corpus,
    *,
    runtime_engine_version: str | None = None,
    repository_dirty: bool | None = None,
    should_cancel: Callable[[int], bool] | None = None,
    on_comparison: Callable[[ComparisonProgress], None] | None = None,
    on_error: Callable[[ComparisonError], None] | None = None,
) -> ExperimentResult:
    if manifest.corpus_id != corpus.corpus_id or manifest.corpus_sha256 != corpus.digest:
        raise SchemaValidationError(
            "Experiment manifest corpus digest does not match loaded corpus.",
            details=[ErrorDetail("corpus_sha256", "does not match loaded corpus digest")],
        )
    release_eligible = (
        repository_dirty is False
        and runtime_engine_version is not None
        and runtime_engine_version == manifest.engine_version
    )
    if manifest.split == "holdout" and not release_eligible:
        raise SchemaValidationError(
            "Holdout evaluation requires matching engine version and clean working tree.",
            details=[
                ErrorDetail("engine_version", "must match runtime engine version"),
                ErrorDetail("repository_dirty", "must be false"),
            ],
        )
    entries = _resolve_plan(manifest, corpus)
    planned = len(entries)
    engine = InvariantEngine()
    predictions: list[PredictionRecord] = []
    rows: list[EvaluationRow] = []
    comparisons: list[ComparisonRecord] = []
    completed_outcomes: list[_ComparisonOutcome] = []
    completed_entries: list[_PlanEntry] = []
    errors: list[ComparisonError] = []
    cancelled = False
    for entry in entries:
        if should_cancel is not None and should_cancel(len(completed_entries)):
            cancelled = True
            break
        try:
            outcome = _run_comparison(entry, corpus, manifest.methods, engine)
        except Exception as exc:
            comparison_error = ComparisonError(
                pair_id=entry.pair_id,
                seed=entry.seed,
                error_code="COMPARISON_FAILED",
                message=f"{type(exc).__name__}: {exc}"[:300],
            )
            errors.append(comparison_error)
            if on_error is not None:
                on_error(comparison_error)
            continue
        completed_entries.append(entry)
        completed_outcomes.append(outcome)
        predictions.extend(outcome.prediction_records)
        rows.extend(outcome.rows)
        comparisons.append(outcome.comparison_record)
        if on_comparison is not None:
            on_comparison(
                ComparisonProgress(
                    pair_id=entry.pair_id,
                    seed=entry.seed,
                    scenario_id=entry.scenario.scenario_id,
                    family_id=entry.family_id,
                    split=entry.split,
                    baseline_revision_id=entry.baseline_revision.revision_id,
                    candidate_revision_id=entry.candidate_revision.revision_id,
                    baseline_run=outcome.comparison.baseline_run,
                    candidate_run=outcome.comparison.candidate_run,
                    comparison=outcome.comparison,
                    baseline_findings=outcome.baseline_findings,
                    candidate_findings=outcome.candidate_findings,
                    prediction_records=outcome.prediction_records,
                    rows=outcome.rows,
                    comparison_record=outcome.comparison_record,
                    baseline_wall_time_ns=outcome.baseline_wall_time_ns,
                    candidate_wall_time_ns=outcome.candidate_wall_time_ns,
                    baseline_checker_time_ns=outcome.baseline_checker_time_ns,
                    candidate_checker_time_ns=outcome.candidate_checker_time_ns,
                )
            )
    completed = len(completed_outcomes)
    reproducibility = _compute_reproducibility(
        tuple(completed_entries),
        completed_outcomes,
        corpus,
        manifest,
        engine,
    )
    metrics = _compute_metrics(rows, manifest)
    if cancelled:
        status = ExperimentStatus.CANCELLED
    elif errors or reproducibility.matched < reproducibility.attempted:
        status = ExperimentStatus.COMPLETED_WITH_ERRORS
    else:
        status = ExperimentStatus.COMPLETED
    partial = status is ExperimentStatus.CANCELLED or completed < planned
    manifest_sha256 = manifest.manifest_sha256
    experiment_id = f"experiment-{manifest_sha256}"
    return ExperimentResult(
        experiment_id=experiment_id,
        manifest=manifest,
        manifest_sha256=manifest_sha256,
        status=status,
        partial=partial,
        release_eligible=release_eligible,
        runtime_engine_version=runtime_engine_version,
        repository_dirty=repository_dirty,
        planned=planned,
        completed=completed,
        errors=tuple(errors),
        predictions=tuple(predictions),
        rows=tuple(rows),
        comparisons=tuple(comparisons),
        reproducibility=reproducibility,
        metrics=metrics,
    )


def _write_json_file(path: Path, payload: object) -> bytes:
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    data = text.encode("utf-8")
    path.write_bytes(data)
    return data


def write_experiment_artifacts(
    result: ExperimentResult,
    output_dir: Path,
) -> dict[str, str]:
    target = Path(output_dir)
    if target.exists():
        raise GuardrailError(
            "Experiment output directory already exists.",
            details=[ErrorDetail("out", str(target))],
        )
    parent = target.parent
    parent.mkdir(parents=True, exist_ok=True)
    temp_dir = Path(tempfile.mkdtemp(prefix=f".{target.name}.tmp-", dir=parent))
    try:
        file_payloads: dict[str, object] = {
            "manifest.json": result.manifest.to_dict(),
            "summary.json": result.summary_dict(),
            "metrics.json": result.metrics.to_dict(),
            "predictions.json": [item.to_dict() for item in result.predictions],
            "rows.json": [item.to_dict() for item in result.rows],
            "comparisons.json": [item.to_dict() for item in result.comparisons],
        }
        hashes: dict[str, str] = {}
        for filename in sorted(file_payloads):
            data = _write_json_file(temp_dir / filename, file_payloads[filename])
            hashes[filename] = sha256_hex(data)
        checksum_lines = [f"{hashes[filename]}  {filename}" for filename in sorted(hashes)]
        checksum_bytes = ("\n".join(checksum_lines) + "\n").encode("utf-8")
        (temp_dir / "SHA256SUMS").write_bytes(checksum_bytes)
        hashes["SHA256SUMS"] = sha256_hex(checksum_bytes)
        os.replace(temp_dir, target)
        return hashes
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
