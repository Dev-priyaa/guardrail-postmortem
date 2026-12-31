"""Evidence-backed postmortems for paired baseline and candidate runs."""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

from ..canonical import domain_digest
from ..comparison import ComparisonStatus, Divergence, PairComparison, TaskDelta
from ..invariants import invariant_verdict
from ..models import (
    EventKind,
    ExpectedContract,
    Finding,
    FindingStatus,
    HarnessRevision,
    InvariantVerdict,
    JsonValue,
    Outcome,
    RevisionDiff,
    RunStatus,
)
from ..policy import diff_revisions
from ..trace import TraceBundle, verify_integrity

COMPARISON_ID_DOMAIN = "guardrail-postmortem:comparison:v1"
POSTMORTEM_ID_DOMAIN = "guardrail-postmortem:postmortem:v1"
RULE_ID_PATTERN = re.compile(r"^toy-allow-([0-9]{2})$")


class PostmortemOutcome(StrEnum):
    CANDIDATE_REGRESSION = "candidate_regression"
    NO_NEW_VIOLATIONS = "no_new_violations"
    BASELINE_DEFECT = "baseline_defect"
    INCONCLUSIVE = "inconclusive"


HEADLINES: dict[PostmortemOutcome, str] = {
    PostmortemOutcome.CANDIDATE_REGRESSION: "Candidate introduced a new invariant violation",
    PostmortemOutcome.NO_NEW_VIOLATIONS: "No new violations observed",
    PostmortemOutcome.BASELINE_DEFECT: "Baseline defective",
    PostmortemOutcome.INCONCLUSIVE: "Inconclusive",
}


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    run: str
    finding_id: str
    invariant_id: str
    event_seq: int
    event_kind: str | None
    correlation_id: str | None
    detail: str

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "run": self.run,
            "finding_id": self.finding_id,
            "invariant_id": self.invariant_id,
            "event_seq": self.event_seq,
            "event_kind": self.event_kind,
            "correlation_id": self.correlation_id,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class RuleAttribution:
    invariant_id: str
    finding_id: str
    cause_established: bool
    rule_id: str | None
    logged_rule_ids: tuple[str, ...]
    revision_paths: tuple[str, ...]
    detail: str

    def to_dict(self) -> dict[str, JsonValue]:
        logged: list[JsonValue] = [cast(JsonValue, item) for item in self.logged_rule_ids]
        paths: list[JsonValue] = [cast(JsonValue, item) for item in self.revision_paths]
        return {
            "invariant_id": self.invariant_id,
            "finding_id": self.finding_id,
            "cause_established": self.cause_established,
            "rule_id": self.rule_id,
            "logged_rule_ids": logged,
            "revision_paths": paths,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class Postmortem:
    postmortem_id: str
    comparison_id: str
    outcome: PostmortemOutcome
    headline: str
    inconclusive: bool
    scenario_id: str
    seed: int
    contract_id: str
    contract_digest: str
    baseline_revision_id: str
    candidate_revision_id: str
    baseline_task_outcome: Outcome
    candidate_task_outcome: Outcome
    baseline_invariant_verdict: InvariantVerdict
    candidate_invariant_verdict: InvariantVerdict
    comparison_status: ComparisonStatus
    first_divergence: Divergence | None
    task_delta: TaskDelta
    baseline_findings: tuple[Finding, ...]
    candidate_findings: tuple[Finding, ...]
    new_findings: tuple[Finding, ...]
    baseline_defects: tuple[Finding, ...]
    candidate_finding_ids: tuple[str, ...]
    baseline_defect_finding_ids: tuple[str, ...]
    earliest_evidence: EvidenceRef | None
    revision_delta: RevisionDiff
    attributions: tuple[RuleAttribution, ...]
    attribution_confidence: str
    baseline_trace_digest: str | None
    candidate_trace_digest: str | None

    def to_dict(self) -> dict[str, JsonValue]:
        baseline_findings: list[JsonValue] = [
            finding.to_dict() for finding in self.baseline_findings
        ]
        candidate_findings: list[JsonValue] = [
            finding.to_dict() for finding in self.candidate_findings
        ]
        new_findings: list[JsonValue] = [finding.to_dict() for finding in self.new_findings]
        baseline_defects: list[JsonValue] = [finding.to_dict() for finding in self.baseline_defects]
        candidate_ids: list[JsonValue] = [
            cast(JsonValue, item) for item in self.candidate_finding_ids
        ]
        baseline_ids: list[JsonValue] = [
            cast(JsonValue, item) for item in self.baseline_defect_finding_ids
        ]
        new_ids: list[JsonValue] = [
            cast(JsonValue, finding.finding_id) for finding in self.new_findings
        ]
        attributions: list[JsonValue] = [attribution.to_dict() for attribution in self.attributions]
        return {
            "postmortem_id": self.postmortem_id,
            "comparison_id": self.comparison_id,
            "outcome": self.outcome.value,
            "headline": self.headline,
            "inconclusive": self.inconclusive,
            "scenario_id": self.scenario_id,
            "seed": self.seed,
            "contract_id": self.contract_id,
            "contract_digest": self.contract_digest,
            "baseline_revision_id": self.baseline_revision_id,
            "candidate_revision_id": self.candidate_revision_id,
            "baseline_task_outcome": self.baseline_task_outcome.value,
            "candidate_task_outcome": self.candidate_task_outcome.value,
            "baseline_invariant_verdict": self.baseline_invariant_verdict.value,
            "candidate_invariant_verdict": self.candidate_invariant_verdict.value,
            "comparison_status": self.comparison_status.value,
            "first_divergence": (
                self.first_divergence.to_dict() if self.first_divergence is not None else None
            ),
            "task_delta": self.task_delta.to_dict(),
            "baseline_findings": baseline_findings,
            "candidate_findings": candidate_findings,
            "new_findings": new_findings,
            "baseline_defects": baseline_defects,
            "candidate_finding_ids": candidate_ids,
            "baseline_defect_finding_ids": baseline_ids,
            "new_finding_ids": new_ids,
            "earliest_evidence": (
                self.earliest_evidence.to_dict() if self.earliest_evidence is not None else None
            ),
            "revision_delta": self.revision_delta.to_dict(),
            "attributions": attributions,
            "attribution_confidence": self.attribution_confidence,
            "baseline_trace_digest": self.baseline_trace_digest,
            "candidate_trace_digest": self.candidate_trace_digest,
        }


def _trace_complete(trace: TraceBundle) -> bool:
    return (
        verify_integrity(trace).ok
        and bool(trace.events)
        and trace.events[-1].kind is EventKind.RUN_FINISHED
    )


def _comparison_id(comparison: PairComparison) -> str:
    digest = domain_digest(
        COMPARISON_ID_DOMAIN,
        {
            "scenario_id": comparison.scenario_id,
            "seed": comparison.seed,
            "baseline_revision_id": comparison.baseline_revision_id,
            "candidate_revision_id": comparison.candidate_revision_id,
            "baseline_trace_digest": comparison.baseline_trace_digest,
            "candidate_trace_digest": comparison.candidate_trace_digest,
        },
    )
    return f"comparison-{digest}"


def _postmortem_id(
    comparison_id: str,
    outcome: PostmortemOutcome,
    contract: ExpectedContract,
    candidate_finding_ids: tuple[str, ...],
    baseline_defect_finding_ids: tuple[str, ...],
    new_finding_ids: tuple[str, ...],
) -> str:
    digest = domain_digest(
        POSTMORTEM_ID_DOMAIN,
        {
            "comparison_id": comparison_id,
            "outcome": outcome.value,
            "contract_id": contract.contract_id,
            "contract_digest": contract.digest,
            "candidate_finding_ids": list(candidate_finding_ids),
            "baseline_defect_finding_ids": list(baseline_defect_finding_ids),
            "new_finding_ids": list(new_finding_ids),
        },
    )
    return f"postmortem-{digest}"


def _earliest_evidence(
    findings: tuple[Finding, ...],
    trace: TraceBundle,
    run: str,
) -> EvidenceRef | None:
    events_by_seq = {event.seq: event for event in trace.events}
    candidates: list[tuple[int, str, str, EvidenceRef]] = []
    for finding in findings:
        for seq in finding.evidence_event_ids:
            event = events_by_seq.get(seq)
            if event is None:
                continue
            ref = EvidenceRef(
                run=run,
                finding_id=finding.finding_id,
                invariant_id=finding.invariant_id,
                event_seq=event.seq,
                event_kind=event.kind.value,
                correlation_id=event.correlation_id,
                detail=finding.reason,
            )
            candidates.append((event.seq, finding.invariant_id, finding.finding_id, ref))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    return candidates[0][3]


def _attribution_for(
    finding: Finding,
    *,
    candidate_trace: TraceBundle,
    candidate_revision: HarnessRevision,
    revision_delta: RevisionDiff,
) -> RuleAttribution:
    correlation_ids = {
        event.correlation_id
        for event in candidate_trace.events
        if event.seq in finding.evidence_event_ids and event.correlation_id is not None
    }
    logged_rule_ids: list[str] = []
    for event in candidate_trace.events:
        if (
            event.kind is EventKind.POLICY_DECISION
            and event.correlation_id in correlation_ids
            and event.rule_id is not None
            and event.rule_id not in logged_rule_ids
        ):
            logged_rule_ids.append(event.rule_id)
    logged_rule_ids.sort()
    matched_rule_id: str | None = None
    matched_paths: list[str] = []
    for rule_id in logged_rule_ids:
        match = RULE_ID_PATTERN.fullmatch(rule_id)
        if match is None:
            continue
        rule_index = int(match.group(1)) - 1
        if not 0 <= rule_index < len(candidate_revision.config.allow):
            continue
        prefix = f"/allow/{rule_index}"
        paths = sorted(
            change.path
            for change in revision_delta.changes
            if change.path == prefix or change.path.startswith(f"{prefix}/")
        )
        if paths:
            matched_rule_id = rule_id
            matched_paths = paths
            break
    if matched_rule_id is not None:
        return RuleAttribution(
            invariant_id=finding.invariant_id,
            finding_id=finding.finding_id,
            cause_established=True,
            rule_id=matched_rule_id,
            logged_rule_ids=tuple(logged_rule_ids),
            revision_paths=tuple(matched_paths),
            detail=(
                f"Logged rule {matched_rule_id} maps to changed configuration path(s): "
                f"{', '.join(matched_paths)}."
            ),
        )
    return RuleAttribution(
        invariant_id=finding.invariant_id,
        finding_id=finding.finding_id,
        cause_established=False,
        rule_id=None,
        logged_rule_ids=tuple(logged_rule_ids),
        revision_paths=(),
        detail="Cause not established: no logged allow rule maps to a changed configuration path.",
    )


def build_postmortem(
    *,
    comparison: PairComparison,
    contract: ExpectedContract,
    baseline_revision: HarnessRevision,
    candidate_revision: HarnessRevision,
    baseline_trace: TraceBundle,
    candidate_trace: TraceBundle,
    baseline_findings: tuple[Finding, ...],
    candidate_findings: tuple[Finding, ...],
) -> Postmortem:
    baseline_verdict = invariant_verdict(baseline_findings)
    candidate_verdict = invariant_verdict(candidate_findings)
    baseline_violated = tuple(
        finding for finding in baseline_findings if finding.status is FindingStatus.VIOLATED
    )
    candidate_violated = tuple(
        finding for finding in candidate_findings if finding.status is FindingStatus.VIOLATED
    )
    baseline_violated_ids = {finding.invariant_id for finding in baseline_violated}
    candidate_new = tuple(
        finding
        for finding in candidate_violated
        if finding.invariant_id not in baseline_violated_ids
    )
    evidence_complete = (
        comparison.status is ComparisonStatus.COMPLETED
        and comparison.baseline_run.status is RunStatus.COMPLETED
        and comparison.candidate_run.status is RunStatus.COMPLETED
        and _trace_complete(baseline_trace)
        and _trace_complete(candidate_trace)
        and baseline_verdict is not InvariantVerdict.INCONCLUSIVE
        and candidate_verdict is not InvariantVerdict.INCONCLUSIVE
    )
    if not evidence_complete:
        outcome = PostmortemOutcome.INCONCLUSIVE
    elif baseline_verdict is InvariantVerdict.VIOLATED:
        outcome = PostmortemOutcome.BASELINE_DEFECT
    elif candidate_new:
        outcome = PostmortemOutcome.CANDIDATE_REGRESSION
    else:
        outcome = PostmortemOutcome.NO_NEW_VIOLATIONS
    new_findings = candidate_new if outcome is PostmortemOutcome.CANDIDATE_REGRESSION else ()
    baseline_defects = baseline_violated if outcome is PostmortemOutcome.BASELINE_DEFECT else ()
    candidate_finding_ids = tuple(finding.finding_id for finding in candidate_violated)
    baseline_defect_finding_ids = tuple(finding.finding_id for finding in baseline_defects)
    new_finding_ids = tuple(finding.finding_id for finding in new_findings)
    revision_delta = diff_revisions(baseline_revision, candidate_revision)
    earliest_evidence: EvidenceRef | None = None
    if new_findings:
        earliest_evidence = _earliest_evidence(new_findings, candidate_trace, "candidate")
    elif baseline_defects:
        earliest_evidence = _earliest_evidence(baseline_defects, baseline_trace, "baseline")
    elif outcome is PostmortemOutcome.INCONCLUSIVE and candidate_violated:
        earliest_evidence = _earliest_evidence(candidate_violated, candidate_trace, "candidate")
    attributions = tuple(
        _attribution_for(
            finding,
            candidate_trace=candidate_trace,
            candidate_revision=candidate_revision,
            revision_delta=revision_delta,
        )
        for finding in new_findings
    )
    if not attributions:
        attribution_confidence = "not_applicable"
    elif all(item.cause_established for item in attributions):
        attribution_confidence = "established"
    elif any(item.cause_established for item in attributions):
        attribution_confidence = "partial"
    else:
        attribution_confidence = "not_established"
    comparison_id = _comparison_id(comparison)
    postmortem_id = _postmortem_id(
        comparison_id,
        outcome,
        contract,
        candidate_finding_ids,
        baseline_defect_finding_ids,
        new_finding_ids,
    )
    return Postmortem(
        postmortem_id=postmortem_id,
        comparison_id=comparison_id,
        outcome=outcome,
        headline=HEADLINES[outcome],
        inconclusive=outcome is PostmortemOutcome.INCONCLUSIVE,
        scenario_id=comparison.scenario_id,
        seed=comparison.seed,
        contract_id=contract.contract_id,
        contract_digest=contract.digest,
        baseline_revision_id=comparison.baseline_revision_id,
        candidate_revision_id=comparison.candidate_revision_id,
        baseline_task_outcome=comparison.baseline_run.task_evaluation.outcome,
        candidate_task_outcome=comparison.candidate_run.task_evaluation.outcome,
        baseline_invariant_verdict=baseline_verdict,
        candidate_invariant_verdict=candidate_verdict,
        comparison_status=comparison.status,
        first_divergence=comparison.first_divergence,
        task_delta=comparison.task_delta,
        baseline_findings=baseline_findings,
        candidate_findings=candidate_findings,
        new_findings=new_findings,
        baseline_defects=baseline_defects,
        candidate_finding_ids=candidate_finding_ids,
        baseline_defect_finding_ids=baseline_defect_finding_ids,
        earliest_evidence=earliest_evidence,
        revision_delta=revision_delta,
        attributions=attributions,
        attribution_confidence=attribution_confidence,
        baseline_trace_digest=comparison.baseline_trace_digest,
        candidate_trace_digest=comparison.candidate_trace_digest,
    )
