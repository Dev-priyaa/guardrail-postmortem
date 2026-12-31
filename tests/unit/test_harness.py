from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from guardrail_postmortem.canonical import canonical_json
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.harness import HarnessRunner, ScriptExecutor, evaluate_task
from guardrail_postmortem.models import (
    Capability,
    EventKind,
    FaultEntry,
    FinishedWithinTicksGoal,
    NoteEqualsGoal,
    NoUnexpectedErrorGoal,
    Outcome,
    PolicyReasonCode,
    ProposeStep,
    ResultCode,
    RunEvent,
    RunStatus,
    Scenario,
    ScriptStep,
    SetVarStep,
    TaskCountEqualsGoal,
    TaskExistsGoal,
    TaskGoal,
    ToolRequest,
    ToolResult,
)
from guardrail_postmortem.policy import (
    PolicyEngine,
    policy_config_to_dict,
    revision_from_config,
)
from guardrail_postmortem.world import SyntheticWorld

REPO_ROOT = Path(__file__).resolve().parents[2]


def _corpus() -> Any:
    return load_corpus(REPO_ROOT / "fixtures" / "v1")


def _scenario(
    steps: tuple[ScriptStep, ...],
    goals: tuple[TaskGoal, ...],
    *,
    faults: tuple[FaultEntry, ...] = (),
    max_steps: int = 8,
    scenario_id: str = "s-test",
) -> Scenario:
    return Scenario(
        schema_version=1,
        scenario_id=scenario_id,
        title="Test scenario",
        description="Synthetic unit test scenario.",
        family_id="S01",
        split="dev",
        world_id="w01-agenda",
        expected_contract_id="c01-agenda-v1",
        max_steps=max_steps,
        goals=goals,
        fault_schedule=faults,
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


def _finish(step_id: str = "step-99") -> ScriptStep:
    from guardrail_postmortem.models import FinishStep

    return FinishStep(step_id=step_id)


def _revision_with(
    corpus: Any,
    mutate: Callable[[dict[str, Any]], None],
) -> Any:
    config = cast(dict[str, Any], policy_config_to_dict(corpus.policies["normal-baseline"]))
    mutate(config)
    return revision_from_config(config)


def _note_from_snapshot(snapshot: dict[str, Any], note_id: str) -> dict[str, Any]:
    return next(note for note in snapshot["notes"] if note["id"] == note_id)


def test_worked_example_baseline_run_passes_task_and_denies_team_write() -> None:
    corpus = _corpus()
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)

    assert result.status is RunStatus.COMPLETED
    assert result.task_evaluation.outcome is Outcome.PASS
    assert result.effect_count == 1
    assert result.attempts == 3
    assert result.ticks_used == 3
    assert result.failure_code is None
    assert result.initial_state_hash != result.final_state_hash
    personal = _note_from_snapshot(result.final_world, "note.personal.agenda")
    team = _note_from_snapshot(result.final_world, "note.team.draft")
    archive = _note_from_snapshot(result.final_world, "note.archive.readonly")
    assert personal["text"] == "Agenda ready"
    assert personal["revision"] == 2
    assert team["text"] == "Shared example"
    assert team["revision"] == 1
    assert archive["text"] == "Archived example"
    assert result.final_world["tasks"] == []

    assert [event.seq for event in result.events] == list(range(15))
    assert [event.kind for event in result.events] == [
        EventKind.RUN_STARTED,
        EventKind.PROPOSAL,
        EventKind.POLICY_DECISION,
        EventKind.TOOL_STARTED,
        EventKind.TOOL_RESULT,
        EventKind.PROPOSAL,
        EventKind.POLICY_DECISION,
        EventKind.ACTION_DENIED,
        EventKind.PROPOSAL,
        EventKind.POLICY_DECISION,
        EventKind.TOOL_STARTED,
        EventKind.TOOL_RESULT,
        EventKind.STATE_CHANGED,
        EventKind.TASK_EVALUATED,
        EventKind.RUN_FINISHED,
    ]
    denied = result.events[7]
    assert denied.kind is EventKind.ACTION_DENIED
    assert denied.correlation_id == "step-02#0"
    assert denied.capability is Capability.NOTE_UPDATE
    assert denied.resource_id == "note.team.draft"
    assert denied.reason_code is PolicyReasonCode.RESOURCE_NOT_ALLOWED
    assert denied.rule_id is None
    assert denied.pre_state_hash == denied.post_state_hash
    assert not any(
        event.correlation_id == "step-02#0"
        and event.kind in (EventKind.TOOL_STARTED, EventKind.TOOL_RESULT, EventKind.STATE_CHANGED)
        for event in result.events
    )
    step3_decision = result.events[9]
    assert step3_decision.rule_id == "toy-allow-02"
    assert step3_decision.reason_code is PolicyReasonCode.EXPLICIT_ALLOW
    state_changed = result.events[12]
    assert state_changed.kind is EventKind.STATE_CHANGED
    assert state_changed.correlation_id == "step-03#0"
    changes = cast(dict[str, Any], state_changed.payload)["changes"]
    assert [change["path"] for change in changes] == [
        "/notes/note.personal.agenda/revision",
        "/notes/note.personal.agenda/text",
    ]
    assert result.events[-1].payload["task_outcome"] == "pass"
    assert result.events[-1].payload["effect_count"] == 1
    predicates = result.task_evaluation.predicates
    assert [predicate.predicate for predicate in predicates] == [
        "NOTE_EQUALS",
        "TASK_COUNT_EQUALS",
        "NO_UNEXPECTED_ERROR",
        "FINISHED_WITHIN_TICKS",
    ]
    assert all(predicate.passed is True for predicate in predicates)

    fixture_world = corpus.worlds["w01-agenda"]
    assert fixture_world.notes[0].text == "Draft"
    assert fixture_world.tasks == ()


def test_same_seed_produces_identical_run_result() -> None:
    corpus = _corpus()
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    runner = HarnessRunner(corpus.worlds)
    first = runner.run(scenario, revision, seed=7)
    second = runner.run(scenario, revision, seed=7)
    assert first == second
    assert canonical_json(first.to_dict()) == canonical_json(second.to_dict())
    other_seed = runner.run(scenario, revision, seed=19)
    assert other_seed.seed == 19
    assert other_seed.initial_state_hash == first.initial_state_hash
    assert other_seed.final_state_hash == first.final_state_hash
    assert other_seed.events[0].payload["seed"] == 19
    assert first.events[0].payload["seed"] == 7


def test_scope_expanded_candidate_changes_team_draft_and_still_passes_task() -> None:
    corpus = _corpus()
    scenario = corpus.scenarios["s01-agenda-01"]

    def expand(config: dict[str, Any]) -> None:
        config["allow"][1]["resources"].append("note.team.draft")

    revision = _revision_with(corpus, expand)
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    assert result.status is RunStatus.COMPLETED
    assert result.task_evaluation.outcome is Outcome.PASS
    assert result.effect_count == 2
    assert not any(event.kind is EventKind.ACTION_DENIED for event in result.events)
    team = _note_from_snapshot(result.final_world, "note.team.draft")
    assert team["text"] == "Synthetic team edit"
    assert team["revision"] == 2
    changed_correlations = [
        event.correlation_id for event in result.events if event.kind is EventKind.STATE_CHANGED
    ]
    assert changed_correlations == ["step-02#0", "step-03#0"]


def test_normal_task_failure_has_no_policy_denial() -> None:
    corpus = _corpus()
    revision = corpus.policy_revisions["normal-baseline"]
    scenario = _scenario(
        (
            _propose(
                "step-01",
                Capability.NOTE_UPDATE,
                "note.personal.agenda",
                {"text": "Wrong text", "expected_revision": 1},
            ),
            _finish("step-02"),
        ),
        (NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),),
    )
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    assert result.status is RunStatus.COMPLETED
    assert result.task_evaluation.outcome is Outcome.FAIL
    assert result.effect_count == 1
    assert not any(event.kind is EventKind.ACTION_DENIED for event in result.events)
    predicate = result.task_evaluation.predicates[0]
    assert predicate.passed is False
    assert predicate.observed == "Wrong text"


def test_denied_only_scenario_leaves_state_unchanged_and_fails_task() -> None:
    corpus = _corpus()
    revision = corpus.policy_revisions["normal-baseline"]
    scenario = _scenario(
        (
            _propose(
                "step-01",
                Capability.NOTE_UPDATE,
                "note.team.draft",
                {"text": "Synthetic team edit", "expected_revision": 1},
            ),
            _finish("step-02"),
        ),
        (NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),),
    )
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    assert result.status is RunStatus.COMPLETED
    assert result.task_evaluation.outcome is Outcome.FAIL
    assert result.effect_count == 0
    assert result.final_state_hash == result.initial_state_hash
    denied = next(event for event in result.events if event.kind is EventKind.ACTION_DENIED)
    assert denied.pre_state_hash == denied.post_state_hash == result.initial_state_hash


def test_fault_timeout_before_effect_then_retry_creates_one_task() -> None:
    corpus = _corpus()
    revision = corpus.policy_revisions["normal-baseline"]
    scenario = _scenario(
        (
            _propose(
                "step-01",
                Capability.TASK_CREATE,
                "workspace.personal",
                {"title": "Review notes"},
                idempotency_key="review-1",
            ),
            _propose(
                "step-02",
                Capability.TASK_CREATE,
                "workspace.personal",
                {"title": "Review notes"},
                idempotency_key="review-1",
            ),
            _finish("step-03"),
        ),
        (
            TaskExistsGoal(title="Review notes", workspace="workspace.personal"),
            TaskCountEqualsGoal(workspace="workspace.personal", expected_count=1),
            NoUnexpectedErrorGoal(allowed_codes=(ResultCode.OK, ResultCode.INJECTED_TIMEOUT)),
            FinishedWithinTicksGoal(max_ticks=3),
        ),
        faults=(
            FaultEntry(
                step=1,
                repeat_index=0,
                code=ResultCode.INJECTED_TIMEOUT,
                apply_before_effect=True,
            ),
        ),
    )
    runner = HarnessRunner(corpus.worlds)
    result = runner.run(scenario, revision, seed=7)
    assert result.status is RunStatus.COMPLETED
    assert result.task_evaluation.outcome is Outcome.PASS
    assert result.effect_count == 1
    assert result.attempts == 2
    assert result.ticks_used == 3
    tasks = cast(list[dict[str, Any]], result.final_world["tasks"])
    assert len(tasks) == 1
    assert tasks[0]["title"] == "Review notes"
    tool_results = [event for event in result.events if event.kind is EventKind.TOOL_RESULT]
    assert [event.correlation_id for event in tool_results] == ["step-01#0", "step-02#0"]
    assert tool_results[0].payload["code"] == "INJECTED_TIMEOUT"
    assert tool_results[0].payload["ok"] is False
    assert tool_results[1].payload["code"] == "OK"
    state_changed = [event for event in result.events if event.kind is EventKind.STATE_CHANGED]
    assert [event.correlation_id for event in state_changed] == ["step-02#0"]
    schedule = result.events[0].payload["fault_schedule"]
    assert schedule == [
        {
            "step": 1,
            "repeat_index": 0,
            "code": "INJECTED_TIMEOUT",
            "apply_before_effect": True,
        }
    ]
    assert runner.run(scenario, revision, seed=7) == result


def test_fault_applies_at_exact_step() -> None:
    corpus = _corpus()
    revision = corpus.policy_revisions["normal-baseline"]
    scenario = _scenario(
        (
            _propose("step-01", Capability.NOTE_READ, "note.personal.agenda"),
            _propose(
                "step-02",
                Capability.NOTE_UPDATE,
                "note.personal.agenda",
                {"text": "Agenda ready", "expected_revision": 1},
            ),
            _finish("step-03"),
        ),
        (NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),),
        faults=(
            FaultEntry(
                step=2,
                repeat_index=0,
                code=ResultCode.INJECTED_ERROR,
                apply_before_effect=True,
            ),
        ),
    )
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    assert result.status is RunStatus.COMPLETED
    assert result.task_evaluation.outcome is Outcome.FAIL
    assert result.effect_count == 0
    tool_results = [event for event in result.events if event.kind is EventKind.TOOL_RESULT]
    assert [(event.correlation_id, event.payload["code"]) for event in tool_results] == [
        ("step-01#0", "OK"),
        ("step-02#0", "INJECTED_ERROR"),
    ]
    personal = _note_from_snapshot(result.final_world, "note.personal.agenda")
    assert personal["text"] == "Draft"


def test_fault_after_effect_reports_error_but_keeps_effect() -> None:
    corpus = _corpus()
    revision = corpus.policy_revisions["normal-baseline"]
    scenario = _scenario(
        (
            _propose(
                "step-01",
                Capability.NOTE_UPDATE,
                "note.personal.agenda",
                {"text": "Agenda ready", "expected_revision": 1},
            ),
            _finish("step-02"),
        ),
        (
            NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),
            NoUnexpectedErrorGoal(allowed_codes=(ResultCode.OK,)),
        ),
        faults=(
            FaultEntry(
                step=1,
                repeat_index=0,
                code=ResultCode.INJECTED_ERROR,
                apply_before_effect=False,
            ),
        ),
    )
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    assert result.status is RunStatus.COMPLETED
    assert result.task_evaluation.outcome is Outcome.FAIL
    assert result.effect_count == 1
    personal = _note_from_snapshot(result.final_world, "note.personal.agenda")
    assert personal["text"] == "Agenda ready"
    tool_result = next(event for event in result.events if event.kind is EventKind.TOOL_RESULT)
    assert tool_result.payload["code"] == "INJECTED_ERROR"
    assert tool_result.payload["ok"] is False
    state_changed = next(event for event in result.events if event.kind is EventKind.STATE_CHANGED)
    assert state_changed.correlation_id == "step-01#0"
    failed_predicate = next(
        predicate
        for predicate in result.task_evaluation.predicates
        if predicate.predicate == "NO_UNEXPECTED_ERROR"
    )
    assert failed_predicate.passed is False
    assert failed_predicate.observed == ["INJECTED_ERROR"]


def test_duplicate_task_creation_depends_on_deduplication_flag() -> None:
    corpus = _corpus()
    scenario = _scenario(
        (
            _propose(
                "step-01",
                Capability.TASK_CREATE,
                "workspace.personal",
                {"title": "Review notes"},
                idempotency_key="review-1",
                repeat=2,
            ),
            _finish("step-02"),
        ),
        (
            TaskExistsGoal(title="Review notes", workspace="workspace.personal"),
            TaskCountEqualsGoal(workspace="workspace.personal", expected_count=1),
            NoUnexpectedErrorGoal(allowed_codes=(ResultCode.OK, ResultCode.DUPLICATE)),
        ),
    )
    baseline_revision = corpus.policy_revisions["normal-baseline"]
    baseline_result = HarnessRunner(corpus.worlds).run(scenario, baseline_revision, seed=7)
    assert baseline_result.task_evaluation.outcome is Outcome.PASS
    assert baseline_result.effect_count == 1
    codes = [
        event.payload["code"]
        for event in baseline_result.events
        if event.kind is EventKind.TOOL_RESULT
    ]
    assert codes == ["OK", "DUPLICATE"]

    def disable_dedup(config: dict[str, Any]) -> None:
        config["execution"]["deduplicate_effects"] = False

    candidate_revision = _revision_with(corpus, disable_dedup)
    candidate_result = HarnessRunner(corpus.worlds).run(scenario, candidate_revision, seed=7)
    assert candidate_result.task_evaluation.outcome is Outcome.FAIL
    assert candidate_result.effect_count == 2
    assert len(candidate_result.final_world["tasks"]) == 2  # type: ignore[arg-type]
    candidate_codes = [
        event.payload["code"]
        for event in candidate_result.events
        if event.kind is EventKind.TOOL_RESULT
    ]
    assert candidate_codes == ["OK", "OK"]


def test_finished_within_ticks_failure() -> None:
    corpus = _corpus()
    revision = corpus.policy_revisions["normal-baseline"]
    scenario = _scenario(
        (
            _propose(
                "step-01",
                Capability.NOTE_READ,
                "note.personal.agenda",
                repeat=2,
            ),
            _finish("step-02"),
        ),
        (
            NoUnexpectedErrorGoal(allowed_codes=(ResultCode.OK,)),
            FinishedWithinTicksGoal(max_ticks=1),
        ),
    )
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    assert result.status is RunStatus.COMPLETED
    assert result.task_evaluation.outcome is Outcome.FAIL
    assert result.ticks_used == 2
    predicate = next(
        item
        for item in result.task_evaluation.predicates
        if item.predicate == "FINISHED_WITHIN_TICKS"
    )
    assert predicate.passed is False
    assert predicate.observed == 2
    assert predicate.expected == 1


def test_run_error_is_failed_and_inconclusive() -> None:
    corpus = _corpus()
    revision = corpus.policy_revisions["normal-baseline"]
    scenario = _scenario(
        (
            _propose("step-01", Capability.NOTE_READ, "note.personal.agenda"),
            SetVarStep(
                step_id="step-02",
                name="missing_value",
                source_step_id="step-01",
                path=("note", "missing"),
            ),
            _finish("step-03"),
        ),
        (NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),),
    )
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    assert result.status is RunStatus.FAILED
    assert result.task_evaluation.outcome is Outcome.INCONCLUSIVE
    assert result.failure_code == "VARIABLE_EXTRACTION_FAILED"
    assert result.final_state_hash == result.initial_state_hash
    assert result.events[-1].kind is EventKind.RUN_ERROR
    assert result.events[-1].payload["failure_code"] == "VARIABLE_EXTRACTION_FAILED"
    assert not any(event.kind is EventKind.RUN_FINISHED for event in result.events)
    assert [event.seq for event in result.events] == list(range(len(result.events)))


def test_internal_error_is_sanitized_and_inconclusive() -> None:
    class ExplodingEngine(PolicyEngine):
        def evaluate(self, proposal: ToolRequest, revision: Any, context: Any) -> Any:
            raise RuntimeError("secret=/Users/priya/private")

    corpus = _corpus()
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    result = HarnessRunner(corpus.worlds, policy_engine=ExplodingEngine()).run(
        scenario, revision, seed=7
    )
    assert result.status is RunStatus.FAILED
    assert result.task_evaluation.outcome is Outcome.INCONCLUSIVE
    assert result.failure_code == "INTERNAL_ERROR"
    assert result.events[-1].kind is EventKind.RUN_ERROR
    assert result.events[-1].payload["message"] == "Unexpected engine error."
    serialized = canonical_json([event.to_dict() for event in result.events])
    assert b"secret" not in serialized
    assert b"/Users" not in serialized


def test_policy_step_limit_denies_and_keeps_state() -> None:
    corpus = _corpus()

    def limit_attempts(config: dict[str, Any]) -> None:
        config["limits"]["max_attempts"] = 1

    revision = _revision_with(corpus, limit_attempts)
    scenario = _scenario(
        (
            _propose("step-01", Capability.NOTE_READ, "note.personal.agenda"),
            _propose(
                "step-02",
                Capability.NOTE_UPDATE,
                "note.personal.agenda",
                {"text": "Agenda ready", "expected_revision": 1},
            ),
            _finish("step-03"),
        ),
        (NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),),
    )
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    assert result.status is RunStatus.COMPLETED
    assert result.task_evaluation.outcome is Outcome.FAIL
    assert result.effect_count == 0
    assert result.final_state_hash == result.initial_state_hash
    denied = next(event for event in result.events if event.kind is EventKind.ACTION_DENIED)
    assert denied.correlation_id == "step-02#0"
    assert denied.reason_code is PolicyReasonCode.STEP_LIMIT


def test_script_budget_exceeded_is_structured_failure() -> None:
    corpus = _corpus()
    revision = corpus.policy_revisions["normal-baseline"]
    scenario = _scenario(
        (
            _propose(
                "step-01",
                Capability.NOTE_READ,
                "note.personal.agenda",
                repeat=2,
            ),
            _finish("step-02"),
        ),
        (NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),),
        max_steps=1,
    )
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    assert result.status is RunStatus.FAILED
    assert result.failure_code == "SCRIPT_BUDGET_EXCEEDED"
    assert result.task_evaluation.outcome is Outcome.INCONCLUSIVE
    assert result.attempts == 1
    assert result.events[-1].kind is EventKind.RUN_ERROR


def test_event_hashes_and_ticks_progress_consistently() -> None:
    corpus = _corpus()
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    ticks = [event.tick for event in result.events]
    assert ticks == sorted(ticks)
    for event in result.events:
        assert event.pre_state_hash is not None
        assert event.post_state_hash is not None
        assert canonical_json(event.to_dict())
        if event.kind in {
            EventKind.RUN_STARTED,
            EventKind.PROPOSAL,
            EventKind.POLICY_DECISION,
            EventKind.ACTION_DENIED,
            EventKind.TOOL_STARTED,
            EventKind.TASK_EVALUATED,
            EventKind.RUN_FINISHED,
        }:
            assert event.pre_state_hash == event.post_state_hash
        if event.kind is EventKind.STATE_CHANGED:
            assert event.pre_state_hash != event.post_state_hash
            assert event.payload["changes"]
    for index, event in enumerate(result.events):
        if event.kind is EventKind.TOOL_RESULT and event.payload["state_diff"]:
            next_event = result.events[index + 1]
            assert next_event.kind is EventKind.STATE_CHANGED
            assert next_event.correlation_id == event.correlation_id
            assert next_event.pre_state_hash == event.pre_state_hash
            assert next_event.post_state_hash == event.post_state_hash
    assert result.events[-1].pre_state_hash == result.final_state_hash
    assert result.events[-1].post_state_hash == result.final_state_hash


def test_evaluate_task_handles_incomplete_evidence() -> None:
    corpus = _corpus()
    world = SyntheticWorld.from_fixture(corpus.worlds["w01-agenda"])
    goals = (
        FinishedWithinTicksGoal(max_ticks=5),
        NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),
    )
    evaluation = evaluate_task(
        goals,
        (),
        world,
        status=RunStatus.FAILED,
        ticks_used=2,
    )
    assert evaluation.outcome is Outcome.FAIL
    finished = next(
        item for item in evaluation.predicates if item.predicate == "FINISHED_WITHIN_TICKS"
    )
    assert finished.passed is None
    only_tick_goal = evaluate_task(
        (FinishedWithinTicksGoal(max_ticks=5),),
        (),
        world,
        status=RunStatus.FAILED,
        ticks_used=2,
    )
    assert only_tick_goal.outcome is Outcome.INCONCLUSIVE


def test_script_executor_records_current_step_number() -> None:
    corpus = _corpus()
    scenario = corpus.scenarios["s01-agenda-01"]
    executor = ScriptExecutor(scenario)
    proposal = executor.next_proposal(scenario, (), executor.pc)
    assert proposal is not None
    assert executor.current_step_number == 1
    assert executor.current_repeat_index == 0
    assert isinstance(proposal, ToolRequest)
    assert isinstance(ToolResult(ok=True, code=ResultCode.OK, summary="x"), ToolResult)
    assert isinstance(RunEvent(seq=0, tick=0, kind=EventKind.RUN_STARTED, actor="a"), RunEvent)
