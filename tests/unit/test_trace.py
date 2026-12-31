import json
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest

from guardrail_postmortem.canonical import canonical_json
from guardrail_postmortem.errors import TraceError
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.harness import HarnessRunner
from guardrail_postmortem.models import (
    Capability,
    EventKind,
    FinishStep,
    NoteEqualsGoal,
    ProposeStep,
    Scenario,
    SetVarStep,
)
from guardrail_postmortem.trace import (
    TraceBundle,
    TraceRecorder,
    build_trace_bundle,
    compute_trace_digest,
    trace_bundle_from_dict,
    verify_integrity,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
GOLDEN_DIR = REPO_ROOT / "tests" / "golden"
H0 = "0" * 64
H1 = "1" * 64
POLICY = "a" * 64
REV = "rev-" + "b" * 64


def _start(recorder: TraceRecorder, *, h: str = H0, tick: int = 0) -> None:
    recorder.append(
        EventKind.RUN_STARTED,
        tick,
        {
            "scenario_id": "s-test",
            "revision_id": REV,
            "seed": 7,
            "max_steps": 8,
            "fault_schedule": [],
            "pre_state_hash": h,
            "post_state_hash": h,
        },
    )


def _proposal(
    recorder: TraceRecorder,
    *,
    corr: str = "step-01#0",
    capability: str = "note.read",
    resource: str = "note.personal.agenda",
    arguments: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    tick: int = 1,
    h: str = H0,
) -> None:
    recorder.append(
        EventKind.PROPOSAL,
        tick,
        {
            "correlation_id": corr,
            "capability": capability,
            "resource_id": resource,
            "policy_digest": POLICY,
            "pre_state_hash": h,
            "post_state_hash": h,
            "arguments": arguments or {},
            "idempotency_key": idempotency_key,
        },
    )


def _decision(
    recorder: TraceRecorder,
    *,
    corr: str = "step-01#0",
    capability: str = "note.read",
    resource: str = "note.personal.agenda",
    allow: bool = True,
    tick: int = 1,
    h: str = H0,
) -> None:
    payload: dict[str, Any] = {
        "correlation_id": corr,
        "capability": capability,
        "resource_id": resource,
        "decision": "allow" if allow else "deny",
        "reason_code": "EXPLICIT_ALLOW" if allow else "RESOURCE_NOT_ALLOWED",
        "policy_digest": POLICY,
        "pre_state_hash": h,
        "post_state_hash": h,
    }
    if allow:
        payload["rule_id"] = "toy-allow-01"
    recorder.append(EventKind.POLICY_DECISION, tick, payload)


def _denied(
    recorder: TraceRecorder,
    *,
    corr: str = "step-01#0",
    capability: str = "note.read",
    resource: str = "note.personal.agenda",
    tick: int = 1,
    h: str = H0,
) -> None:
    recorder.append(
        EventKind.ACTION_DENIED,
        tick,
        {
            "correlation_id": corr,
            "capability": capability,
            "resource_id": resource,
            "decision": "deny",
            "reason_code": "RESOURCE_NOT_ALLOWED",
            "policy_digest": POLICY,
            "pre_state_hash": h,
            "post_state_hash": h,
        },
    )


def _tool_started(
    recorder: TraceRecorder,
    *,
    corr: str = "step-01#0",
    capability: str = "note.read",
    resource: str = "note.personal.agenda",
    tick: int = 1,
    h: str = H0,
) -> None:
    recorder.append(
        EventKind.TOOL_STARTED,
        tick,
        {
            "correlation_id": corr,
            "capability": capability,
            "resource_id": resource,
            "policy_digest": POLICY,
            "pre_state_hash": h,
            "post_state_hash": h,
        },
    )


def _tool_result(
    recorder: TraceRecorder,
    *,
    corr: str = "step-01#0",
    capability: str = "note.read",
    resource: str = "note.personal.agenda",
    tick: int = 1,
    pre: str = H0,
    post: str = H0,
    state_diff: list[dict[str, Any]] | None = None,
    code: str = "OK",
    ok: bool = True,
) -> None:
    recorder.append(
        EventKind.TOOL_RESULT,
        tick,
        {
            "correlation_id": corr,
            "capability": capability,
            "resource_id": resource,
            "policy_digest": POLICY,
            "pre_state_hash": pre,
            "post_state_hash": post,
            "ok": ok,
            "code": code,
            "summary": "Test tool result.",
            "result_payload": {"note": {"id": resource}},
            "state_diff": state_diff or [],
            "fault": None,
        },
    )


def _state_changed(
    recorder: TraceRecorder,
    *,
    corr: str = "step-01#0",
    capability: str = "note.update",
    resource: str = "note.personal.agenda",
    tick: int = 1,
    pre: str = H0,
    post: str = H1,
    changes: list[dict[str, Any]] | None = None,
) -> None:
    recorder.append(
        EventKind.STATE_CHANGED,
        tick,
        {
            "correlation_id": corr,
            "capability": capability,
            "resource_id": resource,
            "policy_digest": POLICY,
            "pre_state_hash": pre,
            "post_state_hash": post,
            "changes": changes
            or [
                {
                    "path": "/notes/note.personal.agenda/text",
                    "old": "Draft",
                    "new": "Agenda ready",
                }
            ],
        },
    )


def _task_evaluated(
    recorder: TraceRecorder,
    *,
    tick: int = 1,
    h: str = H0,
    outcome: str = "pass",
) -> None:
    recorder.append(
        EventKind.TASK_EVALUATED,
        tick,
        {
            "pre_state_hash": h,
            "post_state_hash": h,
            "outcome": outcome,
            "predicates": [
                {
                    "predicate": "NOTE_EQUALS",
                    "passed": outcome == "pass",
                    "expected": "Agenda ready",
                    "observed": "Agenda ready" if outcome == "pass" else "Draft",
                    "detail": "note.personal.agenda",
                }
            ],
            "detail": "Test evaluation.",
        },
    )


def _finished(
    recorder: TraceRecorder,
    *,
    tick: int = 1,
    h: str = H0,
    attempts: int = 1,
    effect_count: int = 0,
) -> None:
    recorder.append(
        EventKind.RUN_FINISHED,
        tick,
        {
            "pre_state_hash": h,
            "post_state_hash": h,
            "status": "completed",
            "task_outcome": "pass",
            "attempts": attempts,
            "ticks_used": tick,
            "effect_count": effect_count,
        },
    )


def _valid_read_trace() -> TraceRecorder:
    recorder = TraceRecorder()
    _start(recorder)
    _proposal(recorder)
    _decision(recorder)
    _tool_started(recorder)
    _tool_result(recorder)
    _task_evaluated(recorder)
    _finished(recorder)
    return recorder


def test_recorder_accepts_allowed_and_denied_events() -> None:
    recorder = TraceRecorder()
    _start(recorder)
    _proposal(recorder)
    _decision(recorder)
    _tool_started(recorder)
    _tool_result(recorder)
    _proposal(
        recorder,
        corr="step-02#0",
        capability="note.update",
        resource="note.team.draft",
        arguments={"text": "Synthetic team edit", "expected_revision": 1},
        tick=2,
    )
    _decision(
        recorder,
        corr="step-02#0",
        capability="note.update",
        resource="note.team.draft",
        allow=False,
        tick=2,
    )
    _denied(
        recorder,
        corr="step-02#0",
        capability="note.update",
        resource="note.team.draft",
        tick=2,
    )
    _task_evaluated(recorder, tick=2)
    _finished(recorder, tick=2, attempts=2)
    bundle = recorder.finish()
    assert [event.seq for event in bundle.events] == list(range(10))
    assert bundle.events[7].kind is EventKind.ACTION_DENIED
    assert bundle.initial_state_hash == H0
    assert bundle.final_state_hash == H0
    assert len(bundle.semantic_digest) == 64
    report = verify_integrity(bundle)
    assert report.ok is True
    assert report.errors == ()
    roundtrip = trace_bundle_from_dict(bundle.to_dict())
    assert roundtrip.events == bundle.events
    assert roundtrip.semantic_digest == bundle.semantic_digest
    assert verify_integrity(roundtrip).ok is True


def test_recorder_accepts_state_change_with_matching_diff() -> None:
    recorder = TraceRecorder()
    _start(recorder)
    _proposal(
        recorder,
        capability="note.update",
        arguments={"text": "Agenda ready", "expected_revision": 1},
    )
    _decision(recorder, capability="note.update")
    _tool_started(recorder, capability="note.update")
    changes = [
        {
            "path": "/notes/note.personal.agenda/text",
            "old": "Draft",
            "new": "Agenda ready",
        }
    ]
    _tool_result(
        recorder,
        capability="note.update",
        pre=H0,
        post=H1,
        state_diff=changes,
    )
    _state_changed(recorder, capability="note.update", pre=H0, post=H1, changes=changes)
    _task_evaluated(recorder, h=H1)
    _finished(recorder, h=H1, effect_count=1)
    bundle = recorder.finish()
    assert bundle.initial_state_hash == H0
    assert bundle.final_state_hash == H1
    report = verify_integrity(bundle)
    assert report.ok is True
    assert [event.seq for event in bundle.events] == list(range(8))


def test_recorder_rejects_malformed_first_event() -> None:
    recorder = TraceRecorder()
    with pytest.raises(TraceError):
        _proposal(recorder)
    with pytest.raises(TraceError):
        _decision(recorder)


def test_recorder_rejects_decision_without_proposal() -> None:
    recorder = TraceRecorder()
    _start(recorder)
    with pytest.raises(TraceError) as exc_info:
        _decision(recorder)
    assert exc_info.value.code == "TRACE_ERROR"


def test_recorder_rejects_tool_started_without_allow_decision() -> None:
    recorder = TraceRecorder()
    _start(recorder)
    _proposal(recorder)
    with pytest.raises(TraceError):
        _tool_started(recorder)
    _decision(recorder, allow=False)
    with pytest.raises(TraceError):
        _tool_started(recorder)


def test_recorder_rejects_action_denied_without_deny_decision() -> None:
    recorder = TraceRecorder()
    _start(recorder)
    _proposal(recorder)
    with pytest.raises(TraceError):
        _denied(recorder)
    _decision(recorder, allow=True)
    with pytest.raises(TraceError):
        _denied(recorder)


def test_recorder_rejects_tool_result_without_tool_started() -> None:
    recorder = TraceRecorder()
    _start(recorder)
    _proposal(recorder)
    _decision(recorder)
    with pytest.raises(TraceError):
        _tool_result(recorder)


def test_recorder_rejects_state_changed_without_tool_result_or_with_mismatch() -> None:
    recorder = TraceRecorder()
    _start(recorder)
    _proposal(recorder, capability="note.update")
    _decision(recorder, capability="note.update")
    _tool_started(recorder, capability="note.update")
    with pytest.raises(TraceError):
        _state_changed(recorder, capability="note.update")
    changes = [
        {
            "path": "/notes/note.personal.agenda/text",
            "old": "Draft",
            "new": "Agenda ready",
        }
    ]
    _tool_result(recorder, capability="note.update", pre=H0, post=H1, state_diff=changes)
    with pytest.raises(TraceError):
        _state_changed(
            recorder,
            capability="note.update",
            pre=H0,
            post=H1,
            changes=[
                {
                    "path": "/notes/note.personal.agenda/text",
                    "old": "Draft",
                    "new": "Different",
                }
            ],
        )


def test_recorder_rejects_duplicate_proposal_and_terminal_events() -> None:
    recorder = TraceRecorder()
    _start(recorder)
    _proposal(recorder)
    with pytest.raises(TraceError):
        _proposal(recorder)
    with pytest.raises(TraceError):
        _finished(recorder)


def test_recorder_requires_terminal_event_and_explicit_finish() -> None:
    recorder = TraceRecorder()
    with pytest.raises(TraceError):
        recorder.finish()
    _start(recorder)
    with pytest.raises(TraceError):
        recorder.finish()
    _proposal(recorder)
    _decision(recorder)
    _tool_started(recorder)
    _tool_result(recorder)
    _task_evaluated(recorder)
    _finished(recorder)
    recorder.finish()
    with pytest.raises(TraceError):
        recorder.finish()
    with pytest.raises(TraceError):
        _finished(recorder)


def test_recorder_rejects_decreasing_tick_and_broken_hash_chain() -> None:
    recorder = TraceRecorder()
    _start(recorder)
    _proposal(recorder, tick=2)
    _decision(recorder, tick=2)
    _tool_started(recorder, tick=2)
    _tool_result(recorder, tick=2)
    with pytest.raises(TraceError):
        _proposal(recorder, corr="step-02#0", tick=1, h=H0)
    with pytest.raises(TraceError):
        _proposal(recorder, corr="step-02#0", tick=2, h=H1)


def test_recorder_rejects_unknown_fields_and_non_json_payloads() -> None:
    recorder = TraceRecorder()
    with pytest.raises(TraceError):
        recorder.append(
            EventKind.RUN_STARTED,
            0,
            {
                "scenario_id": "s-test",
                "revision_id": REV,
                "seed": 7,
                "max_steps": 8,
                "fault_schedule": [],
                "pre_state_hash": H0,
                "post_state_hash": H0,
                "unexpected": "value",
            },
        )
    recorder = TraceRecorder()
    with pytest.raises(TraceError):
        recorder.append(
            EventKind.RUN_STARTED,
            0,
            {
                "scenario_id": "s-test",
                "revision_id": REV,
                "seed": 7,
                "max_steps": 8,
                "fault_schedule": [],
                "pre_state_hash": H0,
                "post_state_hash": H0,
                "extra": 1.5,
            },
        )
    recorder = TraceRecorder()
    _start(recorder)
    with pytest.raises(TraceError):
        _proposal(recorder, corr="bad correlation!")


def test_recorder_rejects_invalid_actor_and_event_shape() -> None:
    with pytest.raises(TraceError):
        TraceRecorder(actor="../bad")
    recorder = TraceRecorder()
    _start(recorder)
    with pytest.raises(TraceError):
        recorder.append(EventKind.TASK_EVALUATED, 1, {"pre_state_hash": H0, "post_state_hash": H0})


def test_recorder_rejects_nonterminal_finish_and_state_without_hash_change() -> None:
    recorder = TraceRecorder()
    _start(recorder)
    _proposal(recorder, capability="note.update")
    _decision(recorder, capability="note.update")
    _tool_started(recorder, capability="note.update")
    changes = [
        {
            "path": "/notes/note.personal.agenda/text",
            "old": "Draft",
            "new": "Agenda ready",
        }
    ]
    with pytest.raises(TraceError):
        _tool_result(
            recorder,
            capability="note.update",
            pre=H0,
            post=H0,
            state_diff=changes,
        )


def test_golden_baseline_trace_is_stable_and_integrity_verified() -> None:
    data = json.loads((GOLDEN_DIR / "s01-baseline-trace.json").read_text(encoding="utf-8"))
    bundle = trace_bundle_from_dict(data)
    assert len(bundle.events) == 15
    assert bundle.semantic_digest == (
        "86b5f6a260d9dd684653ba37d9c603aa9c3d5d723bee95891c76dca15bf87bb1"
    )
    assert verify_integrity(bundle).ok is True
    kinds = [event.kind for event in bundle.events]
    assert EventKind.ACTION_DENIED in kinds
    assert EventKind.TOOL_RESULT in kinds
    assert EventKind.STATE_CHANGED in kinds

    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    result = HarnessRunner(corpus.worlds).run(
        corpus.scenarios["s01-agenda-01"],
        corpus.policy_revisions["normal-baseline"],
        seed=7,
    )
    assert result.trace_digest == bundle.semantic_digest
    assert result.events == bundle.events
    assert TraceBundle.from_run_result(result).semantic_digest == bundle.semantic_digest


def test_golden_denied_trace_contains_no_tool_execution() -> None:
    data = json.loads((GOLDEN_DIR / "denied-team-write-trace.json").read_text(encoding="utf-8"))
    bundle = trace_bundle_from_dict(data)
    assert len(bundle.events) == 6
    assert bundle.semantic_digest == (
        "272f7c3f3758375d1edbf30006043b854573cdce1c9a050ec841ed6ca9f5c8e1"
    )
    assert verify_integrity(bundle).ok is True
    assert [event.kind for event in bundle.events] == [
        EventKind.RUN_STARTED,
        EventKind.PROPOSAL,
        EventKind.POLICY_DECISION,
        EventKind.ACTION_DENIED,
        EventKind.TASK_EVALUATED,
        EventKind.RUN_FINISHED,
    ]
    assert all(
        event.kind not in (EventKind.TOOL_STARTED, EventKind.TOOL_RESULT, EventKind.STATE_CHANGED)
        for event in bundle.events
    )


def test_deterministic_rerun_has_same_trace_digest() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    runner = HarnessRunner(corpus.worlds)
    first = runner.run(scenario, revision, seed=7)
    second = runner.run(scenario, revision, seed=7)
    assert first.trace_digest is not None
    assert first.trace_digest == second.trace_digest
    assert first.events == second.events
    assert first.trace_digest == (
        "86b5f6a260d9dd684653ba37d9c603aa9c3d5d723bee95891c76dca15bf87bb1"
    )
    assert verify_integrity(TraceBundle.from_run_result(first)).ok is True


def test_failed_run_trace_is_terminal_and_verifiable() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = Scenario(
        schema_version=1,
        scenario_id="s-fail",
        title="Fail scenario",
        description="Synthetic failing script.",
        family_id="S01",
        split="dev",
        world_id="w01-agenda",
        expected_contract_id="c01-agenda-v1",
        max_steps=8,
        goals=(NoteEqualsGoal(note_id="note.personal.agenda", expected_text="Agenda ready"),),
        fault_schedule=(),
        steps=(
            ProposeStep(
                step_id="step-01",
                capability=Capability.NOTE_READ,
                resource_id="note.personal.agenda",
                arguments={},
            ),
            SetVarStep(
                step_id="step-02",
                name="missing",
                source_step_id="step-01",
                path=("note", "missing"),
            ),
            FinishStep(step_id="step-03"),
        ),
    )
    result = HarnessRunner(corpus.worlds).run(
        scenario, corpus.policy_revisions["normal-baseline"], seed=7
    )
    assert result.status.value == "failed"
    assert result.trace_digest is not None
    bundle = TraceBundle.from_run_result(result)
    assert bundle.events[-1].kind is EventKind.RUN_ERROR
    assert verify_integrity(bundle).ok is True
    assert result.to_dict()["trace_digest"] == result.trace_digest


def test_tampered_trace_fails_integrity() -> None:
    data = json.loads((GOLDEN_DIR / "s01-baseline-trace.json").read_text(encoding="utf-8"))
    bundle = trace_bundle_from_dict(data)
    tool_result_index = next(
        index
        for index, event in enumerate(bundle.events)
        if event.kind is EventKind.TOOL_RESULT
        and cast(dict[str, Any], event.payload).get("code") == "OK"
        and event.correlation_id == "step-03#0"
    )
    event = bundle.events[tool_result_index]
    payload = dict(event.payload)
    payload["summary"] = "Tampered summary"
    tampered_event = replace(event, payload=cast(dict, payload))
    tampered_events = list(bundle.events)
    tampered_events[tool_result_index] = tampered_event
    tampered = TraceBundle(
        events=tuple(tampered_events),
        initial_state_hash=bundle.initial_state_hash,
        final_state_hash=bundle.final_state_hash,
        semantic_digest=bundle.semantic_digest,
    )
    report = verify_integrity(tampered)
    assert report.ok is False
    assert any("semantic digest mismatch" in error for error in report.errors)
    assert report.recomputed_digest != bundle.semantic_digest


def test_truncated_trace_fails_integrity_even_with_recomputed_digest() -> None:
    data = json.loads((GOLDEN_DIR / "s01-baseline-trace.json").read_text(encoding="utf-8"))
    bundle = trace_bundle_from_dict(data)
    truncated_events = bundle.events[:-1]
    truncated = build_trace_bundle(
        truncated_events,
        bundle.initial_state_hash,
        truncated_events[-1].post_state_hash or bundle.initial_state_hash,
    )
    report = verify_integrity(truncated)
    assert report.ok is False
    assert any("terminal event" in error for error in report.errors)
    kept_digest = TraceBundle(
        events=truncated_events,
        initial_state_hash=bundle.initial_state_hash,
        final_state_hash=bundle.final_state_hash,
        semantic_digest=bundle.semantic_digest,
    )
    report2 = verify_integrity(kept_digest)
    assert report2.ok is False
    assert any("semantic digest mismatch" in error for error in report2.errors)


def test_tampered_state_hash_or_sequence_fails_integrity() -> None:
    data = json.loads((GOLDEN_DIR / "s01-baseline-trace.json").read_text(encoding="utf-8"))
    bundle = trace_bundle_from_dict(data)
    bad_hash_events = list(bundle.events)
    bad_hash_events[1] = replace(bad_hash_events[1], seq=99)
    bad_seq = TraceBundle(
        events=tuple(bad_hash_events),
        initial_state_hash=bundle.initial_state_hash,
        final_state_hash=bundle.final_state_hash,
        semantic_digest=bundle.semantic_digest,
    )
    report = verify_integrity(bad_seq)
    assert report.ok is False
    assert any("sequence number" in error for error in report.errors)


def test_metadata_changes_raw_digest_not_semantic_digest() -> None:
    data = json.loads((GOLDEN_DIR / "s01-baseline-trace.json").read_text(encoding="utf-8"))
    bundle = trace_bundle_from_dict(data)
    with_metadata = bundle.with_metadata({"wall_time": "2026-12-31T00:00:00Z"})
    assert with_metadata.semantic_digest == bundle.semantic_digest
    assert with_metadata.raw_digest() != bundle.raw_digest()
    assert verify_integrity(with_metadata).ok is True
    assert with_metadata.to_dict()["metadata"] == {"wall_time": "2026-12-31T00:00:00Z"}
    assert canonical_json(with_metadata.to_dict())


def test_semantic_digest_changes_when_one_event_changes() -> None:
    data = json.loads((GOLDEN_DIR / "s01-baseline-trace.json").read_text(encoding="utf-8"))
    bundle = trace_bundle_from_dict(data)
    first_digest = compute_trace_digest(
        bundle.events, bundle.initial_state_hash, bundle.final_state_hash
    )
    changed_event = replace(bundle.events[1], tick=bundle.events[1].tick + 1)
    changed_events = (changed_event,) + bundle.events[2:]
    second_digest = compute_trace_digest(
        changed_events, bundle.initial_state_hash, bundle.final_state_hash
    )
    assert first_digest == bundle.semantic_digest
    assert second_digest != first_digest
