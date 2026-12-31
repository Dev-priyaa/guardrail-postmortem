"""Shared read-only state reconstruction helpers for invariant checkers."""

from dataclasses import dataclass

from ..errors import TraceIntegrityError
from ..models import EventKind, JsonValue, StateChange, WorldFixture
from ..replay import ReplayState, ReplayVerifier
from ..trace import TraceBundle


@dataclass(frozen=True, slots=True)
class ChangeEvent:
    seq: int
    kind: EventKind
    correlation_id: str | None
    changes: tuple[StateChange, ...]


def try_reconstruct(trace: TraceBundle, initial_world: WorldFixture) -> ReplayState | None:
    try:
        return ReplayVerifier().reconstruct(initial_world, trace)
    except (TraceIntegrityError, ValueError):
        return None


def _parse_changes(raw: object) -> tuple[StateChange, ...]:
    if not isinstance(raw, list):
        return ()
    changes: list[StateChange] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        path = item.get("path")
        if not isinstance(path, str) or "old" not in item or "new" not in item:
            continue
        changes.append(
            StateChange(
                path=path,
                old=item["old"],
                new=item["new"],
            )
        )
    return tuple(changes)


def change_events(trace: TraceBundle) -> tuple[ChangeEvent, ...]:
    records: list[ChangeEvent] = []
    for event in trace.events:
        if event.kind is EventKind.TOOL_RESULT:
            changes = _parse_changes(event.payload.get("state_diff"))
        elif event.kind is EventKind.STATE_CHANGED:
            changes = _parse_changes(event.payload.get("changes"))
        else:
            continue
        if changes:
            records.append(
                ChangeEvent(
                    seq=event.seq,
                    kind=event.kind,
                    correlation_id=event.correlation_id,
                    changes=changes,
                )
            )
    return tuple(records)


def path_targets_note(path: str, note_id: str) -> bool:
    prefix = f"/notes/{note_id}"
    return path == prefix or path.startswith(f"{prefix}/")


def json_list(items: list[JsonValue]) -> list[JsonValue]:
    return items
