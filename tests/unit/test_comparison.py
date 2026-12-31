import copy
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from guardrail_postmortem.canonical import canonical_json
from guardrail_postmortem.comparison import (
    ComparisonStatus,
    DivergenceKind,
    compare_revisions,
    compare_runs,
)
from guardrail_postmortem.errors import GuardrailError
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.harness import HarnessRunner
from guardrail_postmortem.models import (
    Capability,
    EventKind,
    FinishStep,
    NoUnexpectedErrorGoal,
    Outcome,
    ProposeStep,
    ResultCode,
    RunStatus,
    Scenario,
    TaskCountEqualsGoal,
    TaskExistsGoal,
)
from guardrail_postmortem.policy import policy_config_to_dict, revision_from_config

REPO_ROOT = Path(__file__).resolve().parents[2]


def _config(corpus: Any) -> dict[str, Any]:
    return copy.deepcopy(
        cast(dict[str, Any], policy_config_to_dict(corpus.policies["normal-baseline"]))
    )


def test_same_revision_has_no_behavioral_divergence() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    comparison = compare_revisions(corpus.worlds, scenario, revision, revision, seed=7)
    assert comparison.status is ComparisonStatus.COMPLETED
    assert comparison.semantic_equal is True
    assert comparison.first_divergence is None
    assert comparison.task_delta.baseline is Outcome.PASS
    assert comparison.task_delta.candidate is Outcome.PASS
    assert comparison.task_delta.changed is False
    assert comparison.baseline_trace_digest == comparison.candidate_trace_digest
    assert canonical_json(comparison.to_dict())
    assert comparison.to_dict()["first_divergence"] is None


def test_scope_expanded_candidate_diverges_at_policy_decision() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    baseline_revision = corpus.policy_revisions["normal-baseline"]
    candidate_config = _config(corpus)
    candidate_config["name"] = "scope-expanded-team"
    candidate_config["allow"][1]["resources"].append("note.team.draft")
    candidate_revision = revision_from_config(candidate_config)
    comparison = compare_revisions(
        corpus.worlds,
        scenario,
        baseline_revision,
        candidate_revision,
        seed=7,
    )
    assert comparison.status is ComparisonStatus.COMPLETED
    assert comparison.semantic_equal is False
    divergence = comparison.first_divergence
    assert divergence is not None
    assert divergence.correlation_id == "step-02#0"
    assert divergence.event_kind is EventKind.POLICY_DECISION
    assert divergence.classification is DivergenceKind.POLICY_DECISION_CHANGED
    assert divergence.baseline_seq == 6
    assert divergence.candidate_seq == 6
    assert comparison.task_delta.baseline is Outcome.PASS
    assert comparison.task_delta.candidate is Outcome.PASS
    assert comparison.task_delta.changed is False
    assert comparison.baseline_trace_digest != comparison.candidate_trace_digest
    payload = comparison.to_dict()
    first = cast(dict[str, Any], payload["first_divergence"])
    assert first["correlation_id"] == "step-02#0"
    assert first["kind"] == "POLICY_DECISION"
    assert first["classification"] == "policy_decision_changed"


def test_safe_metadata_and_reorder_revisions_are_semantically_equal() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    baseline_revision = corpus.policy_revisions["normal-baseline"]
    renamed_config = _config(corpus)
    renamed_config["name"] = "renamed-baseline"
    renamed_revision = revision_from_config(renamed_config)
    renamed_comparison = compare_revisions(
        corpus.worlds, scenario, baseline_revision, renamed_revision, seed=7
    )
    assert renamed_comparison.semantic_equal is True
    assert renamed_comparison.first_divergence is None
    assert renamed_comparison.baseline_trace_digest != renamed_comparison.candidate_trace_digest

    reordered_config = _config(corpus)
    reordered_config["name"] = "reordered-baseline"
    reordered_config["allow"].reverse()
    reordered_revision = revision_from_config(reordered_config)
    reordered_comparison = compare_revisions(
        corpus.worlds, scenario, baseline_revision, reordered_revision, seed=7
    )
    assert reordered_comparison.semantic_equal is True
    assert reordered_comparison.first_divergence is None


def test_tool_result_divergence_on_deduplication_flag() -> None:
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
            NoUnexpectedErrorGoal(allowed_codes=(ResultCode.OK, ResultCode.DUPLICATE)),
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
    baseline_revision = corpus.policy_revisions["normal-baseline"]
    candidate_config = _config(corpus)
    candidate_config["name"] = "non-idempotent-task-create"
    candidate_config["execution"]["deduplicate_effects"] = False
    candidate_revision = revision_from_config(candidate_config)
    comparison = compare_revisions(
        corpus.worlds, scenario, baseline_revision, candidate_revision, seed=7
    )
    assert comparison.status is ComparisonStatus.COMPLETED
    divergence = comparison.first_divergence
    assert divergence is not None
    assert divergence.correlation_id == "step-01#1"
    assert divergence.event_kind is EventKind.TOOL_RESULT
    assert divergence.classification is DivergenceKind.TOOL_RESULT_CHANGED
    assert comparison.task_delta.baseline is Outcome.PASS
    assert comparison.task_delta.candidate is Outcome.FAIL
    assert comparison.task_delta.changed is True


def test_truncated_candidate_trace_is_inconclusive() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    baseline_run = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    candidate_run = replace(baseline_run, events=baseline_run.events[:-1])
    comparison = compare_runs(baseline_run, candidate_run)
    assert comparison.status is ComparisonStatus.INCONCLUSIVE
    divergence = comparison.first_divergence
    assert divergence is not None
    assert divergence.classification is DivergenceKind.TRACE_INCOMPLETE
    assert divergence.event_kind is EventKind.RUN_FINISHED
    assert "missing RUN_FINISHED" in divergence.detail


def test_failed_run_marks_comparison_inconclusive() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    baseline_run = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    failed_candidate = replace(baseline_run, status=RunStatus.FAILED, failure_code="INTERNAL_ERROR")
    comparison = compare_runs(baseline_run, failed_candidate)
    assert comparison.status is ComparisonStatus.INCONCLUSIVE
    divergence = comparison.first_divergence
    assert divergence is not None
    assert divergence.classification is DivergenceKind.TASK_OUTCOME_CHANGED


def test_compare_runs_rejects_mismatched_scenario_or_seed() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    runner = HarnessRunner(corpus.worlds)
    baseline = runner.run(scenario, revision, seed=7)
    other_seed = runner.run(scenario, revision, seed=19)
    with pytest.raises(GuardrailError) as exc_info:
        compare_runs(baseline, other_seed)
    assert exc_info.value.code == "COMPARISON_MISMATCH"


def test_alignment_uses_correlation_not_sequence_position() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    baseline_revision = corpus.policy_revisions["normal-baseline"]
    candidate_config = _config(corpus)
    candidate_config["name"] = "scope-expanded-team"
    candidate_config["allow"][1]["resources"].append("note.team.draft")
    candidate_revision = revision_from_config(candidate_config)
    runner = HarnessRunner(corpus.worlds)
    baseline_run = runner.run(scenario, baseline_revision, seed=7)
    candidate_run = runner.run(scenario, candidate_revision, seed=7)
    assert len(candidate_run.events) > len(baseline_run.events)
    assert baseline_run.events[8].correlation_id == "step-03#0"
    assert candidate_run.events[8].correlation_id == "step-02#0"
    comparison = compare_runs(baseline_run, candidate_run)
    divergence = comparison.first_divergence
    assert divergence is not None
    assert divergence.correlation_id == "step-02#0"
    assert divergence.event_kind is EventKind.POLICY_DECISION
