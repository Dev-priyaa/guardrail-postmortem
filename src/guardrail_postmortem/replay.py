"""Recorded trace replay without invoking tools or the harness runner."""

from copy import deepcopy
from dataclasses import dataclass
from typing import cast

from .canonical import domain_digest
from .errors import ErrorDetail, TraceIntegrityError
from .models import EventKind, JsonValue, StateChange, WorldFixture
from .trace import IntegrityReport, TraceBundle, verify_integrity
from .world import WORLD_DIGEST_DOMAIN, SyntheticWorld


@dataclass(frozen=True, slots=True)
class ReplayStep:
    seq: int
    tick: int
    kind: EventKind
    correlation_id: str | None
    state_hash: str
    changes: tuple[StateChange, ...] = ()

    def to_dict(self) -> dict[str, JsonValue]:
        changes: list[JsonValue] = [
            {"path": change.path, "old": change.old, "new": change.new} for change in self.changes
        ]
        return {
            "seq": self.seq,
            "tick": self.tick,
            "kind": self.kind.value,
            "correlation_id": self.correlation_id,
            "state_hash": self.state_hash,
            "changes": changes,
        }


@dataclass(frozen=True, slots=True)
class ReplayState:
    initial_hash: str
    final_hash: str
    initial_snapshot: dict[str, JsonValue]
    final_snapshot: dict[str, JsonValue]
    final_world: SyntheticWorld
    steps: tuple[ReplayStep, ...]
    semantic_digest: str

    def to_dict(self) -> dict[str, JsonValue]:
        steps: list[JsonValue] = [step.to_dict() for step in self.steps]
        return {
            "initial_hash": self.initial_hash,
            "final_hash": self.final_hash,
            "initial_snapshot": self.initial_snapshot,
            "final_snapshot": self.final_snapshot,
            "steps": steps,
            "semantic_digest": self.semantic_digest,
        }


def _unescape_pointer(segment: str) -> str:
    return segment.replace("~1", "/").replace("~0", "~")


def _split_pointer(path: str) -> list[str]:
    if not path.startswith("/") or path == "/":
        raise TraceIntegrityError("Invalid state change pointer.")
    return [_unescape_pointer(part) for part in path[1:].split("/")]


def _snapshot_hash(snapshot: dict[str, JsonValue]) -> str:
    return domain_digest(WORLD_DIGEST_DOMAIN, snapshot)


def _normalize_snapshot(snapshot: dict[str, JsonValue]) -> None:
    for collection_name in ("notes", "tasks"):
        raw_collection = snapshot.get(collection_name)
        if isinstance(raw_collection, list):
            raw_collection.sort(
                key=lambda item: (
                    cast(str, item.get("id"))
                    if isinstance(item, dict) and isinstance(item.get("id"), str)
                    else ""
                )
            )
    raw_workspaces = snapshot.get("workspaces")
    if isinstance(raw_workspaces, list):
        raw_workspaces.sort(key=lambda item: item if isinstance(item, str) else "")


def _find_keyed(
    collection: list[JsonValue],
    item_id: str,
) -> dict[str, JsonValue] | None:
    for item in collection:
        if isinstance(item, dict) and item.get("id") == item_id:
            return item
    return None


def _apply_change(snapshot: dict[str, JsonValue], change: StateChange) -> None:
    parts = _split_pointer(change.path)
    if parts[0] in ("notes", "tasks"):
        raw_collection = snapshot.get(parts[0])
        if not isinstance(raw_collection, list):
            raise TraceIntegrityError("World snapshot collection is missing.")
        collection = raw_collection
        if len(parts) == 2:
            item_id = parts[1]
            existing = _find_keyed(collection, item_id)
            if change.old is None and isinstance(change.new, dict):
                if existing is not None:
                    raise TraceIntegrityError("Replay target object already exists.")
                collection.append(change.new)
            elif change.new is None and isinstance(change.old, dict):
                if existing is None or cast(JsonValue, existing) != change.old:
                    raise TraceIntegrityError("Replay removal target does not match old value.")
                collection[:] = [
                    item
                    for item in collection
                    if not (isinstance(item, dict) and item.get("id") == item_id)
                ]
            else:
                raise TraceIntegrityError("Unsupported keyed collection change.")
        elif len(parts) == 3:
            item_id, field_name = parts[1], parts[2]
            existing = _find_keyed(collection, item_id)
            if existing is None:
                raise TraceIntegrityError("Replay target object is missing.")
            if existing.get(field_name) != change.old:
                raise TraceIntegrityError("Replay old value does not match state.")
            if change.new is None:
                existing.pop(field_name, None)
            else:
                existing[field_name] = change.new
        else:
            raise TraceIntegrityError("Unsupported keyed collection pointer.")
        return

    current: JsonValue = snapshot
    for segment in parts[:-1]:
        if isinstance(current, dict):
            if segment not in current:
                raise TraceIntegrityError("Replay path does not exist.")
            current = current[segment]
        elif isinstance(current, list):
            try:
                index = int(segment)
            except ValueError as exc:
                raise TraceIntegrityError("Replay array index is invalid.") from exc
            if not 0 <= index < len(current):
                raise TraceIntegrityError("Replay array index is out of range.")
            current = current[index]
        else:
            raise TraceIntegrityError("Replay path traverses a scalar value.")
    last = parts[-1]
    if isinstance(current, dict):
        if current.get(last) != change.old:
            raise TraceIntegrityError("Replay old value does not match state.")
        if change.new is None:
            current.pop(last, None)
        else:
            current[last] = change.new
        return
    if isinstance(current, list):
        try:
            index = int(last)
        except ValueError as exc:
            raise TraceIntegrityError("Replay array index is invalid.") from exc
        if not 0 <= index < len(current):
            raise TraceIntegrityError("Replay array index is out of range.")
        if current[index] != change.old:
            raise TraceIntegrityError("Replay old value does not match state.")
        if change.new is None:
            current.pop(index)
        else:
            current[index] = change.new
        return
    raise TraceIntegrityError("Replay path does not resolve to a container.")


def _change_entries(raw: object) -> tuple[StateChange, ...]:
    if not isinstance(raw, list):
        raise TraceIntegrityError("State changes must be an array.")
    changes: list[StateChange] = []
    for item in raw:
        if not isinstance(item, dict):
            raise TraceIntegrityError("State change entries must be objects.")
        path = item.get("path")
        if not isinstance(path, str):
            raise TraceIntegrityError("State change path must be a string.")
        if "old" not in item or "new" not in item:
            raise TraceIntegrityError("State change requires old and new values.")
        changes.append(
            StateChange(
                path=path,
                old=cast(JsonValue, item["old"]),
                new=cast(JsonValue, item["new"]),
            )
        )
    return tuple(changes)


class ReplayVerifier:
    def verify_integrity(self, bundle: TraceBundle) -> IntegrityReport:
        return verify_integrity(bundle)

    def reconstruct(self, initial: WorldFixture, bundle: TraceBundle) -> ReplayState:
        report = self.verify_integrity(bundle)
        if not report.ok:
            raise TraceIntegrityError(
                "Trace integrity verification failed.",
                details=[ErrorDetail("trace", item) for item in report.errors[:20]],
            )
        initial_world = SyntheticWorld.from_fixture(initial)
        initial_snapshot = initial_world.snapshot()
        initial_hash = initial_world.semantic_hash()
        if initial_hash != bundle.initial_state_hash:
            raise TraceIntegrityError(
                "Initial world does not match the trace initial state hash.",
                details=[
                    ErrorDetail(
                        "initial_state_hash",
                        "fixture state hash differs from trace initial hash",
                    )
                ],
            )
        snapshot = deepcopy(initial_snapshot)
        current_hash = initial_hash
        steps: list[ReplayStep] = []
        tool_result_pre: dict[str, str | None] = {}
        for event in bundle.events:
            changes: tuple[StateChange, ...] = ()
            if event.kind is EventKind.TOOL_RESULT:
                if event.pre_state_hash != current_hash:
                    raise TraceIntegrityError(
                        "Tool result pre-state hash does not match replay state."
                    )
                diff_changes = _change_entries(event.payload.get("state_diff"))
                if diff_changes:
                    for change in diff_changes:
                        _apply_change(snapshot, change)
                    _normalize_snapshot(snapshot)
                    current_hash = _snapshot_hash(snapshot)
                if event.post_state_hash != current_hash:
                    raise TraceIntegrityError(
                        "Tool result post-state hash does not match replay state."
                    )
                if event.correlation_id is not None:
                    tool_result_pre[event.correlation_id] = event.pre_state_hash
            elif event.kind is EventKind.STATE_CHANGED:
                correlation = event.correlation_id or ""
                if event.pre_state_hash != tool_result_pre.get(correlation):
                    raise TraceIntegrityError(
                        "State change pre-state hash does not match its tool result."
                    )
                if event.post_state_hash != current_hash:
                    raise TraceIntegrityError(
                        "State change post-state hash does not match replay state."
                    )
                changes = _change_entries(event.payload.get("changes"))
            else:
                if event.pre_state_hash != current_hash or event.post_state_hash != current_hash:
                    raise TraceIntegrityError("Event state hashes do not match replay state.")
            steps.append(
                ReplayStep(
                    seq=event.seq,
                    tick=event.tick,
                    kind=event.kind,
                    correlation_id=event.correlation_id,
                    state_hash=current_hash,
                    changes=changes,
                )
            )
        if current_hash != bundle.final_state_hash:
            raise TraceIntegrityError(
                "Reconstructed final state hash does not match the trace bundle."
            )
        final_world = SyntheticWorld.from_snapshot(deepcopy(snapshot))
        return ReplayState(
            initial_hash=initial_hash,
            final_hash=current_hash,
            initial_snapshot=initial_snapshot,
            final_snapshot=deepcopy(snapshot),
            final_world=final_world,
            steps=tuple(steps),
            semantic_digest=bundle.semantic_digest,
        )
