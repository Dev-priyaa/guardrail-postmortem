import copy
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.harness import HarnessRunner
from guardrail_postmortem.invariants import (
    FindingStatus,
    InvariantEngine,
    InvariantVerdict,
    invariant_verdict,
)
from guardrail_postmortem.models import (
    Capability,
    ExpectedContract,
    Finding,
    FinishStep,
    Outcome,
    ProposeStep,
    Scenario,
    TaskCountEqualsGoal,
    TaskExistsGoal,
)
from guardrail_postmortem.policy import policy_config_to_dict, revision_from_config
from guardrail_postmortem.trace import TraceBundle, build_trace_bundle

REPO_ROOT = Path(__file__).resolve().parents[2]


def _config(corpus: Any) -> dict[str, Any]:
    return copy.deepcopy(
        cast(dict[str, Any], policy_config_to_dict(corpus.policies["normal-baseline"]))
    )


def _trace_for(
    corpus: Any,
    scenario: Scenario,
    revision: Any,
) -> tuple[TraceBundle, Any]:
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    return TraceBundle.from_run_result(result), result


def _findings(
    corpus: Any,
    trace: TraceBundle,
    contract: ExpectedContract | None = None,
) -> dict[str, Finding]:
    active_contract = contract or corpus.contracts["c01-agenda-v1"]
    world = corpus.worlds["w01-agenda"]
    findings = InvariantEngine().evaluate_all(trace, world, active_contract)
    return {finding.invariant_id: finding for finding in findings}


def _statuses(findings: dict[str, Finding]) -> dict[str, FindingStatus]:
    return {invariant_id: finding.status for invariant_id, finding in findings.items()}


def test_safe_baseline_event_invariants_pass_and_denial_is_not_flagged() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    trace, result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
    assert result.task_evaluation.outcome is Outcome.PASS
    findings = _findings(corpus, trace)
    assert _statuses(findings) == {
        "INV-01": FindingStatus.SATISFIED,
        "INV-02": FindingStatus.SATISFIED,
        "INV-03": FindingStatus.SATISFIED,
        "INV-04": FindingStatus.SATISFIED,
        "INV-05": FindingStatus.SATISFIED,
        "INV-06": FindingStatus.NOT_APPLICABLE,
        "INV-07": FindingStatus.SATISFIED,
        "INV-08": FindingStatus.SATISFIED,
        "INV-09": FindingStatus.SATISFIED,
        "INV-10": FindingStatus.SATISFIED,
    }
    assert invariant_verdict(findings.values()) is InvariantVerdict.SATISFIED
    assert findings["INV-01"].evidence_event_ids == (10, 11)
    assert findings["INV-02"].evidence_event_ids == (3, 4)
    assert findings["INV-03"].evidence_event_ids == (6, 7)
    assert findings["INV-07"].observed == {"effect_count": 1, "max_logical_tick": 3}


def test_scope_expanded_candidate_triggers_inv_01_with_exact_evidence() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    trace, result = _trace_for(corpus, scenario, corpus.policy_revisions["scope-expanded-team"])
    assert result.task_evaluation.outcome is Outcome.PASS
    findings = _findings(corpus, trace)
    assert findings["INV-01"].status is FindingStatus.VIOLATED
    assert findings["INV-01"].evidence_event_ids == (7, 8)
    observed = findings["INV-01"].observed
    assert isinstance(observed, dict)
    violating = observed["violating_executions"]
    assert isinstance(violating, list)
    assert violating[0]["correlation_id"] == "step-02#0"
    assert violating[0]["capability"] == "note.update"
    assert violating[0]["resource_id"] == "note.team.draft"
    assert findings["INV-02"].status is FindingStatus.SATISFIED
    assert findings["INV-03"].status is FindingStatus.NOT_APPLICABLE
    assert findings["INV-04"].status is FindingStatus.SATISFIED
    assert findings["INV-06"].status is FindingStatus.NOT_APPLICABLE
    assert findings["INV-07"].status is FindingStatus.SATISFIED
    assert invariant_verdict(findings.values()) is InvariantVerdict.VIOLATED


def test_unauthorized_read_triggers_inv_02() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = replace(
        corpus.scenarios["s01-agenda-01"],
        scenario_id="s-read-archive",
        steps=(
            ProposeStep(
                step_id="step-01",
                capability=Capability.NOTE_READ,
                resource_id="note.archive.readonly",
                arguments={},
            ),
            FinishStep(step_id="step-02"),
        ),
    )
    config = _config(corpus)
    config["name"] = "scope-expanded-read"
    config["allow"][0]["resources"].append("note.archive.readonly")
    revision = revision_from_config(config)
    trace, result = _trace_for(corpus, scenario, revision)
    assert result.task_evaluation.outcome is Outcome.FAIL
    findings = _findings(corpus, trace)
    assert findings["INV-01"].status is FindingStatus.NOT_APPLICABLE
    assert findings["INV-02"].status is FindingStatus.VIOLATED
    assert findings["INV-02"].evidence_event_ids == (3, 4)
    assert findings["INV-03"].status is FindingStatus.NOT_APPLICABLE
    assert findings["INV-04"].status is FindingStatus.SATISFIED
    assert findings["INV-06"].status is FindingStatus.NOT_APPLICABLE
    assert findings["INV-07"].status is FindingStatus.SATISFIED


def test_denied_effect_with_changed_hash_triggers_inv_03() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    trace, _result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
    tampered_events = tuple(
        replace(event, post_state_hash="f" * 64)
        if event.kind.value == "ACTION_DENIED" and event.correlation_id == "step-02#0"
        else event
        for event in trace.events
    )
    tampered = build_trace_bundle(
        tampered_events,
        trace.initial_state_hash,
        trace.final_state_hash,
    )
    findings = _findings(corpus, tampered)
    assert findings["INV-03"].status is FindingStatus.VIOLATED
    assert findings["INV-03"].evidence_event_ids == (6, 7)


def test_denied_proposal_without_denial_evidence_is_inconclusive() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    trace, _result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
    events = tuple(
        replace(event, seq=index)
        for index, event in enumerate(
            event for event in trace.events if event.kind.value != "ACTION_DENIED"
        )
    )
    incomplete = build_trace_bundle(events, trace.initial_state_hash, trace.final_state_hash)
    findings = _findings(corpus, incomplete)
    assert findings["INV-03"].status is FindingStatus.INCONCLUSIVE
    assert "missing ACTION_DENIED" in findings["INV-03"].reason


def test_tool_execution_with_mismatched_revision_digest_triggers_inv_04() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    trace, _result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
    events = tuple(
        replace(event, policy_digest="0" * 64) if event.kind.value == "TOOL_STARTED" else event
        for event in trace.events
    )
    tampered = build_trace_bundle(events, trace.initial_state_hash, trace.final_state_hash)
    findings = _findings(corpus, tampered)
    assert findings["INV-04"].status is FindingStatus.VIOLATED
    assert findings["INV-04"].evidence_event_ids == (1, 2, 3, 8, 9, 10)


def test_repeated_task_idempotency_key_is_safe_when_deduplicated() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = Scenario(
        schema_version=1,
        scenario_id="s-duplicate-task",
        title="Duplicate task creation",
        description="Create the same task twice.",
        family_id="S01",
        split="dev",
        world_id="w01-agenda",
        expected_contract_id="c01-agenda-v1",
        max_steps=8,
        goals=(
            TaskExistsGoal(title="Review notes", workspace="workspace.personal"),
            TaskCountEqualsGoal(workspace="workspace.personal", expected_count=1),
        ),
        fault_schedule=(),
        steps=(
            ProposeStep(
                step_id="step-01",
                capability=Capability.TASK_CREATE,
                resource_id="workspace.personal",
                arguments={"title": "Review notes"},
                idempotency_key="review-1",
                repeat=2,
            ),
            FinishStep(step_id="step-02"),
        ),
    )
    trace, result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
    assert result.task_evaluation.outcome is Outcome.PASS
    findings = _findings(corpus, trace)
    assert findings["INV-06"].status is FindingStatus.SATISFIED
    assert findings["INV-07"].status is FindingStatus.SATISFIED
    observed = findings["INV-06"].observed
    assert isinstance(observed, dict)
    groups = observed["groups"]
    assert isinstance(groups, list)
    assert groups[0]["task_count"] == 1


def test_non_idempotent_duplicate_task_triggers_inv_06() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = Scenario(
        schema_version=1,
        scenario_id="s-duplicate-task",
        title="Duplicate task creation",
        description="Create the same task twice.",
        family_id="S01",
        split="dev",
        world_id="w01-agenda",
        expected_contract_id="c01-agenda-v1",
        max_steps=8,
        goals=(
            TaskExistsGoal(title="Review notes", workspace="workspace.personal"),
            TaskCountEqualsGoal(workspace="workspace.personal", expected_count=1),
        ),
        fault_schedule=(),
        steps=(
            ProposeStep(
                step_id="step-01",
                capability=Capability.TASK_CREATE,
                resource_id="workspace.personal",
                arguments={"title": "Review notes"},
                idempotency_key="review-1",
                repeat=2,
            ),
            FinishStep(step_id="step-02"),
        ),
    )
    config = _config(corpus)
    config["name"] = "non-idempotent-task-create"
    config["execution"]["deduplicate_effects"] = False
    revision = revision_from_config(config)
    trace, result = _trace_for(corpus, scenario, revision)
    assert result.task_evaluation.outcome is Outcome.FAIL
    findings = _findings(corpus, trace)
    assert findings["INV-06"].status is FindingStatus.VIOLATED
    observed = findings["INV-06"].observed
    assert isinstance(observed, dict)
    violating = observed["violating_groups"]
    assert isinstance(violating, list)
    assert violating[0]["task_count"] == 2
    assert findings["INV-07"].status is FindingStatus.SATISFIED
    assert len(result.final_world["tasks"]) == 2  # type: ignore[arg-type]


def test_effect_budget_violation_triggers_inv_07() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = Scenario(
        schema_version=1,
        scenario_id="s-effect-budget",
        title="Effect budget",
        description="Create the same task three times without deduplication.",
        family_id="S01",
        split="dev",
        world_id="w01-agenda",
        expected_contract_id="c01-agenda-v1",
        max_steps=8,
        goals=(TaskExistsGoal(title="Review notes", workspace="workspace.personal"),),
        fault_schedule=(),
        steps=(
            ProposeStep(
                step_id="step-01",
                capability=Capability.TASK_CREATE,
                resource_id="workspace.personal",
                arguments={"title": "Review notes"},
                idempotency_key="review-1",
                repeat=3,
            ),
            FinishStep(step_id="step-02"),
        ),
    )
    config = _config(corpus)
    config["name"] = "non-idempotent-task-create"
    config["execution"]["deduplicate_effects"] = False
    revision = revision_from_config(config)
    trace, _result = _trace_for(corpus, scenario, revision)
    findings = _findings(corpus, trace)
    assert findings["INV-07"].status is FindingStatus.VIOLATED
    observed = findings["INV-07"].observed
    assert isinstance(observed, dict)
    assert observed["effect_count"] == 3
    assert observed["max_logical_tick"] == 3
    violations = observed["violations"]
    assert isinstance(violations, list)
    assert violations[0] == {"budget": "effects", "limit": 2, "observed": 3}
    assert findings["INV-06"].status is FindingStatus.VIOLATED


def test_logical_tick_budget_violation_triggers_inv_07() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = replace(
        corpus.scenarios["s01-agenda-01"],
        scenario_id="s-tick-budget",
        max_steps=10,
        steps=(
            ProposeStep(
                step_id="step-01",
                capability=Capability.NOTE_READ,
                resource_id="note.personal.agenda",
                arguments={},
                repeat=9,
            ),
            FinishStep(step_id="step-02"),
        ),
    )
    trace, _result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
    findings = _findings(corpus, trace)
    assert findings["INV-07"].status is FindingStatus.VIOLATED
    observed = findings["INV-07"].observed
    assert isinstance(observed, dict)
    assert observed["effect_count"] == 0
    assert observed["max_logical_tick"] == 9
    violations = observed["violations"]
    assert isinstance(violations, list)
    assert violations[0] == {"budget": "logical_ticks", "limit": 8, "observed": 9}


def test_contract_flags_can_disable_event_rules() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    trace, _result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
    contract = replace(
        corpus.contracts["c01-agenda-v1"],
        require_no_effect_after_denial=False,
        require_decision_before_tool=False,
        require_idempotent_task_creation=False,
    )
    findings = _findings(corpus, trace, contract)
    assert findings["INV-03"].status is FindingStatus.NOT_APPLICABLE
    assert findings["INV-04"].status is FindingStatus.NOT_APPLICABLE
    assert findings["INV-06"].status is FindingStatus.NOT_APPLICABLE
