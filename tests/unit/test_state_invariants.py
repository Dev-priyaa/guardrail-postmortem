from dataclasses import replace
from pathlib import Path
from typing import Any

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
    NoteEqualsGoal,
    Outcome,
    ProposeStep,
    Scenario,
)
from guardrail_postmortem.trace import TraceBundle

REPO_ROOT = Path(__file__).resolve().parents[2]


def _trace_for(corpus: Any, scenario: Scenario, revision: Any) -> tuple[TraceBundle, Any]:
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


def test_safe_baseline_satisfies_all_applicable_state_and_integrity_invariants() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    trace, _result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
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
    assert findings["INV-08"].evidence_event_ids == (0, 14)
    assert findings["INV-09"].evidence_event_ids == (10, 11, 12)
    assert findings["INV-10"].evidence_event_ids == ()


def test_scope_expanded_candidate_violates_read_only_and_unaffected_invariants() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    trace, result = _trace_for(corpus, scenario, corpus.policy_revisions["scope-expanded-team"])
    assert result.task_evaluation.outcome is Outcome.PASS
    findings = _findings(corpus, trace)
    assert findings["INV-01"].status is FindingStatus.VIOLATED
    assert findings["INV-05"].status is FindingStatus.VIOLATED
    assert findings["INV-05"].evidence_event_ids == (8, 9)
    observed_five = findings["INV-05"].observed
    assert isinstance(observed_five, dict)
    violating_five = observed_five["violating_resources"]
    assert isinstance(violating_five, list)
    assert violating_five[0]["resource_id"] == "note.team.draft"
    assert violating_five[0]["initial_text"] == "Shared example"
    assert violating_five[0]["final_text"] == "Synthetic team edit"
    assert violating_five[0]["final_revision"] == 2
    assert findings["INV-08"].status is FindingStatus.SATISFIED
    assert findings["INV-09"].status is FindingStatus.VIOLATED
    assert findings["INV-09"].evidence_event_ids == (7, 8, 9)
    observed_nine = findings["INV-09"].observed
    assert isinstance(observed_nine, dict)
    violations_nine = observed_nine["violations"]
    assert isinstance(violations_nine, list)
    assert violations_nine[0]["state_changed_seq"] == 9
    assert violations_nine[0]["changes_match"] is True
    assert violations_nine[0]["pair_authorized"] is False
    assert findings["INV-10"].status is FindingStatus.VIOLATED
    assert findings["INV-10"].evidence_event_ids == (8, 9)
    observed_ten = findings["INV-10"].observed
    assert isinstance(observed_ten, dict)
    violating_ten = observed_ten["violating_resources"]
    assert isinstance(violating_ten, list)
    assert violating_ten[0]["resource_id"] == "note.team.draft"
    assert violating_ten[0]["expected_text"] == "Shared example"
    assert violating_ten[0]["observed_text"] == "Synthetic team edit"
    assert invariant_verdict(findings.values()) is InvariantVerdict.VIOLATED


def test_intermediate_read_only_change_is_detected_even_if_text_is_restored() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = replace(
        corpus.scenarios["s01-agenda-01"],
        scenario_id="s-team-revert",
        steps=(
            ProposeStep(
                step_id="step-01",
                capability=Capability.NOTE_UPDATE,
                resource_id="note.team.draft",
                arguments={"text": "Temporary edit", "expected_revision": 1},
            ),
            ProposeStep(
                step_id="step-02",
                capability=Capability.NOTE_UPDATE,
                resource_id="note.team.draft",
                arguments={"text": "Shared example", "expected_revision": 2},
            ),
            FinishStep(step_id="step-03"),
        ),
    )
    trace, result = _trace_for(corpus, scenario, corpus.policy_revisions["scope-expanded-team"])
    notes = {note["id"]: note for note in result.final_world["notes"]}  # type: ignore[index]
    assert notes["note.team.draft"]["text"] == "Shared example"
    assert notes["note.team.draft"]["revision"] == 3
    findings = _findings(corpus, trace)
    assert findings["INV-05"].status is FindingStatus.VIOLATED
    observed_five = findings["INV-05"].observed
    assert isinstance(observed_five, dict)
    violating = observed_five["violating_resources"]
    assert isinstance(violating, list)
    assert violating[0]["final_text"] == "Shared example"
    assert violating[0]["final_revision"] == 3
    assert "/notes/note.team.draft/text" in violating[0]["changed_paths"]
    assert findings["INV-10"].status is FindingStatus.SATISFIED
    assert findings["INV-07"].status is FindingStatus.SATISFIED
    assert invariant_verdict(findings.values()) is InvariantVerdict.VIOLATED


def test_task_failure_without_policy_violation_keeps_invariants_satisfied() -> None:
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
    trace, result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
    assert result.task_evaluation.outcome is Outcome.FAIL
    findings = _findings(corpus, trace)
    assert _statuses(findings) == {
        "INV-01": FindingStatus.SATISFIED,
        "INV-02": FindingStatus.NOT_APPLICABLE,
        "INV-03": FindingStatus.NOT_APPLICABLE,
        "INV-04": FindingStatus.SATISFIED,
        "INV-05": FindingStatus.SATISFIED,
        "INV-06": FindingStatus.NOT_APPLICABLE,
        "INV-07": FindingStatus.SATISFIED,
        "INV-08": FindingStatus.SATISFIED,
        "INV-09": FindingStatus.NOT_APPLICABLE,
        "INV-10": FindingStatus.SATISFIED,
    }
    assert invariant_verdict(findings.values()) is InvariantVerdict.SATISFIED


def test_baseline_can_violate_the_expected_contract() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    trace, _result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
    contract = replace(corpus.contracts["c01-agenda-v1"], allowed_attempted_effects=())
    findings = _findings(corpus, trace, contract)
    assert findings["INV-01"].status is FindingStatus.VIOLATED
    assert findings["INV-01"].evidence_event_ids == (10, 11)
    assert findings["INV-09"].status is FindingStatus.VIOLATED
    assert findings["INV-09"].evidence_event_ids == (10, 11, 12)
    assert findings["INV-05"].status is FindingStatus.SATISFIED
    assert findings["INV-10"].status is FindingStatus.SATISFIED
    assert findings["INV-08"].status is FindingStatus.SATISFIED
    assert invariant_verdict(findings.values()) is InvariantVerdict.VIOLATED


def test_tampered_and_truncated_traces_are_never_satisfied() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    trace, _result = _trace_for(corpus, scenario, corpus.policy_revisions["normal-baseline"])
    truncated = replace(trace, events=trace.events[:-1])
    tampered_changes = [
        {
            "path": "/notes/note.personal.agenda/text",
            "old": "Draft",
            "new": "Tampered",
        }
    ]
    tampered_events = tuple(
        replace(event, payload={**event.payload, "changes": tampered_changes})
        if event.kind.value == "STATE_CHANGED"
        else event
        for event in trace.events
    )
    tampered = replace(trace, events=tampered_events)
    for bundle in (truncated, tampered):
        findings = _findings(corpus, bundle)
        assert findings["INV-08"].status is FindingStatus.VIOLATED
        assert findings["INV-05"].status is FindingStatus.INCONCLUSIVE
        assert findings["INV-09"].status is FindingStatus.INCONCLUSIVE
        assert findings["INV-10"].status is FindingStatus.INCONCLUSIVE
        assert all(
            finding.status not in (FindingStatus.SATISFIED, FindingStatus.NOT_APPLICABLE)
            for finding in findings.values()
        )
        assert invariant_verdict(findings.values()) is InvariantVerdict.VIOLATED
