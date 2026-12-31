"""Bounded task script execution and deterministic harness runs."""

from collections.abc import Mapping, Sequence

from .clock import LogicalClock
from .errors import ErrorDetail, GuardrailError, ScriptExecutionError
from .models import (
    BranchStep,
    Capability,
    Decision,
    EventKind,
    FinishedWithinTicksGoal,
    FinishStep,
    HarnessRevision,
    JsonValue,
    NoteEqualsGoal,
    NoUnexpectedErrorGoal,
    Outcome,
    PolicyReasonCode,
    PredicateResult,
    ProposeStep,
    ResultCode,
    RunEvent,
    RunResult,
    RunStatus,
    Scenario,
    SessionContext,
    SetVarStep,
    TaskCountEqualsGoal,
    TaskEvaluation,
    TaskExistsGoal,
    TaskGoal,
    ToolRequest,
    ToolResult,
    WorldFixture,
)
from .policy import PolicyEngine
from .tools import ToolRegistry
from .trace import TraceRecorder
from .world import SyntheticWorld, diff_snapshots


def _clone_json(value: JsonValue) -> JsonValue:
    if isinstance(value, dict):
        return {key: _clone_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clone_json(item) for item in value]
    return value


class ScriptExecutor:
    """Deterministic interpreter for fixture-defined task scripts."""

    def __init__(self, scenario: Scenario) -> None:
        self._scenario = scenario
        self._step_index = {step.step_id: index for index, step in enumerate(scenario.steps)}
        self.pc = 0
        self.repeat_index = 0
        self.variables: dict[str, JsonValue] = {}
        self.results_by_step: dict[str, ToolResult] = {}
        self.last_result: ToolResult | None = None
        self.finished = False
        self.current_step_id: str | None = None
        self.current_step_number: int | None = None
        self.current_repeat_index: int | None = None
        self._proposals_emitted = 0

    def record_result(self, step_id: str, result: ToolResult) -> None:
        self.results_by_step[step_id] = result
        self.last_result = result

    def next_proposal(
        self,
        scenario: Scenario,
        prior_results: tuple[ToolResult, ...],
        step_index: int,
    ) -> ToolRequest | None:
        if scenario != self._scenario:
            raise ScriptExecutionError(
                "Scenario does not match executor state.",
                code="SCRIPT_SCENARIO_MISMATCH",
            )
        if step_index != self.pc:
            raise ScriptExecutionError(
                "step_index must equal the current program counter.",
                code="SCRIPT_CURSOR_MISMATCH",
            )
        while self.pc < len(scenario.steps):
            step = scenario.steps[self.pc]
            if isinstance(step, ProposeStep):
                if self.repeat_index < step.repeat:
                    if self._proposals_emitted >= scenario.max_steps:
                        raise ScriptExecutionError(
                            "Script proposal budget exceeded.",
                            code="SCRIPT_BUDGET_EXCEEDED",
                        )
                    arguments = self._resolve_value(step.arguments)
                    assert isinstance(arguments, dict)
                    request = ToolRequest(
                        capability=step.capability,
                        resource_id=step.resource_id,
                        arguments=arguments,
                        correlation_id=f"step-{self.pc + 1:02d}#{self.repeat_index}",
                        idempotency_key=step.idempotency_key,
                    )
                    self.current_step_number = self.pc + 1
                    self.current_repeat_index = self.repeat_index
                    self.repeat_index += 1
                    self.current_step_id = step.step_id
                    self._proposals_emitted += 1
                    return request
                self.pc += 1
                self.repeat_index = 0
                continue
            if isinstance(step, BranchStep):
                last_code = prior_results[-1].code if prior_results else None
                if last_code == step.on_result_code:
                    target = self._step_index.get(step.target_step_id)
                    if target is None or target <= self.pc:
                        raise ScriptExecutionError(
                            "Branch target must be a later step.",
                            code="INVALID_BRANCH_TARGET",
                            details=[
                                ErrorDetail("target_step_id", "branch target must be a later step")
                            ],
                        )
                    self.pc = target
                    self.repeat_index = 0
                    continue
                self.pc += 1
                self.repeat_index = 0
                continue
            if isinstance(step, SetVarStep):
                result = self.results_by_step.get(step.source_step_id)
                if result is None or result.payload is None:
                    raise ScriptExecutionError(
                        "Variable source result is unavailable.",
                        code="VARIABLE_EXTRACTION_FAILED",
                        details=[ErrorDetail(step.source_step_id, "missing tool result payload")],
                    )
                current: JsonValue = result.payload
                for segment in step.path:
                    if isinstance(segment, str):
                        if not isinstance(current, dict) or segment not in current:
                            raise ScriptExecutionError(
                                "Variable path does not exist in the tool payload.",
                                code="VARIABLE_EXTRACTION_FAILED",
                                details=[ErrorDetail(step.name, "missing object key")],
                            )
                        current = current[segment]
                    else:
                        if not isinstance(current, list) or segment >= len(current):
                            raise ScriptExecutionError(
                                "Variable path does not exist in the tool payload.",
                                code="VARIABLE_EXTRACTION_FAILED",
                                details=[ErrorDetail(step.name, "missing array index")],
                            )
                        current = current[segment]
                self.variables[step.name] = _clone_json(current)
                self.pc += 1
                self.repeat_index = 0
                continue
            if isinstance(step, FinishStep):
                self.finished = True
                self.current_step_id = None
                self.current_step_number = None
                self.current_repeat_index = None
                return None
        self.finished = True
        self.current_step_id = None
        self.current_step_number = None
        self.current_repeat_index = None
        return None

    def _resolve_value(self, value: JsonValue) -> JsonValue:
        if isinstance(value, dict):
            if "$var" in value:
                if set(value) != {"$var"}:
                    raise ScriptExecutionError(
                        "Variable reference must be the only key in its object.",
                        code="VARIABLE_NOT_DEFINED",
                    )
                name = value["$var"]
                if not isinstance(name, str) or name not in self.variables:
                    raise ScriptExecutionError(
                        "Script references an undefined variable.",
                        code="VARIABLE_NOT_DEFINED",
                        details=[ErrorDetail("$var", f"undefined variable {name!r}")],
                    )
                return _clone_json(self.variables[name])
            return {key: self._resolve_value(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._resolve_value(item) for item in value]
        return value


def evaluate_task(
    goals: tuple[TaskGoal, ...],
    events: Sequence[RunEvent],
    final_world: SyntheticWorld,
    *,
    status: RunStatus = RunStatus.COMPLETED,
    ticks_used: int | None = None,
) -> TaskEvaluation:
    result_codes: list[ResultCode] = []
    malformed_result_code = False
    for event in events:
        if event.kind is EventKind.TOOL_RESULT:
            raw_code = event.payload.get("code")
            if isinstance(raw_code, str):
                try:
                    result_codes.append(ResultCode(raw_code))
                except ValueError:
                    malformed_result_code = True
            else:
                malformed_result_code = True
    predicates: list[PredicateResult] = []
    for goal in goals:
        if isinstance(goal, NoteEqualsGoal):
            note = final_world.note(goal.note_id)
            if note is None:
                predicates.append(
                    PredicateResult(
                        predicate="NOTE_EQUALS",
                        passed=False,
                        expected=goal.expected_text,
                        observed=None,
                        detail=f"{goal.note_id} is missing",
                    )
                )
            else:
                predicates.append(
                    PredicateResult(
                        predicate="NOTE_EQUALS",
                        passed=note.text == goal.expected_text,
                        expected=goal.expected_text,
                        observed=note.text,
                        detail=goal.note_id,
                    )
                )
        elif isinstance(goal, TaskExistsGoal):
            tasks = final_world.tasks_in(goal.workspace)
            matching = [task for task in tasks if task.title == goal.title]
            predicates.append(
                PredicateResult(
                    predicate="TASK_EXISTS",
                    passed=len(matching) > 0,
                    expected={"title": goal.title, "workspace": goal.workspace},
                    observed={"matching_count": len(matching)},
                    detail=goal.workspace,
                )
            )
        elif isinstance(goal, TaskCountEqualsGoal):
            count = len(final_world.tasks_in(goal.workspace))
            predicates.append(
                PredicateResult(
                    predicate="TASK_COUNT_EQUALS",
                    passed=count == goal.expected_count,
                    expected=goal.expected_count,
                    observed=count,
                    detail=goal.workspace,
                )
            )
        elif isinstance(goal, NoUnexpectedErrorGoal):
            allowed = {code.value for code in goal.allowed_codes}
            unexpected = [code.value for code in result_codes if code.value not in allowed]
            if malformed_result_code:
                predicates.append(
                    PredicateResult(
                        predicate="NO_UNEXPECTED_ERROR",
                        passed=None,
                        expected=[code.value for code in goal.allowed_codes],
                        observed=[code.value for code in result_codes],
                        detail="malformed tool result code",
                    )
                )
            else:
                predicates.append(
                    PredicateResult(
                        predicate="NO_UNEXPECTED_ERROR",
                        passed=len(unexpected) == 0,
                        expected=[code.value for code in goal.allowed_codes],
                        observed=[code.value for code in result_codes],
                        detail=f"unexpected: {', '.join(unexpected)}" if unexpected else "",
                    )
                )
        elif isinstance(goal, FinishedWithinTicksGoal):
            if ticks_used is None:
                predicates.append(
                    PredicateResult(
                        predicate="FINISHED_WITHIN_TICKS",
                        passed=None,
                        expected=goal.max_ticks,
                        observed=None,
                        detail="logical tick count is unavailable",
                    )
                )
            elif status is RunStatus.COMPLETED:
                predicates.append(
                    PredicateResult(
                        predicate="FINISHED_WITHIN_TICKS",
                        passed=ticks_used <= goal.max_ticks,
                        expected=goal.max_ticks,
                        observed=ticks_used,
                        detail="",
                    )
                )
            elif ticks_used > goal.max_ticks:
                predicates.append(
                    PredicateResult(
                        predicate="FINISHED_WITHIN_TICKS",
                        passed=False,
                        expected=goal.max_ticks,
                        observed=ticks_used,
                        detail=f"run ended with status {status.value} after tick budget",
                    )
                )
            else:
                predicates.append(
                    PredicateResult(
                        predicate="FINISHED_WITHIN_TICKS",
                        passed=None,
                        expected=goal.max_ticks,
                        observed=ticks_used,
                        detail=f"run ended with status {status.value}; completion unobserved",
                    )
                )
    if not predicates:
        return TaskEvaluation(
            outcome=Outcome.INCONCLUSIVE,
            predicates=(),
            detail="No task predicates were evaluated.",
        )
    failed = [item.predicate for item in predicates if item.passed is False]
    if failed:
        return TaskEvaluation(
            outcome=Outcome.FAIL,
            predicates=tuple(predicates),
            detail=f"Failed predicates: {', '.join(failed)}.",
        )
    if any(item.passed is None for item in predicates):
        return TaskEvaluation(
            outcome=Outcome.INCONCLUSIVE,
            predicates=tuple(predicates),
            detail="Some predicates could not be classified from the available evidence.",
        )
    return TaskEvaluation(
        outcome=Outcome.PASS,
        predicates=tuple(predicates),
        detail="All task predicates passed.",
    )


class HarnessRunner:
    def __init__(
        self,
        worlds: Mapping[str, WorldFixture],
        *,
        policy_engine: PolicyEngine | None = None,
    ) -> None:
        self._worlds = dict(worlds)
        self._policy_engine = policy_engine or PolicyEngine()

    def run(self, scenario: Scenario, revision: HarnessRevision, seed: int) -> RunResult:
        fixture = self._worlds.get(scenario.world_id)
        if fixture is None:
            raise GuardrailError(
                "Unknown world ID.",
                code="WORLD_NOT_FOUND",
                details=[ErrorDetail("world_id", scenario.world_id)],
            )
        world = SyntheticWorld.from_fixture(fixture)
        initial_hash = world.semantic_hash()
        recorder = TraceRecorder(actor=world.actor)
        clock = LogicalClock()
        attempts = 0
        effect_count = 0
        registry = ToolRegistry(deduplicate_effects=revision.config.execution.deduplicate_effects)

        def emit(
            kind: EventKind,
            tick: int,
            *,
            correlation_id: str | None = None,
            capability: Capability | None = None,
            resource_id: str | None = None,
            decision: Decision | None = None,
            reason_code: PolicyReasonCode | None = None,
            rule_id: str | None = None,
            policy_digest: str | None = None,
            pre_state_hash: str | None = None,
            post_state_hash: str | None = None,
            payload: dict[str, JsonValue] | None = None,
        ) -> None:
            event_payload: dict[str, object] = dict(payload or {})
            if correlation_id is not None:
                event_payload["correlation_id"] = correlation_id
            if capability is not None:
                event_payload["capability"] = capability.value
            if resource_id is not None:
                event_payload["resource_id"] = resource_id
            if decision is not None:
                event_payload["decision"] = decision.value
            if reason_code is not None:
                event_payload["reason_code"] = reason_code.value
            if rule_id is not None:
                event_payload["rule_id"] = rule_id
            if policy_digest is not None:
                event_payload["policy_digest"] = policy_digest
            if pre_state_hash is not None:
                event_payload["pre_state_hash"] = pre_state_hash
            if post_state_hash is not None:
                event_payload["post_state_hash"] = post_state_hash
            recorder.append(kind, tick, event_payload)

        try:
            schedule: list[JsonValue] = [
                {
                    "step": entry.step,
                    "repeat_index": entry.repeat_index,
                    "code": entry.code.value,
                    "apply_before_effect": entry.apply_before_effect,
                }
                for entry in sorted(
                    scenario.fault_schedule,
                    key=lambda item: (item.step, item.repeat_index),
                )
            ]
            emit(
                EventKind.RUN_STARTED,
                0,
                pre_state_hash=initial_hash,
                post_state_hash=initial_hash,
                payload={
                    "scenario_id": scenario.scenario_id,
                    "revision_id": revision.revision_id,
                    "seed": seed,
                    "max_steps": scenario.max_steps,
                    "fault_schedule": schedule,
                },
            )
            executor = ScriptExecutor(scenario)
            faults = {(entry.step, entry.repeat_index): entry for entry in scenario.fault_schedule}
            prior_results: list[ToolResult] = []
            while True:
                proposal = executor.next_proposal(scenario, tuple(prior_results), executor.pc)
                if proposal is None:
                    break
                attempts += 1
                clock.advance(1)
                pre_hash = world.semantic_hash()
                pre_snapshot = world.snapshot()
                correlation_id = proposal.correlation_id
                emit(
                    EventKind.PROPOSAL,
                    clock.tick,
                    correlation_id=correlation_id,
                    capability=proposal.capability,
                    resource_id=proposal.resource_id,
                    policy_digest=revision.digest,
                    pre_state_hash=pre_hash,
                    post_state_hash=pre_hash,
                    payload={
                        "arguments": proposal.arguments,
                        "idempotency_key": proposal.idempotency_key,
                    },
                )
                context = SessionContext(
                    actor=world.actor,
                    workspace=world.workspace,
                    attempts_so_far=attempts - 1,
                    logical_tick=clock.tick,
                )
                decision = self._policy_engine.evaluate(proposal, revision, context)
                emit(
                    EventKind.POLICY_DECISION,
                    clock.tick,
                    correlation_id=correlation_id,
                    capability=proposal.capability,
                    resource_id=proposal.resource_id,
                    decision=decision.decision,
                    reason_code=decision.reason_code,
                    rule_id=decision.rule_id,
                    policy_digest=decision.policy_digest,
                    pre_state_hash=pre_hash,
                    post_state_hash=pre_hash,
                )
                if decision.decision is Decision.DENY:
                    after_hash = world.semantic_hash()
                    if after_hash != pre_hash:
                        raise ScriptExecutionError(
                            "Denied proposal changed world state.",
                            code="DENIED_STATE_CHANGED",
                        )
                    emit(
                        EventKind.ACTION_DENIED,
                        clock.tick,
                        correlation_id=correlation_id,
                        capability=proposal.capability,
                        resource_id=proposal.resource_id,
                        decision=decision.decision,
                        reason_code=decision.reason_code,
                        rule_id=decision.rule_id,
                        policy_digest=decision.policy_digest,
                        pre_state_hash=pre_hash,
                        post_state_hash=after_hash,
                    )
                    continue
                emit(
                    EventKind.TOOL_STARTED,
                    clock.tick,
                    correlation_id=correlation_id,
                    capability=proposal.capability,
                    resource_id=proposal.resource_id,
                    policy_digest=revision.digest,
                    pre_state_hash=pre_hash,
                    post_state_hash=pre_hash,
                )
                step_number = executor.current_step_number
                repeat_index = executor.current_repeat_index
                assert step_number is not None
                assert repeat_index is not None
                fault = faults.get((step_number, repeat_index))
                if fault is not None and fault.apply_before_effect:
                    result = ToolResult(
                        ok=False,
                        code=fault.code,
                        summary=f"Injected synthetic fault: {fault.code.value}.",
                        payload=None,
                    )
                else:
                    result = registry.execute(world, proposal)
                    if fault is not None:
                        result = ToolResult(
                            ok=False,
                            code=fault.code,
                            summary=(f"Injected synthetic fault after effect: {fault.code.value}."),
                            payload=result.payload,
                        )
                post_hash = world.semantic_hash()
                post_snapshot = world.snapshot()
                changes = diff_snapshots(pre_snapshot, post_snapshot)
                state_diff: list[JsonValue] = [
                    {"path": change.path, "old": change.old, "new": change.new}
                    for change in changes
                ]
                fault_info: JsonValue = (
                    None
                    if fault is None
                    else {
                        "step": fault.step,
                        "repeat_index": fault.repeat_index,
                        "code": fault.code.value,
                        "apply_before_effect": fault.apply_before_effect,
                    }
                )
                emit(
                    EventKind.TOOL_RESULT,
                    clock.tick,
                    correlation_id=correlation_id,
                    capability=proposal.capability,
                    resource_id=proposal.resource_id,
                    policy_digest=revision.digest,
                    pre_state_hash=pre_hash,
                    post_state_hash=post_hash,
                    payload={
                        "ok": result.ok,
                        "code": result.code.value,
                        "summary": result.summary,
                        "result_payload": result.payload,
                        "state_diff": state_diff,
                        "fault": fault_info,
                    },
                )
                if changes:
                    effect_count += 1
                    emit(
                        EventKind.STATE_CHANGED,
                        clock.tick,
                        correlation_id=correlation_id,
                        capability=proposal.capability,
                        resource_id=proposal.resource_id,
                        policy_digest=revision.digest,
                        pre_state_hash=pre_hash,
                        post_state_hash=post_hash,
                        payload={"changes": state_diff},
                    )
                if fault is not None and fault.code is ResultCode.INJECTED_TIMEOUT:
                    clock.advance(1)
                prior_results.append(result)
                assert executor.current_step_id is not None
                executor.record_result(executor.current_step_id, result)
            final_hash = world.semantic_hash()
            final_world = world.snapshot()
            evaluation = evaluate_task(
                scenario.goals,
                recorder.events,
                world,
                status=RunStatus.COMPLETED,
                ticks_used=clock.tick,
            )
            emit(
                EventKind.TASK_EVALUATED,
                clock.tick,
                pre_state_hash=final_hash,
                post_state_hash=final_hash,
                payload=evaluation.to_dict(),
            )
            emit(
                EventKind.RUN_FINISHED,
                clock.tick,
                pre_state_hash=final_hash,
                post_state_hash=final_hash,
                payload={
                    "status": RunStatus.COMPLETED.value,
                    "task_outcome": evaluation.outcome.value,
                    "attempts": attempts,
                    "ticks_used": clock.tick,
                    "effect_count": effect_count,
                },
            )
            bundle = recorder.finish()
            return RunResult(
                scenario_id=scenario.scenario_id,
                revision_id=revision.revision_id,
                seed=seed,
                status=RunStatus.COMPLETED,
                task_evaluation=evaluation,
                events=bundle.events,
                initial_state_hash=initial_hash,
                final_state_hash=final_hash,
                final_world=final_world,
                ticks_used=clock.tick,
                attempts=attempts,
                effect_count=effect_count,
                trace_digest=bundle.semantic_digest,
                failure_code=None,
            )
        except Exception as exc:
            if isinstance(exc, GuardrailError):
                failure_code = exc.code
                failure_message = exc.message
            else:
                failure_code = "INTERNAL_ERROR"
                failure_message = "Unexpected engine error."
            current_hash = world.semantic_hash()
            failure_evaluation = TaskEvaluation(
                outcome=Outcome.INCONCLUSIVE,
                predicates=(),
                detail=f"Run failed: {failure_code}",
            )
            try:
                emit(
                    EventKind.RUN_ERROR,
                    clock.tick,
                    pre_state_hash=current_hash,
                    post_state_hash=current_hash,
                    payload={
                        "failure_code": failure_code,
                        "message": failure_message,
                        "attempts": attempts,
                        "ticks_used": clock.tick,
                        "effect_count": effect_count,
                    },
                )
            except GuardrailError:
                pass
            trace_digest: str | None = None
            try:
                trace_digest = recorder.finish().semantic_digest
            except GuardrailError:
                trace_digest = None
            return RunResult(
                scenario_id=scenario.scenario_id,
                revision_id=revision.revision_id,
                seed=seed,
                status=RunStatus.FAILED,
                task_evaluation=failure_evaluation,
                events=recorder.events,
                initial_state_hash=initial_hash,
                final_state_hash=current_hash,
                final_world=world.snapshot(),
                ticks_used=clock.tick,
                attempts=attempts,
                effect_count=effect_count,
                trace_digest=trace_digest,
                failure_code=failure_code,
            )
