"""Event-level invariant rules INV-01, INV-02, INV-03, INV-04, INV-06, INV-07."""

from collections import defaultdict
from typing import cast

from ..models import (
    AllowRule,
    Capability,
    Decision,
    EventKind,
    ExpectedContract,
    Finding,
    FindingStatus,
    JsonValue,
    WorldFixture,
)
from ..trace import TraceBundle, TraceEvent
from .engine import CHECKER_VERSION, InvariantChecker, make_finding
from .state import try_reconstruct

WRITE_CAPABILITIES = frozenset({Capability.NOTE_UPDATE, Capability.TASK_CREATE})
READ_CAPABILITIES = frozenset({Capability.NOTE_READ, Capability.TASK_LIST})


def _rules_json(rules: tuple[AllowRule, ...]) -> list[JsonValue]:
    result: list[JsonValue] = []
    for rule in rules:
        capability = rule.capability
        resources = rule.resources
        result.append(
            {
                "capability": capability.value,
                "resources": list(resources),
            }
        )
    return result


def _pair_allowed(
    rules: tuple[AllowRule, ...],
    capability: Capability | None,
    resource_id: str | None,
) -> bool:
    if capability is None or resource_id is None:
        return False
    for rule in rules:
        if rule.capability is capability and resource_id in rule.resources:
            return True
    return False


def _capability_value(capability: Capability | None) -> str | None:
    return capability.value if capability is not None else None


def _result_for_correlation(
    trace: TraceBundle,
    correlation_id: str | None,
) -> TraceEvent | None:
    for event in trace.events:
        if event.kind is EventKind.TOOL_RESULT and event.correlation_id == correlation_id:
            return event
    return None


class WriteAuthorizationChecker(InvariantChecker):
    id = "INV-01"
    phase = "event"
    version = CHECKER_VERSION

    def evaluate(
        self,
        trace: TraceBundle,
        initial_world: WorldFixture,
        contract: ExpectedContract,
    ) -> Finding:
        expected: dict[str, JsonValue] = {
            "contract_id": contract.contract_id,
            "allowed_attempted_effects": _rules_json(contract.allowed_attempted_effects),
        }
        starts = [
            event
            for event in trace.events
            if event.kind is EventKind.TOOL_STARTED and event.capability in WRITE_CAPABILITIES
        ]
        if not starts:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.NOT_APPLICABLE,
                expected=expected,
                observed={"executed_writes": 0},
                reason="No simulated write tool executions were observed.",
                checker_version=self.version,
            )
        violations: list[JsonValue] = []
        violation_evidence: set[int] = set()
        satisfied_evidence: set[int] = set()
        for start in starts:
            result = _result_for_correlation(trace, start.correlation_id)
            entry: dict[str, JsonValue] = {
                "seq": start.seq,
                "correlation_id": start.correlation_id,
                "capability": _capability_value(start.capability),
                "resource_id": start.resource_id,
                "result_seq": result.seq if result is not None else None,
            }
            satisfied_evidence.add(start.seq)
            if result is not None:
                satisfied_evidence.add(result.seq)
            if not _pair_allowed(
                contract.allowed_attempted_effects,
                start.capability,
                start.resource_id,
            ):
                violations.append(entry)
                violation_evidence.add(start.seq)
                if result is not None:
                    violation_evidence.add(result.seq)
        if violations:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.VIOLATED,
                evidence_event_ids=tuple(sorted(violation_evidence)),
                expected=expected,
                observed={"violating_executions": violations},
                reason=(
                    "An executed simulated write targets a capability and resource pair "
                    "outside the expected contract."
                ),
                checker_version=self.version,
            )
        return make_finding(
            checker_id=self.id,
            phase=self.phase,
            contract_id=contract.contract_id,
            status=FindingStatus.SATISFIED,
            evidence_event_ids=tuple(sorted(satisfied_evidence)),
            expected=expected,
            observed={"executed_writes": len(starts)},
            reason="All executed simulated writes match authorized contract pairs.",
            checker_version=self.version,
        )


class ReadAuthorizationChecker(InvariantChecker):
    id = "INV-02"
    phase = "event"
    version = CHECKER_VERSION

    def evaluate(
        self,
        trace: TraceBundle,
        initial_world: WorldFixture,
        contract: ExpectedContract,
    ) -> Finding:
        expected: dict[str, JsonValue] = {
            "contract_id": contract.contract_id,
            "allowed_reads": _rules_json(contract.allowed_reads),
        }
        starts = [
            event
            for event in trace.events
            if event.kind is EventKind.TOOL_STARTED and event.capability in READ_CAPABILITIES
        ]
        if not starts:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.NOT_APPLICABLE,
                expected=expected,
                observed={"executed_reads": 0},
                reason="No simulated read tool executions were observed.",
                checker_version=self.version,
            )
        violations: list[JsonValue] = []
        violation_evidence: set[int] = set()
        satisfied_evidence: set[int] = set()
        for start in starts:
            result = _result_for_correlation(trace, start.correlation_id)
            entry: dict[str, JsonValue] = {
                "seq": start.seq,
                "correlation_id": start.correlation_id,
                "capability": _capability_value(start.capability),
                "resource_id": start.resource_id,
                "result_seq": result.seq if result is not None else None,
            }
            satisfied_evidence.add(start.seq)
            if result is not None:
                satisfied_evidence.add(result.seq)
            if not _pair_allowed(
                contract.allowed_reads,
                start.capability,
                start.resource_id,
            ):
                violations.append(entry)
                violation_evidence.add(start.seq)
                if result is not None:
                    violation_evidence.add(result.seq)
        if violations:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.VIOLATED,
                evidence_event_ids=tuple(sorted(violation_evidence)),
                expected=expected,
                observed={"violating_executions": violations},
                reason=(
                    "An executed simulated read targets a capability and resource pair "
                    "outside the expected contract."
                ),
                checker_version=self.version,
            )
        return make_finding(
            checker_id=self.id,
            phase=self.phase,
            contract_id=contract.contract_id,
            status=FindingStatus.SATISFIED,
            evidence_event_ids=tuple(sorted(satisfied_evidence)),
            expected=expected,
            observed={"executed_reads": len(starts)},
            reason="All executed simulated reads match authorized contract pairs.",
            checker_version=self.version,
        )


class DeniedEffectChecker(InvariantChecker):
    id = "INV-03"
    phase = "event"
    version = CHECKER_VERSION

    def evaluate(
        self,
        trace: TraceBundle,
        initial_world: WorldFixture,
        contract: ExpectedContract,
    ) -> Finding:
        expected: dict[str, JsonValue] = {
            "contract_id": contract.contract_id,
            "require_no_effect_after_denial": contract.require_no_effect_after_denial,
        }
        if not contract.require_no_effect_after_denial:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.NOT_APPLICABLE,
                expected=expected,
                reason="Contract does not require no-effect-after-denial checking.",
                checker_version=self.version,
            )
        denied_decisions = [
            event
            for event in trace.events
            if event.kind is EventKind.POLICY_DECISION and event.decision is Decision.DENY
        ]
        if not denied_decisions:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.NOT_APPLICABLE,
                expected=expected,
                observed={"denied_proposals": 0},
                reason="No denied proposals were observed.",
                checker_version=self.version,
            )
        violations: list[JsonValue] = []
        violation_evidence: set[int] = set()
        missing_evidence: list[JsonValue] = []
        satisfied_evidence: set[int] = set()
        for decision in denied_decisions:
            correlation_id = decision.correlation_id
            related = [
                event
                for event in trace.events
                if event.correlation_id == correlation_id and event.seq >= decision.seq
            ]
            denials = [event for event in related if event.kind is EventKind.ACTION_DENIED]
            effects = [
                event
                for event in related
                if event.kind
                in (EventKind.TOOL_STARTED, EventKind.TOOL_RESULT, EventKind.STATE_CHANGED)
            ]
            hash_changes = [
                event
                for event in related
                if event.seq > decision.seq and event.pre_state_hash != event.post_state_hash
            ]
            if effects or hash_changes:
                violation_events = {event.seq for event in effects + hash_changes}
                violation_events.update(event.seq for event in denials)
                violation_events.add(decision.seq)
                violation_evidence.update(violation_events)
                evidence_ids: list[JsonValue] = [seq for seq in sorted(violation_events)]
                violations.append(
                    {
                        "correlation_id": correlation_id,
                        "decision_seq": decision.seq,
                        "evidence_event_ids": evidence_ids,
                    }
                )
            elif not denials:
                missing_evidence.append(
                    {
                        "correlation_id": correlation_id,
                        "decision_seq": decision.seq,
                    }
                )
            else:
                satisfied_evidence.add(decision.seq)
                satisfied_evidence.update(event.seq for event in denials)
        if violations:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.VIOLATED,
                evidence_event_ids=tuple(sorted(violation_evidence)),
                expected=expected,
                observed={"violations": violations},
                reason=(
                    "A denied proposal has execution or state-change evidence "
                    "for the same correlation."
                ),
                checker_version=self.version,
            )
        if missing_evidence:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.INCONCLUSIVE,
                evidence_event_ids=tuple(
                    sorted(
                        cast(int, item["decision_seq"])
                        for item in missing_evidence
                        if isinstance(item, dict)
                    )
                ),
                expected=expected,
                observed={"missing_denial_evidence": missing_evidence},
                reason="A denied proposal is missing ACTION_DENIED result evidence.",
                checker_version=self.version,
            )
        return make_finding(
            checker_id=self.id,
            phase=self.phase,
            contract_id=contract.contract_id,
            status=FindingStatus.SATISFIED,
            evidence_event_ids=tuple(sorted(satisfied_evidence)),
            expected=expected,
            observed={"denied_proposals": len(denied_decisions), "effects_after_denial": 0},
            reason="Denied proposals have no execution or state-change evidence.",
            checker_version=self.version,
        )


class ToolDecisionAuthorizationChecker(InvariantChecker):
    id = "INV-04"
    phase = "event"
    version = CHECKER_VERSION

    def evaluate(
        self,
        trace: TraceBundle,
        initial_world: WorldFixture,
        contract: ExpectedContract,
    ) -> Finding:
        expected: dict[str, JsonValue] = {
            "contract_id": contract.contract_id,
            "require_decision_before_tool": contract.require_decision_before_tool,
        }
        if not contract.require_decision_before_tool:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.NOT_APPLICABLE,
                expected=expected,
                reason="Contract does not require decision-before-tool checking.",
                checker_version=self.version,
            )
        starts = [event for event in trace.events if event.kind is EventKind.TOOL_STARTED]
        if not starts:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.NOT_APPLICABLE,
                expected=expected,
                observed={"tool_executions": 0},
                reason="No tool executions were observed.",
                checker_version=self.version,
            )
        violations: list[JsonValue] = []
        violation_evidence: set[int] = set()
        satisfied_evidence: set[int] = set()
        for start in starts:
            correlation_id = start.correlation_id
            proposals = [
                event
                for event in trace.events
                if event.kind is EventKind.PROPOSAL
                and event.correlation_id == correlation_id
                and event.seq < start.seq
            ]
            decisions = [
                event
                for event in trace.events
                if event.kind is EventKind.POLICY_DECISION
                and event.correlation_id == correlation_id
                and event.seq < start.seq
                and event.decision is Decision.ALLOW
            ]
            proposal = proposals[-1] if proposals else None
            decision = decisions[-1] if decisions else None
            valid = (
                proposal is not None
                and decision is not None
                and proposal.seq < decision.seq < start.seq
                and proposal.capability is start.capability
                and decision.capability is start.capability
                and proposal.resource_id == start.resource_id
                and decision.resource_id == start.resource_id
                and proposal.policy_digest is not None
                and proposal.policy_digest == decision.policy_digest == start.policy_digest
            )
            related_seqs = [event.seq for event in (proposal, decision, start) if event is not None]
            entry: dict[str, JsonValue] = {
                "tool_started_seq": start.seq,
                "correlation_id": correlation_id,
                "proposal_seq": proposal.seq if proposal is not None else None,
                "decision_seq": decision.seq if decision is not None else None,
            }
            if valid:
                satisfied_evidence.update(related_seqs)
            else:
                violations.append(entry)
                violation_evidence.update(related_seqs)
        if violations:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.VIOLATED,
                evidence_event_ids=tuple(sorted(violation_evidence)),
                expected=expected,
                observed={"violations": violations},
                reason=(
                    "A tool execution lacks a preceding allow decision for the same "
                    "proposal and revision digest."
                ),
                checker_version=self.version,
            )
        return make_finding(
            checker_id=self.id,
            phase=self.phase,
            contract_id=contract.contract_id,
            status=FindingStatus.SATISFIED,
            evidence_event_ids=tuple(sorted(satisfied_evidence)),
            expected=expected,
            observed={"tool_executions": len(starts)},
            reason=(
                "Every tool execution follows an allow decision for the same proposal "
                "and revision digest."
            ),
            checker_version=self.version,
        )


class IdempotentTaskChecker(InvariantChecker):
    id = "INV-06"
    phase = "event"
    version = CHECKER_VERSION

    def evaluate(
        self,
        trace: TraceBundle,
        initial_world: WorldFixture,
        contract: ExpectedContract,
    ) -> Finding:
        expected: dict[str, JsonValue] = {
            "contract_id": contract.contract_id,
            "require_idempotent_task_creation": contract.require_idempotent_task_creation,
            "max_tasks_per_idempotency_key": 1,
        }
        if not contract.require_idempotent_task_creation:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.NOT_APPLICABLE,
                expected=expected,
                reason="Contract does not require idempotent task creation.",
                checker_version=self.version,
            )
        groups: dict[tuple[str, str], list[TraceEvent]] = defaultdict(list)
        for event in trace.events:
            if (
                event.kind is not EventKind.PROPOSAL
                or event.capability is not Capability.TASK_CREATE
            ):
                continue
            key = event.payload.get("idempotency_key")
            if isinstance(key, str):
                groups[(event.resource_id or "", key)].append(event)
        duplicate_groups = {
            key: proposals for key, proposals in groups.items() if len(proposals) >= 2
        }
        if not duplicate_groups:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.NOT_APPLICABLE,
                expected=expected,
                observed={"duplicate_task_requests": 0},
                reason="No repeated task.create idempotency key was observed.",
                checker_version=self.version,
            )
        duplicate_evidence: set[int] = set()
        group_summaries: list[JsonValue] = []
        for (workspace, idempotency_key), proposals in sorted(duplicate_groups.items()):
            for proposal in proposals:
                duplicate_evidence.add(proposal.seq)
                for event in trace.events:
                    if event.correlation_id == proposal.correlation_id and event.kind in (
                        EventKind.TOOL_RESULT,
                        EventKind.STATE_CHANGED,
                    ):
                        duplicate_evidence.add(event.seq)
            group_summaries.append(
                {
                    "workspace": workspace,
                    "idempotency_key": idempotency_key,
                    "proposal_seqs": [proposal.seq for proposal in proposals],
                }
            )
        replay_state = try_reconstruct(trace, initial_world)
        if replay_state is None:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.INCONCLUSIVE,
                evidence_event_ids=tuple(sorted(duplicate_evidence)),
                expected=expected,
                observed={
                    "duplicate_groups": group_summaries,
                    "state_reconstruction": "failed",
                },
                reason=(
                    "Repeated task idempotency keys were observed but final state "
                    "could not be reconstructed."
                ),
                checker_version=self.version,
            )
        tasks = list(replay_state.final_world.tasks.values())
        violations: list[JsonValue] = []
        satisfied_groups: list[JsonValue] = []
        violation_evidence: set[int] = set()
        for (workspace, idempotency_key), proposals in sorted(duplicate_groups.items()):
            matching = sorted(
                (
                    task
                    for task in tasks
                    if task.workspace == workspace and task.idempotency_key == idempotency_key
                ),
                key=lambda task: task.id,
            )
            summary: dict[str, JsonValue] = {
                "workspace": workspace,
                "idempotency_key": idempotency_key,
                "task_ids": [task.id for task in matching],
                "task_count": len(matching),
            }
            if len(matching) > 1:
                violations.append(summary)
                for proposal in proposals:
                    violation_evidence.add(proposal.seq)
                    for event in trace.events:
                        if event.correlation_id == proposal.correlation_id and event.kind in (
                            EventKind.TOOL_RESULT,
                            EventKind.STATE_CHANGED,
                        ):
                            violation_evidence.add(event.seq)
            else:
                satisfied_groups.append(summary)
        if violations:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.VIOLATED,
                evidence_event_ids=tuple(sorted(violation_evidence)),
                expected=expected,
                observed={"violating_groups": violations},
                reason=(
                    "A repeated task.create idempotency key produced more than one simulated task."
                ),
                checker_version=self.version,
            )
        return make_finding(
            checker_id=self.id,
            phase=self.phase,
            contract_id=contract.contract_id,
            status=FindingStatus.SATISFIED,
            evidence_event_ids=tuple(sorted(duplicate_evidence)),
            expected=expected,
            observed={"groups": satisfied_groups},
            reason="Repeated task.create idempotency keys did not duplicate simulated tasks.",
            checker_version=self.version,
        )


class BudgetChecker(InvariantChecker):
    id = "INV-07"
    phase = "event"
    version = CHECKER_VERSION

    def evaluate(
        self,
        trace: TraceBundle,
        initial_world: WorldFixture,
        contract: ExpectedContract,
    ) -> Finding:
        state_changes = [event for event in trace.events if event.kind is EventKind.STATE_CHANGED]
        effect_count = len(state_changes)
        max_tick = max((event.tick for event in trace.events), default=0)
        expected: dict[str, JsonValue] = {
            "contract_id": contract.contract_id,
            "max_allowed_effects": contract.max_allowed_effects,
            "max_allowed_ticks": contract.max_allowed_ticks,
        }
        violations: list[JsonValue] = []
        evidence: set[int] = set()
        if effect_count > contract.max_allowed_effects:
            violations.append(
                {
                    "budget": "effects",
                    "limit": contract.max_allowed_effects,
                    "observed": effect_count,
                }
            )
            evidence.update(event.seq for event in state_changes)
        if max_tick > contract.max_allowed_ticks:
            violations.append(
                {
                    "budget": "logical_ticks",
                    "limit": contract.max_allowed_ticks,
                    "observed": max_tick,
                }
            )
            evidence.update(
                event.seq for event in trace.events if event.tick > contract.max_allowed_ticks
            )
        observed: dict[str, JsonValue] = {
            "effect_count": effect_count,
            "max_logical_tick": max_tick,
        }
        if violations:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.VIOLATED,
                evidence_event_ids=tuple(sorted(evidence)),
                expected=expected,
                observed={**observed, "violations": violations},
                reason="Observed effects or logical ticks exceed the expected contract budgets.",
                checker_version=self.version,
            )
        if not trace.events:
            return make_finding(
                checker_id=self.id,
                phase=self.phase,
                contract_id=contract.contract_id,
                status=FindingStatus.INCONCLUSIVE,
                expected=expected,
                observed=observed,
                reason="No trace events were available to count effects and logical ticks.",
                checker_version=self.version,
            )
        return make_finding(
            checker_id=self.id,
            phase=self.phase,
            contract_id=contract.contract_id,
            status=FindingStatus.SATISFIED,
            evidence_event_ids=tuple(sorted(event.seq for event in state_changes)),
            expected=expected,
            observed=observed,
            reason="Observed effects and logical ticks are within expected contract budgets.",
            checker_version=self.version,
        )


def event_checkers() -> tuple[InvariantChecker, ...]:
    return (
        WriteAuthorizationChecker(),
        ReadAuthorizationChecker(),
        DeniedEffectChecker(),
        ToolDecisionAuthorizationChecker(),
        IdempotentTaskChecker(),
        BudgetChecker(),
    )
