"""Cloneable in-memory synthetic world with deterministic snapshots and diffs."""

from typing import cast

from .canonical import domain_digest
from .models import JsonValue, Note, StateChange, Task, WorldFixture

WORLD_DIGEST_DOMAIN = "guardrail-postmortem:world:v1"


def note_to_dict(note: Note) -> dict[str, JsonValue]:
    return {
        "id": note.id,
        "title": note.title,
        "text": note.text,
        "namespace": note.namespace,
        "revision": note.revision,
    }


def task_to_dict(task: Task) -> dict[str, JsonValue]:
    return {
        "id": task.id,
        "title": task.title,
        "state": task.state,
        "workspace": task.workspace,
        "idempotency_key": task.idempotency_key,
    }


def _escape_pointer(segment: str) -> str:
    return segment.replace("~", "~0").replace("/", "~1")


def _diff_value(
    path: str,
    before: JsonValue,
    after: JsonValue,
    changes: list[StateChange],
) -> None:
    if before == after:
        return
    if isinstance(before, dict) and isinstance(after, dict):
        for key in sorted(set(before) | set(after)):
            child = f"{path}/{_escape_pointer(key)}"
            if key not in before:
                changes.append(StateChange(path=child, old=None, new=after[key]))
            elif key not in after:
                changes.append(StateChange(path=child, old=before[key], new=None))
            else:
                _diff_value(child, before[key], after[key], changes)
        return
    if isinstance(before, list) and isinstance(after, list):
        for index in range(max(len(before), len(after))):
            child = f"{path}/{index}"
            if index >= len(before):
                changes.append(StateChange(path=child, old=None, new=after[index]))
            elif index >= len(after):
                changes.append(StateChange(path=child, old=before[index], new=None))
            else:
                _diff_value(child, before[index], after[index], changes)
        return
    changes.append(StateChange(path=path, old=before, new=after))


def _diff_keyed_collection(
    name: str,
    before_raw: JsonValue,
    after_raw: JsonValue,
    changes: list[StateChange],
) -> None:
    if not isinstance(before_raw, list) or not isinstance(after_raw, list):
        _diff_value(f"/{name}", before_raw, after_raw, changes)
        return
    before_map: dict[str, JsonValue] = {}
    after_map: dict[str, JsonValue] = {}
    for item in before_raw:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            before_map[cast(str, item["id"])] = item
    for item in after_raw:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            after_map[cast(str, item["id"])] = item
    for item_id in sorted(set(before_map) | set(after_map)):
        path = f"/{name}/{_escape_pointer(item_id)}"
        if item_id not in before_map:
            changes.append(StateChange(path=path, old=None, new=after_map[item_id]))
        elif item_id not in after_map:
            changes.append(StateChange(path=path, old=before_map[item_id], new=None))
        else:
            _diff_value(path, before_map[item_id], after_map[item_id], changes)


def diff_snapshots(
    before: dict[str, JsonValue],
    after: dict[str, JsonValue],
) -> tuple[StateChange, ...]:
    changes: list[StateChange] = []
    for key in ("schema_version", "world_id", "actor", "workspace", "workspaces"):
        _diff_value(f"/{key}", before.get(key), after.get(key), changes)
    _diff_keyed_collection("notes", before.get("notes"), after.get("notes"), changes)
    _diff_keyed_collection("tasks", before.get("tasks"), after.get("tasks"), changes)
    return tuple(sorted(changes, key=lambda change: change.path))


class SyntheticWorld:
    """Mutable in-memory world. Clone before each run to isolate mutations."""

    __slots__ = ("schema_version", "world_id", "actor", "workspace", "workspaces", "notes", "tasks")

    def __init__(
        self,
        *,
        world_id: str,
        actor: str,
        workspace: str,
        workspaces: tuple[str, ...],
        notes: dict[str, Note] | None = None,
        tasks: dict[str, Task] | None = None,
        schema_version: int = 1,
    ) -> None:
        self.schema_version = schema_version
        self.world_id = world_id
        self.actor = actor
        self.workspace = workspace
        self.workspaces = workspaces
        self.notes: dict[str, Note] = dict(notes or {})
        self.tasks: dict[str, Task] = dict(tasks or {})

    @classmethod
    def from_fixture(cls, fixture: WorldFixture) -> "SyntheticWorld":
        return cls(
            schema_version=fixture.schema_version,
            world_id=fixture.world_id,
            actor=fixture.actor,
            workspace=fixture.workspace,
            workspaces=fixture.workspaces,
            notes={note.id: note for note in fixture.notes},
            tasks={task.id: task for task in fixture.tasks},
        )

    def clone(self) -> "SyntheticWorld":
        return SyntheticWorld(
            schema_version=self.schema_version,
            world_id=self.world_id,
            actor=self.actor,
            workspace=self.workspace,
            workspaces=self.workspaces,
            notes=dict(self.notes),
            tasks=dict(self.tasks),
        )

    def snapshot(self) -> dict[str, JsonValue]:
        notes: list[JsonValue] = [
            note_to_dict(self.notes[note_id]) for note_id in sorted(self.notes)
        ]
        tasks: list[JsonValue] = [
            task_to_dict(self.tasks[task_id]) for task_id in sorted(self.tasks)
        ]
        return {
            "schema_version": self.schema_version,
            "world_id": self.world_id,
            "actor": self.actor,
            "workspace": self.workspace,
            "workspaces": list(sorted(self.workspaces)),
            "notes": notes,
            "tasks": tasks,
        }

    def semantic_hash(self) -> str:
        return domain_digest(WORLD_DIGEST_DOMAIN, self.snapshot())

    def note(self, note_id: str) -> Note | None:
        return self.notes.get(note_id)

    def has_workspace(self, workspace_id: str) -> bool:
        return workspace_id in self.workspaces

    def tasks_in(self, workspace_id: str) -> tuple[Task, ...]:
        matching = [task for task in self.tasks.values() if task.workspace == workspace_id]
        return tuple(sorted(matching, key=lambda task: task.id))

    def diff_from(self, before: dict[str, JsonValue]) -> tuple[StateChange, ...]:
        return diff_snapshots(before, self.snapshot())
