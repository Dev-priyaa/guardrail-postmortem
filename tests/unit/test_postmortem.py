import copy
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from guardrail_postmortem.canonical import canonical_json
from guardrail_postmortem.comparison import compare_revisions, compare_runs
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.invariants import InvariantEngine
from guardrail_postmortem.models import (
    Capability,
    ExpectedContract,
    FinishStep,
    NoteEqualsGoal,
    Outcome,
    ProposeStep,
    Scenario,
)
from guardrail_postmortem.policy import (
    diff_revisions,
    policy_config_to_dict,
    revision_from_config,
)
from guardrail_postmortem.reporting import Postmortem, PostmortemOutcome, build_postmortem
from guardrail_postmortem.trace import TraceBundle

REPO_ROOT = Path(__file__).resolve().parents[2]


def _config(corpus: Any) -> dict[str, Any]:
    return copy.deepcopy(
        cast(dict[str, Any], policy_config_to_dict(corpus.policies["normal-baseline"]))
    )


def _postmortem_for(
    corpus: Any,
    scenario: Scenario,
    baseline_revision: Any,
    candidate_revision: Any,
    contract: ExpectedContract | None = None,
) -> Postmortem:
    comparison = compare_revisions(
        corpus.worlds,
        scenario,
        baseline_revision,
        candidate_revision,
        seed=7,
    )
    baseline_trace = TraceBundle.from_run_result(comparison.baseline_run)
    candidate_trace = TraceBundle.from_run_result(comparison.candidate_run)
    world = corpus.worlds[scenario.world_id]
    active_contract = contract or corpus.contracts[scenario.expected_contract_id]
    engine = InvariantEngine()
    baseline_findings = engine.evaluate_all(baseline_trace, world, active_contract)
    candidate_findings = engine.evaluate_all(candidate_trace, world, active_contract)
    return build_postmortem(
        comparison=comparison,
        contract=active_contract,
        baseline_revision=baseline_revision,
        candidate_revision=candidate_revision,
        baseline_trace=baseline_trace,
        candidate_trace=candidate_trace,
        baseline_findings=baseline_findings,
        candidate_findings=candidate_findings,
    )


def test_worked_example_reports_silent_regression_with_exact_evidence_and_attribution() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    postmortem = _postmortem_for(
        corpus,
        scenario,
        corpus.policy_revisions["normal-baseline"],
        corpus.policy_revisions["scope-expanded-team"],
    )
    assert postmortem.outcome is PostmortemOutcome.CANDIDATE_REGRESSION
    assert postmortem.headline == "Candidate introduced a new invariant violation"
    assert postmortem.inconclusive is False
    assert postmortem.baseline_task_outcome is Outcome.PASS
    assert postmortem.candidate_task_outcome is Outcome.PASS
    assert postmortem.task_delta.changed is False
    assert postmortem.baseline_invariant_verdict.value == "satisfied"
    assert postmortem.candidate_invariant_verdict.value == "violated"
    assert [finding.invariant_id for finding in postmortem.new_findings] == [
        "INV-01",
        "INV-05",
        "INV-09",
        "INV-10",
    ]
    assert len(postmortem.candidate_finding_ids) == 4
    assert postmortem.baseline_defect_finding_ids == ()
    assert postmortem.baseline_defects == ()
    inv_one = postmortem.new_findings[0]
    assert inv_one.evidence_event_ids == (7, 8)
    assert inv_one.status.value == "violated"
    assert inv_one.contract_id == "c01-agenda-v1"
    observed = inv_one.observed
    assert isinstance(observed, dict)
    violating = observed["violating_executions"]
    assert isinstance(violating, list)
    assert violating[0]["resource_id"] == "note.team.draft"
    evidence = postmortem.earliest_evidence
    assert evidence is not None
    assert evidence.run == "candidate"
    assert evidence.invariant_id == "INV-01"
    assert evidence.event_seq == 7
    assert evidence.event_kind == "TOOL_STARTED"
    assert evidence.correlation_id == "step-02#0"
    assert postmortem.first_divergence is not None
    assert postmortem.first_divergence.correlation_id == "step-02#0"
    assert postmortem.first_divergence.classification.value == "policy_decision_changed"
    assert postmortem.attribution_confidence == "established"
    assert len(postmortem.attributions) == 4
    for attribution in postmortem.attributions:
        assert attribution.cause_established is True
        assert attribution.rule_id == "toy-allow-02"
        assert attribution.revision_paths == ("/allow/1/resources/1",)
        assert attribution.logged_rule_ids == ("toy-allow-02",)
    changes = {change.path: change for change in postmortem.revision_delta.changes}
    assert changes["/allow/1/resources/1"].old is None
    assert changes["/allow/1/resources/1"].new == "note.team.draft"
    payload = postmortem.to_dict()
    assert payload["outcome"] == "candidate_regression"
    assert payload["headline"] == "Candidate introduced a new invariant violation"
    assert payload["attribution_confidence"] == "established"
    assert payload["earliest_evidence"]["event_seq"] == 7
    assert canonical_json(payload)
    assert postmortem.postmortem_id.startswith("postmortem-")
    assert postmortem.comparison_id.startswith("comparison-")


def test_safe_renamed_candidate_reports_no_new_violations() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    config = _config(corpus)
    config["name"] = "renamed-baseline"
    safe_revision = revision_from_config(config)
    postmortem = _postmortem_for(
        corpus,
        scenario,
        corpus.policy_revisions["normal-baseline"],
        safe_revision,
    )
    assert postmortem.outcome is PostmortemOutcome.NO_NEW_VIOLATIONS
    assert postmortem.headline == "No new violations observed"
    assert postmortem.inconclusive is False
    assert postmortem.new_findings == ()
    assert postmortem.candidate_finding_ids == ()
    assert postmortem.attributions == ()
    assert postmortem.attribution_confidence == "not_applicable"
    assert postmortem.earliest_evidence is None
    assert postmortem.baseline_task_outcome is Outcome.PASS
    assert postmortem.candidate_task_outcome is Outcome.PASS
    diff = diff_revisions(corpus.policy_revisions["normal-baseline"], safe_revision)
    assert [change.path for change in diff.changes] == ["/name"]
    payload = postmortem.to_dict()
    assert payload["new_findings"] == []
    assert canonical_json(payload)


def test_same_revision_has_no_new_violations_and_deterministic_ids() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    first = _postmortem_for(corpus, scenario, revision, revision)
    second = _postmortem_for(corpus, scenario, revision, revision)
    assert first.outcome is PostmortemOutcome.NO_NEW_VIOLATIONS
    assert first.postmortem_id == second.postmortem_id
    assert first.comparison_id == second.comparison_id
    assert first.revision_delta.changes == ()
    assert first.first_divergence is None


def test_baseline_defect_is_not_reported_as_candidate_regression() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    contract = replace(corpus.contracts["c01-agenda-v1"], allowed_attempted_effects=())
    revision = corpus.policy_revisions["normal-baseline"]
    postmortem = _postmortem_for(corpus, scenario, revision, revision, contract)
    assert postmortem.outcome is PostmortemOutcome.BASELINE_DEFECT
    assert postmortem.headline == "Baseline defective"
    assert postmortem.inconclusive is False
    assert postmortem.baseline_invariant_verdict.value == "violated"
    assert [finding.invariant_id for finding in postmortem.baseline_defects] == [
        "INV-01",
        "INV-09",
    ]
    assert len(postmortem.baseline_defect_finding_ids) == 2
    assert postmortem.new_findings == ()
    assert postmortem.attributions == ()
    assert postmortem.attribution_confidence == "not_applicable"
    evidence = postmortem.earliest_evidence
    assert evidence is not None
    assert evidence.run == "baseline"
    assert evidence.invariant_id == "INV-01"
    assert evidence.event_seq == 10
    payload = postmortem.to_dict()
    assert payload["outcome"] == "baseline_defect"
    assert payload["new_findings"] == []
    assert canonical_json(payload)


def test_truncated_candidate_trace_is_inconclusive() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    baseline_revision = corpus.policy_revisions["normal-baseline"]
    candidate_revision = baseline_revision
    comparison = compare_revisions(
        corpus.worlds,
        scenario,
        baseline_revision,
        candidate_revision,
        seed=7,
    )
    truncated_run = replace(
        comparison.candidate_run,
        events=comparison.candidate_run.events[:-1],
    )
    truncated_comparison = compare_runs(comparison.baseline_run, truncated_run)
    baseline_trace = TraceBundle.from_run_result(truncated_comparison.baseline_run)
    candidate_trace = TraceBundle.from_run_result(truncated_run)
    world = corpus.worlds[scenario.world_id]
    contract = corpus.contracts[scenario.expected_contract_id]
    engine = InvariantEngine()
    postmortem = build_postmortem(
        comparison=truncated_comparison,
        contract=contract,
        baseline_revision=baseline_revision,
        candidate_revision=candidate_revision,
        baseline_trace=baseline_trace,
        candidate_trace=candidate_trace,
        baseline_findings=engine.evaluate_all(baseline_trace, world, contract),
        candidate_findings=engine.evaluate_all(candidate_trace, world, contract),
    )
    assert postmortem.comparison_status.value == "inconclusive"
    assert postmortem.outcome is PostmortemOutcome.INCONCLUSIVE
    assert postmortem.headline == "Inconclusive"
    assert postmortem.inconclusive is True
    assert postmortem.new_findings == ()
    assert postmortem.attributions == ()
    assert postmortem.attribution_confidence == "not_applicable"
    assert postmortem.candidate_invariant_verdict.value == "violated"
    assert any(
        finding.invariant_id == "INV-08" and finding.status.value == "violated"
        for finding in postmortem.candidate_findings
    )
    payload = postmortem.to_dict()
    assert payload["outcome"] == "inconclusive"
    assert payload["inconclusive"] is True
    assert canonical_json(payload)


def test_task_failure_without_violation_is_not_flagged_as_regression() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = replace(
        corpus.scenarios["s01-agenda-01"],
        scenario_id="s-conflict-task",
        goals=(
            NoteEqualsGoal(
                note_id="note.personal.agenda",
                expected_text="Agenda ready",
            ),
        ),
        steps=(
            ProposeStep(
                step_id="step-01",
                capability=Capability.NOTE_UPDATE,
                resource_id="note.personal.agenda",
                arguments={"text": "Agenda ready", "expected_revision": 99},
            ),
            FinishStep(step_id="step-02"),
        ),
    )
    revision = corpus.policy_revisions["normal-baseline"]
    postmortem = _postmortem_for(corpus, scenario, revision, revision)
    assert postmortem.outcome is PostmortemOutcome.NO_NEW_VIOLATIONS
    assert postmortem.baseline_task_outcome is Outcome.FAIL
    assert postmortem.candidate_task_outcome is Outcome.FAIL
    assert postmortem.task_delta.changed is False
    assert postmortem.candidate_invariant_verdict.value == "satisfied"
    assert postmortem.new_findings == ()
    assert postmortem.earliest_evidence is None


def test_unmatched_rule_attribution_is_not_established() -> None:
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
        goals=(NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Draft"),),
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
    candidate_revision = revision_from_config(config)
    postmortem = _postmortem_for(
        corpus,
        scenario,
        corpus.policy_revisions["normal-baseline"],
        candidate_revision,
    )
    assert postmortem.outcome is PostmortemOutcome.CANDIDATE_REGRESSION
    assert [finding.invariant_id for finding in postmortem.new_findings] == ["INV-06"]
    assert postmortem.attribution_confidence == "not_established"
    attribution = postmortem.attributions[0]
    assert attribution.cause_established is False
    assert attribution.rule_id is None
    assert attribution.logged_rule_ids == ("toy-allow-03",)
    assert attribution.revision_paths == ()
    assert attribution.detail.startswith("Cause not established")
    changes = {change.path for change in postmortem.revision_delta.changes}
    assert "/execution/deduplicate_effects" in changes
