"""Bounded task script execution for the synthetic harness."""

from .errors import ErrorDetail, ScriptExecutionError
from .models import (
    BranchStep,
    FinishStep,
    JsonValue,
    ProposeStep,
    Scenario,
    SetVarStep,
    ToolRequest,
    ToolResult,
)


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
                return None
        self.finished = True
        self.current_step_id = None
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
