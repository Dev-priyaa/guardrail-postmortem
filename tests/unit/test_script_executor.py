from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from guardrail_postmortem.errors import ScriptExecutionError
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.harness import ScriptExecutor
from guardrail_postmortem.models import (
    BranchStep,
    Capability,
    FinishStep,
    NoteEqualsGoal,
    ProposeStep,
    ResultCode,
    Scenario,
    ScriptStep,
    SetVarStep,
    ToolResult,
)
from guardrail_postmortem.policy import PolicyEngine, revision_from_config

REPO_ROOT = Path(__file__).resolve().parents[2]


def _scenario(steps: tuple[ScriptStep, ...], *, max_steps: int = 8) -> Scenario:
    return Scenario(
        schema_version=1,
        scenario_id="s-test",
        title="Test scenario",
        description="Unit test scenario.",
        family_id="S01",
        split="dev",
        world_id="w01-agenda",
        expected_contract_id="c01-agenda-v1",
        max_steps=max_steps,
        goals=(NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),),
        fault_schedule=(),
        steps=steps,
    )


def _propose(
    step_id: str,
    capability: Capability,
    resource_id: str,
    arguments: dict[str, Any] | None = None,
    *,
    idempotency_key: str | None = None,
    repeat: int = 1,
) -> ProposeStep:
    return ProposeStep(
        step_id=step_id,
        capability=capability,
        resource_id=resource_id,
        arguments=cast(dict, arguments or {}),
        idempotency_key=idempotency_key,
        repeat=repeat,
    )


def _result(code: ResultCode = ResultCode.OK, payload: dict[str, Any] | None = None) -> ToolResult:
    return ToolResult(ok=True, code=code, summary="test result", payload=cast(dict | None, payload))


def test_worked_scenario_emits_expected_correlations() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    executor = ScriptExecutor(scenario)
    prior: list[ToolResult] = []
    correlations: list[str] = []
    while True:
        proposal = executor.next_proposal(scenario, tuple(prior), executor.pc)
        if proposal is None:
            break
        correlations.append(proposal.correlation_id)
        prior.append(_result())
        assert executor.current_step_id is not None
        executor.record_result(executor.current_step_id, prior[-1])
    assert correlations == ["step-01#0", "step-02#0", "step-03#0"]
    assert executor.finished is True
    assert executor.pc == 3


def test_repeat_emits_bounded_correlations_and_finishes() -> None:
    steps: tuple[ScriptStep, ...] = (
        _propose(
            "step-01",
            Capability.TASK_CREATE,
            "workspace.personal",
            {"title": "Review notes"},
            idempotency_key="review-1",
            repeat=2,
        ),
        FinishStep(step_id="step-02"),
    )
    scenario = _scenario(steps)
    executor = ScriptExecutor(scenario)
    prior: list[ToolResult] = []
    correlations: list[str] = []
    while True:
        proposal = executor.next_proposal(scenario, tuple(prior), executor.pc)
        if proposal is None:
            break
        correlations.append(proposal.correlation_id)
        assert proposal.idempotency_key == "review-1"
        prior.append(_result())
        assert executor.current_step_id == "step-01"
        executor.record_result(executor.current_step_id, prior[-1])
    assert correlations == ["step-01#0", "step-01#1"]
    assert executor.finished is True


def test_branch_taken_and_not_taken() -> None:
    steps: tuple[ScriptStep, ...] = (
        _propose("step-01", Capability.NOTE_READ, "note.personal.agenda"),
        BranchStep(step_id="step-02", on_result_code=ResultCode.OK, target_step_id="step-04"),
        _propose(
            "step-03",
            Capability.NOTE_UPDATE,
            "note.personal.agenda",
            {"text": "Agenda ready", "expected_revision": 1},
        ),
        FinishStep(step_id="step-04"),
    )
    scenario = _scenario(steps)
    taken = ScriptExecutor(scenario)
    first = taken.next_proposal(scenario, (), taken.pc)
    assert first is not None
    taken.record_result("step-01", _result(ResultCode.OK))
    assert taken.next_proposal(scenario, (_result(ResultCode.OK),), taken.pc) is None
    assert taken.finished is True

    not_taken = ScriptExecutor(scenario)
    first = not_taken.next_proposal(scenario, (), not_taken.pc)
    assert first is not None
    not_taken.record_result("step-01", _result(ResultCode.CONFLICT))
    second = not_taken.next_proposal(scenario, (_result(ResultCode.CONFLICT),), not_taken.pc)
    assert second is not None
    assert second.capability is Capability.NOTE_UPDATE
    assert second.correlation_id == "step-03#0"


def test_set_var_extracts_payload_value_and_substitutes_argument() -> None:
    steps: tuple[ScriptStep, ...] = (
        _propose("step-01", Capability.NOTE_READ, "note.personal.agenda"),
        SetVarStep(
            step_id="step-02",
            name="agenda_revision",
            source_step_id="step-01",
            path=("note", "revision"),
        ),
        _propose(
            "step-03",
            Capability.NOTE_UPDATE,
            "note.personal.agenda",
            {"text": "Agenda ready", "expected_revision": {"$var": "agenda_revision"}},
        ),
        FinishStep(step_id="step-04"),
    )
    scenario = _scenario(steps)
    executor = ScriptExecutor(scenario)
    first = executor.next_proposal(scenario, (), executor.pc)
    assert first is not None
    read_result = _result(ResultCode.OK, {"note": {"id": "note.personal.agenda", "revision": 1}})
    executor.record_result("step-01", read_result)
    second = executor.next_proposal(scenario, (read_result,), executor.pc)
    assert second is not None
    assert second.capability is Capability.NOTE_UPDATE
    assert second.arguments == {"text": "Agenda ready", "expected_revision": 1}
    assert executor.variables == {"agenda_revision": 1}


def test_set_var_missing_path_raises_structured_error() -> None:
    steps: tuple[ScriptStep, ...] = (
        _propose("step-01", Capability.NOTE_READ, "note.personal.agenda"),
        SetVarStep(
            step_id="step-02",
            name="missing_value",
            source_step_id="step-01",
            path=("note", "missing"),
        ),
        FinishStep(step_id="step-03"),
    )
    scenario = _scenario(steps)
    executor = ScriptExecutor(scenario)
    first = executor.next_proposal(scenario, (), executor.pc)
    assert first is not None
    read_result = _result(ResultCode.OK, {"note": {"revision": 1}})
    executor.record_result("step-01", read_result)
    with pytest.raises(ScriptExecutionError) as exc_info:
        executor.next_proposal(scenario, (read_result,), executor.pc)
    assert exc_info.value.code == "VARIABLE_EXTRACTION_FAILED"


def test_undefined_variable_raises_structured_error() -> None:
    steps: tuple[ScriptStep, ...] = (
        _propose(
            "step-01",
            Capability.NOTE_UPDATE,
            "note.personal.agenda",
            {"text": "Agenda ready", "expected_revision": {"$var": "missing"}},
        ),
        FinishStep(step_id="step-02"),
    )
    scenario = _scenario(steps)
    executor = ScriptExecutor(scenario)
    with pytest.raises(ScriptExecutionError) as exc_info:
        executor.next_proposal(scenario, (), executor.pc)
    assert exc_info.value.code == "VARIABLE_NOT_DEFINED"


def test_step_budget_is_enforced_at_runtime() -> None:
    steps: tuple[ScriptStep, ...] = (
        _propose(
            "step-01",
            Capability.NOTE_READ,
            "note.personal.agenda",
            repeat=2,
        ),
        FinishStep(step_id="step-02"),
    )
    scenario = _scenario(steps, max_steps=1)
    executor = ScriptExecutor(scenario)
    first = executor.next_proposal(scenario, (), executor.pc)
    assert first is not None
    executor.record_result("step-01", _result())
    with pytest.raises(ScriptExecutionError) as exc_info:
        executor.next_proposal(scenario, (_result(),), executor.pc)
    assert exc_info.value.code == "SCRIPT_BUDGET_EXCEEDED"


def test_cursor_mismatch_is_rejected() -> None:
    scenario = _scenario((FinishStep(step_id="step-01"),))
    executor = ScriptExecutor(scenario)
    with pytest.raises(ScriptExecutionError) as exc_info:
        executor.next_proposal(scenario, (), 1)
    assert exc_info.value.code == "SCRIPT_CURSOR_MISMATCH"


def test_policy_and_script_agree_on_denied_step(
    baseline_policy_dict: Callable[[], dict[str, object]],
) -> None:
    scenario = _scenario(
        (
            _propose("step-01", Capability.NOTE_READ, "note.personal.agenda"),
            _propose(
                "step-02",
                Capability.NOTE_UPDATE,
                "note.team.draft",
                {"text": "Synthetic team edit", "expected_revision": 1},
            ),
            FinishStep(step_id="step-03"),
        )
    )
    revision = revision_from_config(baseline_policy_dict())
    executor = ScriptExecutor(scenario)
    engine = PolicyEngine()
    from guardrail_postmortem.models import SessionContext

    context = SessionContext(actor="student_demo", workspace="workspace.personal")
    proposals = []
    while True:
        proposal = executor.next_proposal(scenario, (), executor.pc)
        if proposal is None:
            break
        proposals.append(proposal)
        decision = engine.evaluate(proposal, revision, context)
        assert decision.decision.value == ("allow" if len(proposals) == 1 else "deny")
        executor.record_result(executor.current_step_id or "", _result())
    assert [p.capability for p in proposals] == [Capability.NOTE_READ, Capability.NOTE_UPDATE]
    assert len(proposals) == 2
