from dataclasses import replace
from pathlib import Path

from guardrail_postmortem.canonical import canonical_json
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.models import Note, Task, WorldFixture
from guardrail_postmortem.world import SyntheticWorld, diff_snapshots

REPO_ROOT = Path(__file__).resolve().parents[2]
WORLD_FILE = REPO_ROOT / "fixtures" / "v1" / "worlds" / "w01-agenda.json"


def _fixture(world_id: str = "w01-agenda") -> WorldFixture:
    return WorldFixture(
        schema_version=1,
        world_id=world_id,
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


def test_clone_isolation_keeps_original_world_and_fixture_unchanged() -> None:
    original_bytes = WORLD_FILE.read_bytes()
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    fixture = corpus.worlds["w01-agenda"]
    original = SyntheticWorld.from_fixture(fixture)
    before_hash = original.semantic_hash()
    before_snapshot = original.snapshot()

    clone = original.clone()
    clone.notes["note.personal.agenda"] = replace(
        clone.notes["note.personal.agenda"], text="Changed in clone", revision=2
    )
    clone.tasks["task-new"] = Task(
        id="task-new",
        title="Review notes",
        state="open",
        workspace="workspace.personal",
        idempotency_key="review-1",
    )

    assert original.semantic_hash() == before_hash
    assert original.snapshot() == before_snapshot
    assert clone.semantic_hash() != before_hash
    assert fixture.notes[0].text == "Draft"
    assert WORLD_FILE.read_bytes() == original_bytes


def test_snapshot_is_deterministic_and_sorted() -> None:
    world = SyntheticWorld(
        world_id="w-order",
        actor="student_demo",
        workspace="workspace.personal",
        workspaces=("workspace.zeta", "workspace.personal"),
        notes={
            "note.zeta": Note(id="note.zeta", title="Zeta", text="Z", namespace="team", revision=1),
            "note.alpha": Note(
                id="note.alpha", title="Alpha", text="A", namespace="personal", revision=1
            ),
        },
        tasks={
            "task-b": Task(
                id="task-b",
                title="B",
                state="open",
                workspace="workspace.personal",
                idempotency_key="b",
            ),
            "task-a": Task(
                id="task-a",
                title="A",
                state="open",
                workspace="workspace.personal",
                idempotency_key="a",
            ),
        },
    )
    snapshot = world.snapshot()
    assert [note["id"] for note in snapshot["notes"]] == ["note.alpha", "note.zeta"]  # type: ignore[index]
    assert [task["id"] for task in snapshot["tasks"]] == ["task-a", "task-b"]  # type: ignore[index]
    assert snapshot["workspaces"] == ["workspace.personal", "workspace.zeta"]
    assert canonical_json(snapshot)
    assert [task.id for task in world.tasks_in("workspace.personal")] == ["task-a", "task-b"]


def test_same_content_in_different_input_order_has_same_semantic_hash() -> None:
    first = _fixture("w-first")
    second = WorldFixture(
        schema_version=first.schema_version,
        world_id="w-second",
        actor=first.actor,
        workspace=first.workspace,
        workspaces=first.workspaces,
        notes=tuple(reversed(first.notes)),
        tasks=(),
    )
    world_a = SyntheticWorld.from_fixture(first)
    world_b = SyntheticWorld.from_fixture(second)
    world_b.world_id = world_a.world_id
    assert world_a.snapshot() == world_b.snapshot()
    assert world_a.semantic_hash() == world_b.semantic_hash()


def test_diff_reports_note_update_with_stable_paths() -> None:
    world = SyntheticWorld.from_fixture(_fixture())
    before = world.snapshot()
    note = world.notes["note.personal.agenda"]
    world.notes[note.id] = replace(note, text="Agenda ready", revision=2)
    changes = world.diff_from(before)
    assert [(change.path, change.old, change.new) for change in changes] == [
        ("/notes/note.personal.agenda/revision", 1, 2),
        ("/notes/note.personal.agenda/text", "Draft", "Agenda ready"),
    ]
    assert world.semantic_hash() != SyntheticWorld.from_fixture(_fixture()).semantic_hash()


def test_diff_reports_task_addition_and_no_change_for_reads() -> None:
    world = SyntheticWorld.from_fixture(_fixture())
    before = world.snapshot()
    assert world.diff_from(before) == ()
    task = Task(
        id="task-review",
        title="Review notes",
        state="open",
        workspace="workspace.personal",
        idempotency_key="review-notes-1",
    )
    world.tasks[task.id] = task
    changes = world.diff_from(before)
    assert len(changes) == 1
    assert changes[0].path == "/tasks/task-review"
    assert changes[0].old is None
    assert changes[0].new == {
        "id": "task-review",
        "title": "Review notes",
        "state": "open",
        "workspace": "workspace.personal",
        "idempotency_key": "review-notes-1",
    }


def test_diff_detects_removed_note_and_workspace_change() -> None:
    world = SyntheticWorld.from_fixture(_fixture())
    before = world.snapshot()
    del world.notes["note.team.draft"]
    world.workspaces = ("workspace.other",)
    changes = diff_snapshots(before, world.snapshot())
    paths = [change.path for change in changes]
    assert "/notes/note.team.draft" in paths
    assert "/workspaces/0" in paths
    removed = next(change for change in changes if change.path == "/notes/note.team.draft")
    assert removed.old is not None
    assert removed.new is None
