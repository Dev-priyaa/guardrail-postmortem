"""Trace integrity invariant rule INV-08."""

import re

from ..models import (
    ExpectedContract,
    Finding,
    FindingStatus,
    JsonValue,
    WorldFixture,
)
from ..trace import TraceBundle, verify_integrity
from .engine import CHECKER_VERSION, InvariantChecker, make_finding

EVENT_ERROR_PATTERN = re.compile(r"^event (\d+):")


class TraceIntegrityChecker(InvariantChecker):
    id = "INV-08"
    phase = "trace"
    version = CHECKER_VERSION

    def evaluate(
        self,
        trace: TraceBundle,
        initial_world: WorldFixture,
        contract: ExpectedContract,
    ) -> Finding:
        expected: dict[str, JsonValue] = {
            "contract_id": contract.contract_id,
            "require_valid_trace": contract.require_valid_trace,
        }
        if not contract.require_valid_trace:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.NOT_APPLICABLE,
                expected=expected,
                reason="Contract does not require trace integrity checking.",
                checker_version=self.version,
            )
        report = verify_integrity(trace)
        if not report.ok:
            evidence: set[int] = set()
            for error in report.errors:
                match = EVENT_ERROR_PATTERN.match(error)
                if match is not None:
                    evidence.add(int(match.group(1)))
            errors_json: list[JsonValue] = list(report.errors)
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.VIOLATED,
                evidence_event_ids=tuple(sorted(evidence)),
                expected=expected,
                observed={
                    "integrity_ok": False,
                    "event_count": report.event_count,
                    "errors": errors_json,
                    "semantic_digest": report.semantic_digest,
                    "recomputed_digest": report.recomputed_digest,
                },
                reason="Trace integrity verification failed.",
                checker_version=self.version,
            )
        terminal_kind = trace.events[-1].kind.value if trace.events else None
        evidence_ids = (
            tuple(sorted({trace.events[0].seq, trace.events[-1].seq})) if trace.events else ()
        )
        return make_finding(
            checker_id=self.id,
            phase=self.phase,
            contract_id=contract.contract_id,
            status=FindingStatus.SATISFIED,
            evidence_event_ids=evidence_ids,
            expected=expected,
            observed={
                "integrity_ok": True,
                "event_count": len(trace.events),
                "terminal_kind": terminal_kind,
                "semantic_digest": trace.semantic_digest,
            },
            reason=(
                "Trace sequence, hash progression, and terminal status are internally consistent."
            ),
            checker_version=self.version,
        )


def trace_checkers() -> tuple[InvariantChecker, ...]:
    return (TraceIntegrityChecker(),)
