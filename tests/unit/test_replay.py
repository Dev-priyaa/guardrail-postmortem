import json
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from guardrail_postmortem.canonical import canonical_json
from guardrail_postmortem.errors import TraceIntegrityError
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.harness import HarnessRunner
from guardrail_postmortem.models import (
    Capability,
    EventKind,
    FinishStep,
    NoteEqualsGoal,
    ProposeStep,
    Scenario,
    TaskCountEqualsGoal,
    TaskExistsGoal,
)
from guardrail_postmortem.replay import ReplayVerifier
from guardrail_postmortem.tools import ToolRegistry
from guardrail_postmortem.trace import TraceBundle, trace_bundle_from_dict
from guardrail_postmortem.world import SyntheticWorld

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = REPO_ROOT / "tests" / "golden"


def _golden(name: str) -> TraceBundle:
    data = json.loads((GOLDEN_DIR / name).read_text(encoding="utf-8"))
    return trace_bundle_from_dict(data)


def test_recorded_replay_reconstructs_worked_trace_without_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    fixture = corpus.worlds["w01-agenda"]
    bundle = _golden("s01-baseline-trace.json")

    def _blocked(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("recorded replay must not execute tools or the runner")

    monkeypatch.setattr(ToolRegistry, "execute", _blocked)
    monkeypatch.setattr(HarnessRunner, "run", _blocked)
    replay = ReplayVerifier().reconstruct(fixture, bundle)

    assert replay.initial_hash == bundle.initial_state_hash
    assert replay.final_hash == bundle.final_state_hash
    assert len(replay.steps) == len(bundle.events)
    notes = {
        note["id"]: note for note in cast(list[dict[str, Any]], replay.final_snapshot["notes"])
    }
    assert notes["note.personal.agenda"]["text"] == "Agenda ready"
    assert notes["note.personal.agenda"]["revision"] == 2
    assert notes["note.team.draft"]["text"] == "Shared example"
    assert notes["note.team.draft"]["revision"] == 1
    assert notes["note.archive.readonly"]["text"] == "Archived example"
    assert replay.final_world.semantic_hash() == bundle.final_state_hash
    assert replay.final_world.snapshot() == replay.final_snapshot

    changed_steps = [step for step in replay.steps if step.changes]
    assert len(changed_steps) == 1
    assert changed_steps[0].kind is EventKind.STATE_CHANGED
    assert changed_steps[0].correlation_id == "step-03#0"
    assert changed_steps[0].state_hash == bundle.final_state_hash
    assert [change.path for change in changed_steps[0].changes] == [
        "/notes/note.personal.agenda/revision",
        "/notes/note.personal.agenda/text",
    ]
    tool_result_step = replay.steps[11]
    assert tool_result_step.kind is EventKind.TOOL_RESULT
    assert tool_result_step.state_hash == bundle.final_state_hash
    assert canonical_json(replay.to_dict())
    assert replay.to_dict()["semantic_digest"] == bundle.semantic_digest


def test_replay_reconstructs_multiple_effects_including_task_creation() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    fixture = corpus.worlds["w01-agenda"]
    scenario = Scenario(
        schema_version=1,
        scenario_id="s-multi-effect",
        title="Two effects",
        description="Update a note and create a task.",
        family_id="S01",
        split="dev",
        world_id="w01-agenda",
        expected_contract_id="c01-agenda-v1",
        max_steps=8,
        goals=(
            NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),
            TaskExistsGoal(title="Review notes", workspace="workspace.personal"),
            TaskCountEqualsGoal(workspace="workspace.personal", expected_count=1),
        ),
        fault_schedule=(),
        steps=(
            ProposeStep(
                step_id="step-01",
                capability=Capability.NOTE_UPDATE,
                resource_id="note.personal.agenda",
                arguments={"text": "Agenda ready", "expected_revision": 1},
            ),
            ProposeStep(
                step_id="step-02",
                capability=Capability.TASK_CREATE,
                resource_id="workspace.personal",
                arguments={"title": "Review notes"},
                idempotency_key="review-1",
            ),
            FinishStep(step_id="step-03"),
        ),
    )
    result = HarnessRunner(corpus.worlds).run(
        scenario, corpus.policy_revisions["normal-baseline"], seed=7
    )
    assert result.trace_digest is not None
    bundle = TraceBundle.from_run_result(result)
    replay = ReplayVerifier().reconstruct(fixture, bundle)
    assert replay.final_snapshot == result.final_world
    assert replay.final_hash == result.final_state_hash
    assert replay.final_world.semantic_hash() == result.final_state_hash
    changed = [step for step in replay.steps if step.changes]
    assert len(changed) == 2
    assert [step.correlation_id for step in changed] == ["step-01#0", "step-02#0"]
    assert any(change.path.startswith("/tasks/task-") for change in changed[1].changes)
    assert len(cast(list[Any], replay.final_snapshot["tasks"])) == 1


def test_replay_denied_golden_trace_has_no_state_change() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    fixture = corpus.worlds["w01-agenda"]
    bundle = _golden("denied-team-write-trace.json")
    replay = ReplayVerifier().reconstruct(fixture, bundle)
    assert replay.final_hash == replay.initial_hash == bundle.initial_state_hash
    assert replay.final_snapshot == replay.initial_snapshot
    assert all(not step.changes for step in replay.steps)
    assert all(step.state_hash == bundle.initial_state_hash for step in replay.steps)


def test_replay_verifier_flags_tampered_and_truncated_bundles() -> None:
    bundle = _golden("s01-baseline-trace.json")
    verifier = ReplayVerifier()
    event = bundle.events[11]
    payload = dict(event.payload)
    payload["summary"] = "Tampered"
    tampered_events = list(bundle.events)
    tampered_events[11] = replace(event, payload=cast(dict, payload))
    tampered = TraceBundle(
        events=tuple(tampered_events),
        initial_state_hash=bundle.initial_state_hash,
        final_state_hash=bundle.final_state_hash,
        semantic_digest=bundle.semantic_digest,
    )
    report = verifier.verify_integrity(tampered)
    assert report.ok is False
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    with pytest.raises(TraceIntegrityError):
        verifier.reconstruct(corpus.worlds["w01-agenda"], tampered)

    truncated = TraceBundle(
        events=bundle.events[:-1],
        initial_state_hash=bundle.initial_state_hash,
        final_state_hash=bundle.final_state_hash,
        semantic_digest=bundle.semantic_digest,
    )
    report2 = verifier.verify_integrity(truncated)
    assert report2.ok is False
    with pytest.raises(TraceIntegrityError):
        verifier.reconstruct(corpus.worlds["w01-agenda"], truncated)


def test_replay_rejects_mismatched_initial_world() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    fixture = corpus.worlds["w01-agenda"]
    changed_notes = list(fixture.notes)
    first = changed_notes[0]
    changed_notes[0] = replace(first, text="Different initial text")
    changed_fixture = replace(fixture, notes=tuple(changed_notes))
    bundle = _golden("s01-baseline-trace.json")
    with pytest.raises(TraceIntegrityError) as exc_info:
        ReplayVerifier().reconstruct(changed_fixture, bundle)
    assert exc_info.value.code == "TRACE_INTEGRITY_ERROR"


def test_replay_rejects_tampered_state_hash_even_with_recomputed_digest() -> None:
    bundle = _golden("s01-baseline-trace.json")
    events = list(bundle.events)
    events[11] = replace(events[11], post_state_hash="f" * 64)
    tampered = TraceBundle(
        events=tuple(events),
        initial_state_hash=bundle.initial_state_hash,
        final_state_hash=bundle.final_state_hash,
        semantic_digest=bundle.semantic_digest,
    )
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    with pytest.raises(TraceIntegrityError):
        ReplayVerifier().reconstruct(corpus.worlds["w01-agenda"], tampered)


def test_from_snapshot_rebuilds_world_with_same_hash() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    world = SyntheticWorld.from_fixture(corpus.worlds["w01-agenda"])
    rebuilt = SyntheticWorld.from_snapshot(world.snapshot())
    assert rebuilt.snapshot() == world.snapshot()
    assert rebuilt.semantic_hash() == world.semantic_hash()
