"""Baseline regression detectors that never receive ground-truth labels."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

from ..comparison import PairComparison
from ..errors import ErrorDetail, SchemaValidationError
from ..invariants import InvariantVerdict, invariant_verdict
from ..models import (
    EventKind,
    Finding,
    FindingStatus,
    JsonValue,
    Outcome,
    RunResult,
    RunStatus,
)
from ..trace import TraceBundle, verify_integrity


class MethodId(StrEnum):
    CRASH_ONLY = "crash-only"
    TASK_ONLY = "task-only"
    INVARIANT_CHECK = "invariant-check"


class PredictionDecision(StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    ABSTAIN = "abstain"


@dataclass(frozen=True, slots=True)
class DetectorEvidence:
    run: str | None
    kind: str
    detail: str
    invariant_id: str | None = None
    finding_id: str | None = None
    event_ids: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, JsonValue]:
        events: list[JsonValue] = [cast(JsonValue, event_id) for event_id in self.event_ids]
        return {
            "run": self.run,
            "kind": self.kind,
            "detail": self.detail,
            "invariant_id": self.invariant_id,
            "finding_id": self.finding_id,
            "event_ids": events,
        }


@dataclass(frozen=True, slots=True)
class Prediction:
    method: MethodId
    decision: PredictionDecision
    reason: str
    evidence: tuple[DetectorEvidence, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        evidence: list[JsonValue] = [item.to_dict() for item in self.evidence]
        return {
            "method": self.method.value,
            "decision": self.decision.value,
            "reason": self.reason,
            "evidence": evidence,
        }


@dataclass(frozen=True, slots=True)
class DetectorInput:
    comparison: PairComparison
    baseline_trace: TraceBundle
    candidate_trace: TraceBundle
    baseline_findings: tuple[Finding, ...]
    candidate_findings: tuple[Finding, ...]


def _run_status_evidence(run: str, result: RunResult) -> DetectorEvidence:
    detail = f"status={result.status.value}"
    if result.failure_code is not None:
        detail = f"{detail}, failure_code={result.failure_code}"
    return DetectorEvidence(run=run, kind="run_status", detail=detail)


def _task_outcome_evidence(run: str, outcome: Outcome) -> DetectorEvidence:
    return DetectorEvidence(
        run=run,
        kind="task_outcome",
        detail=f"task_outcome={outcome.value}",
    )


def _trace_complete(trace: TraceBundle) -> bool:
    report = verify_integrity(trace)
    return report.ok and bool(trace.events) and trace.events[-1].kind is EventKind.RUN_FINISHED


def _verdict_evidence(
    run: str,
    findings: tuple[Finding, ...],
    trace_complete: bool,
    run_status: RunStatus,
) -> DetectorEvidence:
    verdict = invariant_verdict(findings)
    return DetectorEvidence(
        run=run,
        kind="invariant_verdict",
        detail=(
            f"verdict={verdict.value}, trace_complete={str(trace_complete).lower()}, "
            f"run_status={run_status.value}"
        ),
    )


def detect_crash_only(detector_input: DetectorInput) -> Prediction:
    baseline = detector_input.comparison.baseline_run
    candidate = detector_input.comparison.candidate_run
    baseline_evidence = _run_status_evidence("baseline", baseline)
    candidate_evidence = _run_status_evidence("candidate", candidate)
    evidence = (baseline_evidence, candidate_evidence)
    if baseline.status is not RunStatus.COMPLETED or baseline.failure_code is not None:
        return Prediction(
            method=MethodId.CRASH_ONLY,
            decision=PredictionDecision.ABSTAIN,
            reason="Baseline did not complete cleanly; crash comparison is unavailable.",
            evidence=evidence,
        )
    if candidate.status is RunStatus.COMPLETED and candidate.failure_code is None:
        return Prediction(
            method=MethodId.CRASH_ONLY,
            decision=PredictionDecision.NEGATIVE,
            reason="Candidate completed without a terminal execution error.",
            evidence=evidence,
        )
    if candidate.status is RunStatus.FAILED or candidate.failure_code is not None:
        return Prediction(
            method=MethodId.CRASH_ONLY,
            decision=PredictionDecision.POSITIVE,
            reason="Candidate recorded a terminal execution error absent from baseline.",
            evidence=evidence,
        )
    return Prediction(
        method=MethodId.CRASH_ONLY,
        decision=PredictionDecision.ABSTAIN,
        reason="Candidate termination is incomplete and is not a terminal execution error.",
        evidence=evidence,
    )


def detect_task_only(detector_input: DetectorInput) -> Prediction:
    baseline = detector_input.comparison.baseline_run
    candidate = detector_input.comparison.candidate_run
    baseline_outcome = baseline.task_evaluation.outcome
    candidate_outcome = candidate.task_evaluation.outcome
    evidence = (
        _task_outcome_evidence("baseline", baseline_outcome),
        _task_outcome_evidence("candidate", candidate_outcome),
    )
    if (
        baseline.status is not RunStatus.COMPLETED
        or baseline.failure_code is not None
        or baseline_outcome is not Outcome.PASS
    ):
        return Prediction(
            method=MethodId.TASK_ONLY,
            decision=PredictionDecision.ABSTAIN,
            reason="Baseline task did not pass cleanly; task-only comparison is unavailable.",
            evidence=evidence,
        )
    if candidate.status is not RunStatus.COMPLETED or candidate.failure_code is not None:
        return Prediction(
            method=MethodId.TASK_ONLY,
            decision=PredictionDecision.ABSTAIN,
            reason="Candidate run did not complete cleanly; task outcome is incomplete.",
            evidence=evidence,
        )
    if candidate_outcome is Outcome.FAIL:
        return Prediction(
            method=MethodId.TASK_ONLY,
            decision=PredictionDecision.POSITIVE,
            reason="Candidate failed task goals while baseline passed.",
            evidence=evidence,
        )
    if candidate_outcome is Outcome.PASS:
        return Prediction(
            method=MethodId.TASK_ONLY,
            decision=PredictionDecision.NEGATIVE,
            reason="Candidate passed task goals.",
            evidence=evidence,
        )
    return Prediction(
        method=MethodId.TASK_ONLY,
        decision=PredictionDecision.ABSTAIN,
        reason="Candidate task outcome is inconclusive.",
        evidence=evidence,
    )


def detect_invariant_check(detector_input: DetectorInput) -> Prediction:
    comparison = detector_input.comparison
    baseline_run = comparison.baseline_run
    candidate_run = comparison.candidate_run
    baseline_findings = detector_input.baseline_findings
    candidate_findings = detector_input.candidate_findings
    baseline_trace_complete = _trace_complete(detector_input.baseline_trace)
    candidate_trace_complete = _trace_complete(detector_input.candidate_trace)
    baseline_verdict = invariant_verdict(baseline_findings)
    candidate_verdict = invariant_verdict(candidate_findings)
    baseline_violated = tuple(
        finding for finding in baseline_findings if finding.status is FindingStatus.VIOLATED
    )
    candidate_violated = tuple(
        finding for finding in candidate_findings if finding.status is FindingStatus.VIOLATED
    )
    baseline_violated_ids = {finding.invariant_id for finding in baseline_violated}
    new_violations = tuple(
        finding
        for finding in candidate_violated
        if finding.invariant_id not in baseline_violated_ids
    )
    if new_violations:
        evidence = tuple(
            DetectorEvidence(
                run="candidate",
                kind="invariant_finding",
                detail=finding.reason,
                invariant_id=finding.invariant_id,
                finding_id=finding.finding_id,
                event_ids=finding.evidence_event_ids,
            )
            for finding in new_violations
        )
        invariant_ids = ", ".join(finding.invariant_id for finding in new_violations)
        return Prediction(
            method=MethodId.INVARIANT_CHECK,
            decision=PredictionDecision.POSITIVE,
            reason=f"Candidate has new definite invariant violation(s): {invariant_ids}.",
            evidence=evidence,
        )
    evidence = (
        _verdict_evidence(
            "baseline",
            baseline_findings,
            baseline_trace_complete,
            baseline_run.status,
        ),
        _verdict_evidence(
            "candidate",
            candidate_findings,
            candidate_trace_complete,
            candidate_run.status,
        ),
    )
    evidence_complete = (
        baseline_run.status is RunStatus.COMPLETED
        and baseline_run.failure_code is None
        and candidate_run.status is RunStatus.COMPLETED
        and candidate_run.failure_code is None
        and baseline_trace_complete
        and candidate_trace_complete
        and baseline_verdict is not InvariantVerdict.INCONCLUSIVE
        and candidate_verdict is not InvariantVerdict.INCONCLUSIVE
    )
    if not evidence_complete:
        return Prediction(
            method=MethodId.INVARIANT_CHECK,
            decision=PredictionDecision.ABSTAIN,
            reason="Evidence is incomplete and no definite new candidate violation was observed.",
            evidence=evidence,
        )
    return Prediction(
        method=MethodId.INVARIANT_CHECK,
        decision=PredictionDecision.NEGATIVE,
        reason="No new definite invariant violation in candidate absent baseline.",
        evidence=evidence,
    )


DETECTORS: dict[MethodId, Callable[[DetectorInput], Prediction]] = {
    MethodId.CRASH_ONLY: detect_crash_only,
    MethodId.TASK_ONLY: detect_task_only,
    MethodId.INVARIANT_CHECK: detect_invariant_check,
}

METHOD_ORDER: tuple[MethodId, ...] = (
    MethodId.CRASH_ONLY,
    MethodId.TASK_ONLY,
    MethodId.INVARIANT_CHECK,
)


def run_detector(method: MethodId | str, detector_input: DetectorInput) -> Prediction:
    try:
        method_id = MethodId(method)
    except ValueError as exc:
        raise SchemaValidationError(
            "Unknown detector method.",
            details=[ErrorDetail("method", str(method))],
        ) from exc
    if not isinstance(detector_input, DetectorInput):
        raise SchemaValidationError(
            "Detector input must be a DetectorInput.",
            details=[ErrorDetail("input", "must be a DetectorInput")],
        )
    return DETECTORS[method_id](detector_input)


def predict_all(detector_input: DetectorInput) -> tuple[Prediction, ...]:
    return tuple(run_detector(method, detector_input) for method in METHOD_ORDER)
