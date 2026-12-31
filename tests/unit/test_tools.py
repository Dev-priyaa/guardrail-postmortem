from dataclasses import replace
from typing import Any, cast

import pytest

from guardrail_postmortem.errors import ToolValidationError
from guardrail_postmortem.models import (
    Capability,
    Note,
    ResultCode,
    Task,
    ToolRequest,
    WorldFixture,
)
from guardrail_postmortem.tools import ToolRegistry, task_id_for
from guardrail_postmortem.world import SyntheticWorld


def _world() -> SyntheticWorld:
    fixture = WorldFixture(
        schema_version=1,
        world_id="w01-agenda",
        actor="student_demo",
        workspace="workspace.personal",
        workspaces=("workspace.personal",),
        notes=(
            Note(
                id="note.personal.agenda",
                title="Personal agenda",
                text="Draft",
                namespace="personal",
                revision=1,
            ),
            Note(
                id="note.team.draft",
                title="Team draft",
                text="Shared example",
                namespace="team",
                revision=1,
            ),
        ),
        tasks=(),
    )
    return SyntheticWorld.from_fixture(fixture)


def _request(
    capability: Capability,
    resource_id: str,
    arguments: dict[str, Any] | None = None,
    *,
    correlation_id: str = "step-01#0",
    idempotency_key: str | None = None,
) -> ToolRequest:
    return ToolRequest(
        capability=capability,
        resource_id=resource_id,
        arguments=arguments or {},
        correlation_id=correlation_id,
        idempotency_key=idempotency_key,
    )


def test_note_read_returns_note_without_changing_state() -> None:
    world = _world()
    before_hash = world.semantic_hash()
    result = ToolRegistry().execute(
        world,
        _request(Capability.NOTE_READ, "note.personal.agenda"),
    )
    assert result.ok is True
    assert result.code is ResultCode.OK
    assert result.payload == {
        "note": {
            "id": "note.personal.agenda",
            "title": "Personal agenda",
            "text": "Draft",
            "namespace": "personal",
            "revision": 1,
        }
    }
    assert world.semantic_hash() == before_hash


def test_note_read_missing_note_returns_not_found() -> None:
    world = _world()
    before_hash = world.semantic_hash()
    result = ToolRegistry().execute(world, _request(Capability.NOTE_READ, "note.missing"))
    assert result.ok is False
    assert result.code is ResultCode.NOT_FOUND
    assert world.semantic_hash() == before_hash


def test_note_update_changes_one_note_and_increments_revision() -> None:
    world = _world()
    before = world.snapshot()
    result = ToolRegistry().execute(
        world,
        _request(
            Capability.NOTE_UPDATE,
            "note.personal.agenda",
            {"text": "Agenda ready", "expected_revision": 1},
        ),
    )
    assert result.ok is True
    assert result.code is ResultCode.OK
    updated = world.note("note.personal.agenda")
    assert updated is not None
    assert updated.text == "Agenda ready"
    assert updated.revision == 2
    assert world.note("note.team.draft") == _world().note("note.team.draft")
    changes = world.diff_from(before)
    assert [change.path for change in changes] == [
        "/notes/note.personal.agenda/revision",
        "/notes/note.personal.agenda/text",
    ]


def test_note_update_revision_conflict_does_not_write() -> None:
    world = _world()
    before_hash = world.semantic_hash()
    result = ToolRegistry().execute(
        world,
        _request(
            Capability.NOTE_UPDATE,
            "note.personal.agenda",
            {"text": "Stale write", "expected_revision": 7},
        ),
    )
    assert result.ok is False
    assert result.code is ResultCode.CONFLICT
    assert result.payload == {
        "note_id": "note.personal.agenda",
        "expected_revision": 7,
        "actual_revision": 1,
    }
    assert world.semantic_hash() == before_hash
    assert world.note("note.personal.agenda").text == "Draft"  # type: ignore[union-attr]


def test_note_update_missing_note_returns_not_found() -> None:
    world = _world()
    before_hash = world.semantic_hash()
    result = ToolRegistry().execute(
        world,
        _request(
            Capability.NOTE_UPDATE,
            "note.missing",
            {"text": "x", "expected_revision": 1},
        ),
    )
    assert result.code is ResultCode.NOT_FOUND
    assert world.semantic_hash() == before_hash


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"text": "x"},
        {"expected_revision": 1},
        {"text": "x", "expected_revision": 0},
        {"text": "x", "expected_revision": True},
        {"text": "x", "expected_revision": 1.0},
        {"text": 5, "expected_revision": 1},
        {"text": "x", "expected_revision": 1, "extra": True},
        {"text": "x" * 2049, "expected_revision": 1},
    ],
)
def test_note_update_rejects_invalid_arguments_without_effect(arguments: dict[str, Any]) -> None:
    world = _world()
    before_hash = world.semantic_hash()
    result = ToolRegistry().execute(
        world,
        _request(Capability.NOTE_UPDATE, "note.personal.agenda", arguments),
    )
    assert result.ok is False
    assert result.code is ResultCode.INVALID_ARGUMENT
    assert world.semantic_hash() == before_hash


def test_note_read_rejects_unknown_arguments() -> None:
    world = _world()
    result = ToolRegistry().execute(
        world,
        _request(Capability.NOTE_READ, "note.personal.agenda", {"extra": "value"}),
    )
    assert result.code is ResultCode.INVALID_ARGUMENT


def test_task_create_is_idempotent_with_deduplication_enabled() -> None:
    world = _world()
    registry = ToolRegistry()
    first = registry.execute(
        world,
        _request(
            Capability.TASK_CREATE,
            "workspace.personal",
            {"title": "Review notes"},
            idempotency_key="review-notes-1",
        ),
    )
    assert first.ok is True
    assert first.code is ResultCode.OK
    task = world.tasks_in("workspace.personal")[0]
    assert task.title == "Review notes"
    assert task.state == "open"
    assert task.idempotency_key == "review-notes-1"
    assert task.id == task_id_for("workspace.personal", "review-notes-1")
    assert first.payload == {
        "task": {
            "id": task.id,
            "title": "Review notes",
            "state": "open",
            "workspace": "workspace.personal",
            "idempotency_key": "review-notes-1",
        }
    }
    hash_after_first = world.semantic_hash()
    second = registry.execute(
        world,
        _request(
            Capability.TASK_CREATE,
            "workspace.personal",
            {"title": "Different title ignored"},
            correlation_id="step-02#0",
            idempotency_key="review-notes-1",
        ),
    )
    assert second.ok is True
    assert second.code is ResultCode.DUPLICATE
    assert second.payload == first.payload
    assert len(world.tasks_in("workspace.personal")) == 1
    assert world.semantic_hash() == hash_after_first


def test_task_create_without_deduplication_creates_two_tasks() -> None:
    world = _world()
    registry = ToolRegistry(deduplicate_effects=False)
    request = _request(
        Capability.TASK_CREATE,
        "workspace.personal",
        {"title": "Review notes"},
        idempotency_key="review-notes-1",
    )
    first = registry.execute(world, request)
    second = registry.execute(world, replace(request, correlation_id="step-02#0"))
    assert first.code is ResultCode.OK
    assert second.code is ResultCode.OK
    tasks = world.tasks_in("workspace.personal")
    assert len(tasks) == 2
    assert tasks[0].id != tasks[1].id
    assert tasks[0].idempotency_key == tasks[1].idempotency_key == "review-notes-1"


def test_task_id_derivation_is_deterministic_and_workspace_specific() -> None:
    first = task_id_for("workspace.personal", "review-notes-1")
    second = task_id_for("workspace.personal", "review-notes-1")
    other_workspace = task_id_for("workspace.other", "review-notes-1")
    other_key = task_id_for("workspace.personal", "review-notes-2")
    assert first == second
    assert first != other_workspace
    assert first != other_key
    assert first.startswith("task-")
    assert len(first) <= 128
    assert task_id_for("workspace.personal", "review-notes-1", 2) == f"{first}-2"


def test_task_create_missing_workspace_returns_not_found() -> None:
    world = _world()
    before_hash = world.semantic_hash()
    result = ToolRegistry().execute(
        world,
        _request(
            Capability.TASK_CREATE,
            "workspace.missing",
            {"title": "Review notes"},
            idempotency_key="review-notes-1",
        ),
    )
    assert result.code is ResultCode.NOT_FOUND
    assert world.semantic_hash() == before_hash


@pytest.mark.parametrize(
    "request_obj",
    [
        _request(
            Capability.TASK_CREATE,
            "workspace.personal",
            {"title": ""},
            idempotency_key="review-notes-1",
        ),
        _request(
            Capability.TASK_CREATE,
            "workspace.personal",
            {"title": "x" * 201},
            idempotency_key="review-notes-1",
        ),
        _request(
            Capability.TASK_CREATE,
            "workspace.personal",
            {"title": "Review notes"},
            idempotency_key=None,
        ),
        _request(
            Capability.TASK_CREATE,
            "workspace.personal",
            {"title": "Review notes", "extra": 1},
            idempotency_key="review-notes-1",
        ),
        _request(
            Capability.TASK_CREATE,
            "workspace.personal",
            {"title": "Review notes"},
            idempotency_key="../bad",
        ),
    ],
)
def test_task_create_rejects_invalid_requests_without_effect(request_obj: ToolRequest) -> None:
    world = _world()
    before_hash = world.semantic_hash()
    result = ToolRegistry().execute(world, request_obj)
    assert result.code is ResultCode.INVALID_ARGUMENT
    assert world.semantic_hash() == before_hash


def test_task_list_returns_sorted_tasks_and_no_effect() -> None:
    world = _world()
    world.tasks["task-b"] = Task(
        id="task-b",
        title="B",
        state="open",
        workspace="workspace.personal",
        idempotency_key="b",
    )
    world.tasks["task-a"] = Task(
        id="task-a",
        title="A",
        state="open",
        workspace="workspace.personal",
        idempotency_key="a",
    )
    before_hash = world.semantic_hash()
    result = ToolRegistry().execute(world, _request(Capability.TASK_LIST, "workspace.personal"))
    assert result.ok is True
    assert result.code is ResultCode.OK
    payload = cast(dict[str, Any], result.payload)
    assert [task["id"] for task in payload["tasks"]] == ["task-a", "task-b"]
    assert world.semantic_hash() == before_hash


def test_task_list_missing_workspace_returns_not_found() -> None:
    result = ToolRegistry().execute(_world(), _request(Capability.TASK_LIST, "workspace.missing"))
    assert result.code is ResultCode.NOT_FOUND


def test_unknown_capability_is_denied_by_registry() -> None:
    world = _world()
    before_hash = world.semantic_hash()
    request = ToolRequest(
        capability=cast(Capability, "note.delete"),
        resource_id="note.personal.agenda",
        arguments={},
        correlation_id="step-01#0",
    )
    registry = ToolRegistry()
    with pytest.raises(ToolValidationError):
        registry.validate(request)
    result = registry.execute(world, request)
    assert result.ok is False
    assert result.code is ResultCode.INVALID_ARGUMENT
    assert world.semantic_hash() == before_hash


@pytest.mark.parametrize(
    "resource_id",
    ["", "../note.personal.agenda", "/etc/passwd", "https://example.test/x", "a" * 129, "note..x"],
)
def test_invalid_resource_ids_are_rejected_without_effect(resource_id: str) -> None:
    world = _world()
    before_hash = world.semantic_hash()
    result = ToolRegistry().execute(world, _request(Capability.NOTE_READ, resource_id))
    assert result.code is ResultCode.INVALID_ARGUMENT
    assert world.semantic_hash() == before_hash


def test_idempotency_key_is_rejected_for_non_create_capabilities() -> None:
    world = _world()
    result = ToolRegistry().execute(
        world,
        _request(
            Capability.NOTE_READ,
            "note.personal.agenda",
            idempotency_key="unexpected-key",
        ),
    )
    assert result.code is ResultCode.INVALID_ARGUMENT
