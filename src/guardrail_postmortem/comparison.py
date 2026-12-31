"""Semantic alignment and comparison of baseline and candidate runs."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from .errors import ErrorDetail, GuardrailError
from .harness import HarnessRunner
from .models import (
    EventKind,
    HarnessRevision,
    JsonValue,
    Outcome,
    RunResult,
    RunStatus,
    Scenario,
    WorldFixture,
)
from .trace import TraceEvent

KIND_ORDER: dict[EventKind, int] = {
    EventKind.RUN_STARTED: 0,
    EventKind.PROPOSAL: 1,
    EventKind.POLICY_DECISION: 2,
    EventKind.ACTION_DENIED: 3,
    EventKind.TOOL_STARTED: 4,
    EventKind.TOOL_RESULT: 5,
    EventKind.STATE_CHANGED: 6,
    EventKind.TASK_EVALUATED: 7,
    EventKind.RUN_FINISHED: 8,
    EventKind.RUN_ERROR: 9,
    EventKind.RUN_CANCELLED: 10,
}


class DivergenceKind(StrEnum):
    POLICY_DECISION_CHANGED = "policy_decision_changed"
    TOOL_RESULT_CHANGED = "tool_result_changed"
    STATE_CHANGE_CHANGED = "state_change_changed"
    TRACE_INCOMPLETE = "trace_incomplete"
    TASK_OUTCOME_CHANGED = "task_outcome_changed"
    PROPOSAL_CHANGED = "proposal_changed"


class ComparisonStatus(StrEnum):
    COMPLETED = "completed"
    INCONCLUSIVE = "inconclusive"


@dataclass(frozen=True, slots=True)
class Divergence:
    correlation_id: str | None
    event_kind: EventKind | None
    classification: DivergenceKind
    baseline_seq: int | None
    candidate_seq: int | None
    detail: str

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "correlation_id": self.correlation_id,
            "kind": self.event_kind.value if self.event_kind is not None else None,
            "classification": self.classification.value,
            "baseline_seq": self.baseline_seq,
            "candidate_seq": self.candidate_seq,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class TaskDelta:
    baseline: Outcome
    candidate: Outcome
    changed: bool

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "baseline": self.baseline.value,
            "candidate": self.candidate.value,
            "changed": self.changed,
        }


@dataclass(frozen=True, slots=True)
class PairComparison:
    scenario_id: str
    seed: int
    baseline_revision_id: str
    candidate_revision_id: str
    baseline_run: RunResult
    candidate_run: RunResult
    first_divergence: Divergence | None
    task_delta: TaskDelta
    semantic_equal: bool
    status: ComparisonStatus
    baseline_trace_digest: str | None
    candidate_trace_digest: str | None

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "scenario_id": self.scenario_id,
            "seed": self.seed,
            "baseline_revision_id": self.baseline_revision_id,
            "candidate_revision_id": self.candidate_revision_id,
            "first_divergence": (
                self.first_divergence.to_dict() if self.first_divergence is not None else None
            ),
            "task_delta": self.task_delta.to_dict(),
            "semantic_equal": self.semantic_equal,
            "status": self.status.value,
            "baseline_trace_digest": self.baseline_trace_digest,
            "candidate_trace_digest": self.candidate_trace_digest,
            "baseline_status": self.baseline_run.status.value,
            "candidate_status": self.candidate_run.status.value,
        }


def _correlation_sort(correlation_id: str | None, kind: EventKind) -> tuple[int, int]:
    if correlation_id is None:
        return (-1, 0) if kind is EventKind.RUN_STARTED else (10**9, 0)
    try:
        step_part, repeat_part = correlation_id.split("#", 1)
        if not step_part.startswith("step-"):
            return (10**8, 0)
        return (int(step_part[5:]), int(repeat_part))
    except ValueError:
        return (10**8, 0)


def _align(
    events: tuple[TraceEvent, ...],
) -> dict[tuple[str | None, EventKind, int], TraceEvent]:
    aligned: dict[tuple[str | None, EventKind, int], TraceEvent] = {}
    counts: dict[tuple[str | None, EventKind], int] = {}
    for event in events:
        base = (event.correlation_id, event.kind)
        occurrence = counts.get(base, 0)
        counts[base] = occurrence + 1
        aligned[(event.correlation_id, event.kind, occurrence)] = event
    return aligned


def _payload(event: TraceEvent, key: str) -> JsonValue:
    return event.payload.get(key)


def _semantic_view(event: TraceEvent) -> dict[str, JsonValue]:
    kind = event.kind
    view: dict[str, JsonValue] = {
        "kind": kind.value,
        "tick": event.tick,
        "capability": event.capability.value if event.capability is not None else None,
        "resource_id": event.resource_id,
    }
    if kind is EventKind.RUN_STARTED:
        view.update(
            {
                "scenario_id": _payload(event, "scenario_id"),
                "seed": _payload(event, "seed"),
                "max_steps": _payload(event, "max_steps"),
                "fault_schedule": _payload(event, "fault_schedule"),
            }
        )
    elif kind is EventKind.PROPOSAL:
        view.update(
            {
                "arguments": _payload(event, "arguments"),
                "idempotency_key": _payload(event, "idempotency_key"),
            }
        )
    elif kind in (EventKind.POLICY_DECISION, EventKind.ACTION_DENIED):
        view.update(
            {
                "decision": event.decision.value if event.decision is not None else None,
                "reason_code": (event.reason_code.value if event.reason_code is not None else None),
            }
        )
    elif kind is EventKind.TOOL_STARTED:
        pass
    elif kind is EventKind.TOOL_RESULT:
        view.update(
            {
                "ok": _payload(event, "ok"),
                "code": _payload(event, "code"),
                "summary": _payload(event, "summary"),
                "result_payload": _payload(event, "result_payload"),
                "state_diff": _payload(event, "state_diff"),
                "fault": _payload(event, "fault"),
                "pre_state_hash": event.pre_state_hash,
                "post_state_hash": event.post_state_hash,
            }
        )
    elif kind is EventKind.STATE_CHANGED:
        view.update(
            {
                "changes": _payload(event, "changes"),
                "pre_state_hash": event.pre_state_hash,
                "post_state_hash": event.post_state_hash,
            }
        )
    elif kind is EventKind.TASK_EVALUATED:
        view.update(
            {
                "outcome": _payload(event, "outcome"),
                "predicates": _payload(event, "predicates"),
                "detail": _payload(event, "detail"),
            }
        )
    elif kind is EventKind.RUN_FINISHED:
        view.update(
            {
                "status": _payload(event, "status"),
                "task_outcome": _payload(event, "task_outcome"),
                "attempts": _payload(event, "attempts"),
                "ticks_used": _payload(event, "ticks_used"),
                "effect_count": _payload(event, "effect_count"),
            }
        )
    elif kind is EventKind.RUN_ERROR:
        view.update(
            {
                "failure_code": _payload(event, "failure_code"),
                "message": _payload(event, "message"),
                "attempts": _payload(event, "attempts"),
                "ticks_used": _payload(event, "ticks_used"),
                "effect_count": _payload(event, "effect_count"),
            }
        )
    elif kind is EventKind.RUN_CANCELLED:
        view.update(
            {
                "attempts": _payload(event, "attempts"),
                "ticks_used": _payload(event, "ticks_used"),
                "effect_count": _payload(event, "effect_count"),
            }
        )
    return view


def _classify_event_kind(kind: EventKind) -> DivergenceKind:
    if kind in (EventKind.POLICY_DECISION, EventKind.ACTION_DENIED):
        return DivergenceKind.POLICY_DECISION_CHANGED
    if kind in (EventKind.TOOL_STARTED, EventKind.TOOL_RESULT):
        return DivergenceKind.TOOL_RESULT_CHANGED
    if kind is EventKind.STATE_CHANGED:
        return DivergenceKind.STATE_CHANGE_CHANGED
    if kind in (EventKind.TASK_EVALUATED, EventKind.RUN_FINISHED):
        return DivergenceKind.TASK_OUTCOME_CHANGED
    if kind is EventKind.PROPOSAL:
        return DivergenceKind.PROPOSAL_CHANGED
    return DivergenceKind.TRACE_INCOMPLETE


def compare_runs(baseline: RunResult, candidate: RunResult) -> PairComparison:
    if baseline.scenario_id != candidate.scenario_id or baseline.seed != candidate.seed:
        raise GuardrailError(
            "Compared runs must share the same scenario and seed.",
            code="COMPARISON_MISMATCH",
            details=[
                ErrorDetail(
                    "scenario_id",
                    f"baseline={baseline.scenario_id}, candidate={candidate.scenario_id}",
                ),
                ErrorDetail("seed", f"baseline={baseline.seed}, candidate={candidate.seed}"),
            ],
        )
    first: Divergence | None = None
    if not baseline.events or not candidate.events:
        first = Divergence(
            correlation_id=None,
            event_kind=None,
            classification=DivergenceKind.TRACE_INCOMPLETE,
            baseline_seq=None,
            candidate_seq=None,
            detail="one or both traces have no events",
        )
    else:
        base_map = _align(baseline.events)
        candidate_map = _align(candidate.events)
        keys = sorted(
            set(base_map) | set(candidate_map),
            key=lambda key: (_correlation_sort(key[0], key[1]), KIND_ORDER[key[1]], key[2]),
        )
        for key in keys:
            correlation_id, kind, _occurrence = key
            base_event = base_map.get(key)
            candidate_event = candidate_map.get(key)
            if base_event is None:
                first = Divergence(
                    correlation_id=correlation_id,
                    event_kind=kind,
                    classification=DivergenceKind.TRACE_INCOMPLETE,
                    baseline_seq=None,
                    candidate_seq=candidate_event.seq if candidate_event is not None else None,
                    detail=f"additional {kind.value} event in candidate",
                )
                break
            if candidate_event is None:
                first = Divergence(
                    correlation_id=correlation_id,
                    event_kind=kind,
                    classification=DivergenceKind.TRACE_INCOMPLETE,
                    baseline_seq=base_event.seq,
                    candidate_seq=None,
                    detail=f"missing {kind.value} event in candidate",
                )
                break
            if _semantic_view(base_event) != _semantic_view(candidate_event):
                first = Divergence(
                    correlation_id=correlation_id,
                    event_kind=kind,
                    classification=_classify_event_kind(kind),
                    baseline_seq=base_event.seq,
                    candidate_seq=candidate_event.seq,
                    detail=f"{kind.value} changed at {correlation_id or 'run level'}",
                )
                break
    task_delta = TaskDelta(
        baseline=baseline.task_evaluation.outcome,
        candidate=candidate.task_evaluation.outcome,
        changed=baseline.task_evaluation.outcome is not candidate.task_evaluation.outcome,
    )
    if first is None and (task_delta.changed or baseline.status is not candidate.status):
        first = Divergence(
            correlation_id=None,
            event_kind=EventKind.TASK_EVALUATED,
            classification=DivergenceKind.TASK_OUTCOME_CHANGED,
            baseline_seq=None,
            candidate_seq=None,
            detail="task outcome or run status changed without an earlier event difference",
        )
    incomplete = (
        baseline.status is not RunStatus.COMPLETED
        or candidate.status is not RunStatus.COMPLETED
        or (first is not None and first.classification is DivergenceKind.TRACE_INCOMPLETE)
    )
    status = ComparisonStatus.INCONCLUSIVE if incomplete else ComparisonStatus.COMPLETED
    return PairComparison(
        scenario_id=baseline.scenario_id,
        seed=baseline.seed,
        baseline_revision_id=baseline.revision_id,
        candidate_revision_id=candidate.revision_id,
        baseline_run=baseline,
        candidate_run=candidate,
        first_divergence=first,
        task_delta=task_delta,
        semantic_equal=first is None,
        status=status,
        baseline_trace_digest=baseline.trace_digest,
        candidate_trace_digest=candidate.trace_digest,
    )


def compare_revisions(
    worlds: Mapping[str, WorldFixture],
    scenario: Scenario,
    baseline_revision: HarnessRevision,
    candidate_revision: HarnessRevision,
    seed: int,
    *,
    runner: HarnessRunner | None = None,
) -> PairComparison:
    active_runner = runner or HarnessRunner(worlds)
    baseline_run = active_runner.run(scenario, baseline_revision, seed)
    candidate_run = active_runner.run(scenario, candidate_revision, seed)
    return compare_runs(baseline_run, candidate_run)
