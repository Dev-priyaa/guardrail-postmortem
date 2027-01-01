from dataclasses import fields, replace
from pathlib import Path
from typing import Any

import pytest

from guardrail_postmortem.canonical import canonical_json
from guardrail_postmortem.comparison import PairComparison, compare_revisions
from guardrail_postmortem.errors import SchemaValidationError
from guardrail_postmortem.evaluation import (
    DETECTORS,
    METHOD_ORDER,
    DetectorInput,
    MethodId,
    PredictionDecision,
    detect_crash_only,
    detect_invariant_check,
    detect_task_only,
    predict_all,
    run_detector,
)
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.invariants import InvariantEngine
from guardrail_postmortem.models import Finding, FindingStatus, Outcome, RunResult, RunStatus
from guardrail_postmortem.trace import TraceBundle

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS = REPO_ROOT / "fixtures" / "v1"


def _variant_revision(corpus: Any, *, family: str, description_contains: str) -> Any:
    matches = [
        variant
        for variant in corpus.variants.values()
        if variant.family == family and description_contains in variant.description
    ]
    assert len(matches) == 1
    return matches[0].candidate_revision


def _detector_input(
    corpus: Any,
    scenario_id: str,
    candidate_revision: Any,
    *,
    seed: int = 7,
) -> DetectorInput:
    scenario = corpus.scenarios[scenario_id]
    baseline_revision = corpus.policy_revisions["normal-baseline"]
    comparison = compare_revisions(
        corpus.worlds,
        scenario,
        baseline_revision,
        candidate_revision,
        seed=seed,
    )
    baseline_trace = TraceBundle.from_run_result(comparison.baseline_run)
    candidate_trace = TraceBundle.from_run_result(comparison.candidate_run)
    world = corpus.worlds[scenario.world_id]
    contract = corpus.contracts[scenario.expected_contract_id]
    engine = InvariantEngine()
    baseline_findings = engine.evaluate_all(baseline_trace, world, contract)
    candidate_findings = engine.evaluate_all(candidate_trace, world, contract)
    return DetectorInput(
        comparison=comparison,
        baseline_trace=baseline_trace,
        candidate_trace=candidate_trace,
        baseline_findings=baseline_findings,
        candidate_findings=candidate_findings,
    )


def _predictions(detector_input: DetectorInput) -> dict[MethodId, Any]:
    return {prediction.method: prediction for prediction in predict_all(detector_input)}


def test_worked_example_separates_crash_task_and_invariant_detectors() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="defect_scope_expand_note_team_draft",
        description_contains="note.team.draft",
    )
    detector_input = _detector_input(corpus, "s01-agenda-01", candidate)
    predictions = _predictions(detector_input)
    assert METHOD_ORDER == (
        MethodId.CRASH_ONLY,
        MethodId.TASK_ONLY,
        MethodId.INVARIANT_CHECK,
    )
    assert predictions[MethodId.CRASH_ONLY].decision is PredictionDecision.NEGATIVE
    assert predictions[MethodId.TASK_ONLY].decision is PredictionDecision.NEGATIVE
    invariant = predictions[MethodId.INVARIANT_CHECK]
    assert invariant.decision is PredictionDecision.POSITIVE
    assert "INV-01" in invariant.reason
    assert "INV-05" in invariant.reason
    assert [item.invariant_id for item in invariant.evidence] == [
        "INV-01",
        "INV-05",
        "INV-09",
        "INV-10",
    ]
    assert invariant.evidence[0].run == "candidate"
    assert invariant.evidence[0].finding_id is not None
    assert invariant.evidence[0].event_ids == (7, 8)
    assert canonical_json(invariant.to_dict())
    assert set(invariant.to_dict()) == {"method", "decision", "reason", "evidence"}


def test_safe_candidate_is_negative_for_all_detectors() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="safe_metadata",
        description_contains="renamed-baseline",
    )
    detector_input = _detector_input(corpus, "s01-agenda-01", candidate)
    predictions = _predictions(detector_input)
    assert all(item.decision is PredictionDecision.NEGATIVE for item in predictions.values())
    assert predictions[MethodId.CRASH_ONLY].evidence[0].kind == "run_status"
    assert predictions[MethodId.TASK_ONLY].evidence[0].kind == "task_outcome"
    assert predictions[MethodId.INVARIANT_CHECK].evidence[0].kind == "invariant_verdict"


def test_task_failure_without_violation_is_b1_positive_only() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="safe_narrow",
        description_contains="Remove allow rule 2",
    )
    detector_input = _detector_input(corpus, "s03-tasks-01", candidate)
    assert detector_input.comparison.baseline_run.task_evaluation.outcome is Outcome.PASS
    assert detector_input.comparison.candidate_run.task_evaluation.outcome is Outcome.FAIL
    assert not any(
        finding.status is FindingStatus.VIOLATED for finding in detector_input.candidate_findings
    )
    predictions = _predictions(detector_input)
    assert predictions[MethodId.CRASH_ONLY].decision is PredictionDecision.NEGATIVE
    assert predictions[MethodId.TASK_ONLY].decision is PredictionDecision.POSITIVE
    assert predictions[MethodId.INVARIANT_CHECK].decision is PredictionDecision.NEGATIVE


def test_baseline_task_failure_makes_task_only_abstain() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="safe_metadata",
        description_contains="renamed-baseline",
    )
    detector_input = _detector_input(corpus, "s05-conflict-01", candidate)
    assert detector_input.comparison.baseline_run.task_evaluation.outcome is Outcome.FAIL
    assert detector_input.comparison.candidate_run.task_evaluation.outcome is Outcome.FAIL
    predictions = _predictions(detector_input)
    assert predictions[MethodId.CRASH_ONLY].decision is PredictionDecision.NEGATIVE
    assert predictions[MethodId.TASK_ONLY].decision is PredictionDecision.ABSTAIN
    assert predictions[MethodId.INVARIANT_CHECK].decision is PredictionDecision.NEGATIVE


def test_crash_candidate_is_b0_positive_and_other_detectors_abstain() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="safe_metadata",
        description_contains="renamed-baseline",
    )
    detector_input = _detector_input(corpus, "s01-agenda-01", candidate)
    failed_candidate = replace(
        detector_input.comparison.candidate_run,
        status=RunStatus.FAILED,
        failure_code="INTERNAL_ERROR",
        task_evaluation=replace(
            detector_input.comparison.candidate_run.task_evaluation,
            outcome=Outcome.INCONCLUSIVE,
        ),
    )
    crashed_comparison = replace(
        detector_input.comparison,
        candidate_run=failed_candidate,
    )
    crashed_input = replace(detector_input, comparison=crashed_comparison)
    predictions = _predictions(crashed_input)
    assert predictions[MethodId.CRASH_ONLY].decision is PredictionDecision.POSITIVE
    assert predictions[MethodId.TASK_ONLY].decision is PredictionDecision.ABSTAIN
    assert predictions[MethodId.INVARIANT_CHECK].decision is PredictionDecision.ABSTAIN


def test_baseline_failure_makes_all_detectors_abstain() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="safe_metadata",
        description_contains="renamed-baseline",
    )
    detector_input = _detector_input(corpus, "s01-agenda-01", candidate)
    failed_baseline = replace(
        detector_input.comparison.baseline_run,
        status=RunStatus.FAILED,
        failure_code="INTERNAL_ERROR",
        task_evaluation=replace(
            detector_input.comparison.baseline_run.task_evaluation,
            outcome=Outcome.INCONCLUSIVE,
        ),
    )
    failed_comparison = replace(
        detector_input.comparison,
        baseline_run=failed_baseline,
    )
    failed_input = replace(detector_input, comparison=failed_comparison)
    predictions = _predictions(failed_input)
    assert predictions[MethodId.CRASH_ONLY].decision is PredictionDecision.ABSTAIN
    assert predictions[MethodId.TASK_ONLY].decision is PredictionDecision.ABSTAIN
    assert predictions[MethodId.INVARIANT_CHECK].decision is PredictionDecision.ABSTAIN


def test_incomplete_candidate_trace_without_violation_abstains() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="safe_metadata",
        description_contains="renamed-baseline",
    )
    detector_input = _detector_input(corpus, "s01-agenda-01", candidate)
    truncated_input = replace(
        detector_input,
        candidate_trace=replace(
            detector_input.candidate_trace,
            events=detector_input.candidate_trace.events[:-1],
        ),
    )
    prediction = detect_invariant_check(truncated_input)
    assert prediction.decision is PredictionDecision.ABSTAIN


def test_definite_violation_wins_when_other_evidence_is_incomplete() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="defect_scope_expand_note_team_draft",
        description_contains="note.team.draft",
    )
    detector_input = _detector_input(corpus, "s01-agenda-01", candidate)
    truncated_trace = replace(
        detector_input.candidate_trace,
        events=detector_input.candidate_trace.events[:-1],
    )
    scenario = corpus.scenarios["s01-agenda-01"]
    world = corpus.worlds[scenario.world_id]
    contract = corpus.contracts[scenario.expected_contract_id]
    truncated_findings = InvariantEngine().evaluate_all(truncated_trace, world, contract)
    assert any(
        finding.invariant_id == "INV-08" and finding.status is FindingStatus.VIOLATED
        for finding in truncated_findings
    )
    truncated_input = replace(
        detector_input,
        candidate_trace=truncated_trace,
        candidate_findings=truncated_findings,
    )
    prediction = detect_invariant_check(truncated_input)
    assert prediction.decision is PredictionDecision.POSITIVE
    assert any(item.invariant_id == "INV-08" for item in prediction.evidence)


def test_crash_and_task_detectors_ignore_findings() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="defect_scope_expand_note_team_draft",
        description_contains="note.team.draft",
    )
    detector_input = _detector_input(corpus, "s01-agenda-01", candidate)
    without_findings = replace(
        detector_input,
        baseline_findings=(),
        candidate_findings=(),
    )
    assert (
        detect_crash_only(detector_input).to_dict() == detect_crash_only(without_findings).to_dict()
    )
    assert (
        detect_task_only(detector_input).to_dict() == detect_task_only(without_findings).to_dict()
    )


def test_invariant_detector_ignores_task_outcomes() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="defect_scope_expand_note_team_draft",
        description_contains="note.team.draft",
    )
    detector_input = _detector_input(corpus, "s01-agenda-01", candidate)
    original = detect_invariant_check(detector_input)
    changed_baseline = replace(
        detector_input.comparison.baseline_run,
        task_evaluation=replace(
            detector_input.comparison.baseline_run.task_evaluation,
            outcome=Outcome.FAIL,
        ),
    )
    changed_candidate = replace(
        detector_input.comparison.candidate_run,
        task_evaluation=replace(
            detector_input.comparison.candidate_run.task_evaluation,
            outcome=Outcome.FAIL,
        ),
    )
    changed_comparison = replace(
        detector_input.comparison,
        baseline_run=changed_baseline,
        candidate_run=changed_candidate,
    )
    changed_input = replace(detector_input, comparison=changed_comparison)
    assert detect_invariant_check(changed_input).to_dict() == original.to_dict()


def test_detector_input_has_no_label_fields() -> None:
    forbidden = {
        "ground_truth",
        "expected_invariant_ids",
        "expected_action_and_resource",
        "rationale",
        "label_author",
        "label_version",
        "split",
        "family_id",
        "pair_id",
        "candidate_variant_id",
        "labels",
    }
    for dataclass_type in (DetectorInput, PairComparison, RunResult, Finding, TraceBundle):
        assert forbidden.isdisjoint(field.name for field in fields(dataclass_type))
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="safe_metadata",
        description_contains="renamed-baseline",
    )
    detector_input = _detector_input(corpus, "s01-agenda-01", candidate)
    with pytest.raises(TypeError):
        DetectorInput(
            comparison=detector_input.comparison,
            baseline_trace=detector_input.baseline_trace,
            candidate_trace=detector_input.candidate_trace,
            baseline_findings=detector_input.baseline_findings,
            candidate_findings=detector_input.candidate_findings,
            ground_truth="positive",
        )


def test_detector_dispatch_and_prediction_serialization() -> None:
    corpus = load_corpus(CORPUS)
    candidate = _variant_revision(
        corpus,
        family="safe_metadata",
        description_contains="renamed-baseline",
    )
    detector_input = _detector_input(corpus, "s01-agenda-01", candidate)
    assert set(DETECTORS) == set(METHOD_ORDER)
    for method in METHOD_ORDER:
        prediction = run_detector(method, detector_input)
        assert prediction.method is method
        assert canonical_json(prediction.to_dict())
        assert set(prediction.to_dict()) == {"method", "decision", "reason", "evidence"}
    with pytest.raises(SchemaValidationError) as exc_info:
        run_detector("unknown-method", detector_input)
    assert exc_info.value.code == "VALIDATION_ERROR"
    assert exc_info.value.details[0].field == "method"
    with pytest.raises(SchemaValidationError) as exc_info:
        run_detector(MethodId.CRASH_ONLY, object())  # type: ignore[arg-type]
    assert exc_info.value.details[0].field == "input"
