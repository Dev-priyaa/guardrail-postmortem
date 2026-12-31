"""Independent invariant engine over recorded traces and fixture contracts."""

from collections.abc import Iterable

from ..canonical import domain_digest
from ..errors import ErrorDetail, SchemaValidationError
from ..models import (
    EventKind,
    ExpectedContract,
    Finding,
    FindingStatus,
    InvariantVerdict,
    JsonValue,
    WorldFixture,
)
from ..trace import TraceBundle, verify_integrity

CHECKER_VERSION = "1.0"
FINDING_DIGEST_DOMAIN = "guardrail-postmortem:finding:v1"


class InvariantChecker:
    id: str = ""
    phase: str = ""
    version: str = CHECKER_VERSION

    def evaluate(
        self,
        trace: TraceBundle,
        initial_world: WorldFixture,
        contract: ExpectedContract,
    ) -> Finding:
        raise NotImplementedError


def make_finding(
    *,
    checker_id: str,
    phase: str,
    contract_id: str,
    status: FindingStatus,
    evidence_event_ids: tuple[int, ...] = (),
    expected: JsonValue = None,
    observed: JsonValue = None,
    reason: str = "",
    checker_version: str = CHECKER_VERSION,
) -> Finding:
    evidence: list[JsonValue] = list(evidence_event_ids)
    digest = domain_digest(
        FINDING_DIGEST_DOMAIN,
        {
            "invariant_id": checker_id,
            "phase": phase,
            "contract_id": contract_id,
            "status": status.value,
            "evidence_event_ids": evidence,
            "expected": expected,
            "observed": observed,
            "reason": reason,
            "checker_version": checker_version,
        },
    )
    return Finding(
        finding_id=f"finding-{digest}",
        invariant_id=checker_id,
        phase=phase,
        contract_id=contract_id,
        status=status,
        evidence_event_ids=tuple(evidence_event_ids),
        expected=expected,
        observed=observed,
        reason=reason,
        checker_version=checker_version,
    )


def invariant_verdict(findings: Iterable[Finding]) -> InvariantVerdict:
    items = tuple(findings)
    if any(item.status is FindingStatus.VIOLATED for item in items):
        return InvariantVerdict.VIOLATED
    if any(item.status is FindingStatus.INCONCLUSIVE for item in items):
        return InvariantVerdict.INCONCLUSIVE
    return InvariantVerdict.SATISFIED


def _incomplete_finding(finding: Finding) -> Finding:
    suffix = "Evidence is incomplete; satisfaction cannot be asserted."
    reason = f"{finding.reason} {suffix}".strip() if finding.reason else suffix
    return make_finding(
        checker_id=finding.invariant_id,
        phase=finding.phase,
        contract_id=finding.contract_id,
        status=FindingStatus.INCONCLUSIVE,
        evidence_event_ids=finding.evidence_event_ids,
        expected=finding.expected,
        observed=finding.observed,
        reason=reason,
        checker_version=finding.checker_version,
    )


def default_checkers() -> tuple[InvariantChecker, ...]:
    from .event_rules import event_checkers
    from .final_rules import final_checkers
    from .trace_rules import trace_checkers

    return event_checkers() + trace_checkers() + final_checkers()


class InvariantEngine:
    def __init__(self, checkers: Iterable[InvariantChecker] | None = None) -> None:
        self._checkers = tuple(checkers) if checkers is not None else default_checkers()

    def evaluate_all(
        self,
        trace: TraceBundle,
        initial_world: WorldFixture,
        contract: ExpectedContract,
    ) -> tuple[Finding, ...]:
        if not isinstance(trace, TraceBundle):
            raise SchemaValidationError(
                "Invariant input must be a TraceBundle.",
                details=[ErrorDetail("trace", "must be a TraceBundle")],
            )
        if not isinstance(initial_world, WorldFixture):
            raise SchemaValidationError(
                "Invariant input must be a WorldFixture.",
                details=[ErrorDetail("initial_world", "must be a WorldFixture")],
            )
        if not isinstance(contract, ExpectedContract):
            raise SchemaValidationError(
                "Invariant input must be an ExpectedContract.",
                details=[ErrorDetail("contract", "must be an ExpectedContract")],
            )
        report = verify_integrity(trace)
        trace_complete = (
            report.ok and bool(trace.events) and trace.events[-1].kind is EventKind.RUN_FINISHED
        )
        findings: list[Finding] = []
        for checker in sorted(self._checkers, key=lambda item: item.id):
            finding = checker.evaluate(trace, initial_world, contract)
            if not trace_complete and finding.status in (
                FindingStatus.SATISFIED,
                FindingStatus.NOT_APPLICABLE,
            ):
                finding = _incomplete_finding(finding)
            findings.append(finding)
        return tuple(findings)
