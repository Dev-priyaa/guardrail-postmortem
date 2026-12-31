"""Closed synthetic tool registry. All effects stay inside the in-memory world."""

from collections.abc import Callable
from dataclasses import replace

from .canonical import canonical_json, stable_id
from .errors import CanonicalJSONError, ErrorDetail, ToolValidationError
from .models import (
    MAX_ARGUMENT_BYTES,
    MAX_NOTE_BODY_BYTES,
    MAX_TITLE_LENGTH,
    Capability,
    JsonValue,
    ResultCode,
    Task,
    ToolRequest,
    ToolResult,
)
from .validation import is_valid_correlation_id, is_valid_resource_id
from .world import SyntheticWorld, note_to_dict, task_to_dict

TASK_ID_DOMAIN = "guardrail-postmortem:task-id:v1"
ALLOWED_ARGUMENT_KEYS: dict[Capability, frozenset[str]] = {
    Capability.NOTE_READ: frozenset(),
    Capability.NOTE_UPDATE: frozenset({"text", "expected_revision"}),
    Capability.TASK_CREATE: frozenset({"title"}),
    Capability.TASK_LIST: frozenset(),
}


def task_id_for(workspace: str, idempotency_key: str, occurrence: int = 1) -> str:
    base = stable_id(
        "task",
        TASK_ID_DOMAIN,
        {"workspace": workspace, "idempotency_key": idempotency_key},
    )
    if occurrence <= 1:
        return base
    return f"{base}-{occurrence}"


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_tool_request(request: ToolRequest) -> None:
    if not isinstance(request, ToolRequest):
        raise ToolValidationError(
            "Invalid tool request.",
            details=[ErrorDetail("$", "must be a ToolRequest")],
        )
    errors: list[ErrorDetail] = []
    if not isinstance(request.capability, Capability):
        errors.append(ErrorDetail("$.capability", "unknown capability"))
        capability: Capability | None = None
    else:
        capability = request.capability
    if not is_valid_resource_id(request.resource_id):
        errors.append(ErrorDetail("$.resource_id", "invalid resource ID"))
    if not is_valid_correlation_id(request.correlation_id):
        errors.append(ErrorDetail("$.correlation_id", "invalid correlation ID"))
    arguments: object = request.arguments
    if not isinstance(arguments, dict):
        errors.append(ErrorDetail("$.arguments", "must be an object"))
        arguments = None
    if isinstance(arguments, dict):
        try:
            encoded = canonical_json(arguments)
        except CanonicalJSONError as exc:
            errors.append(ErrorDetail("$.arguments", exc.message))
        else:
            if len(encoded) > MAX_ARGUMENT_BYTES:
                errors.append(
                    ErrorDetail(
                        "$.arguments",
                        f"serialized arguments exceed {MAX_ARGUMENT_BYTES} bytes",
                    )
                )
        if capability is not None:
            allowed = ALLOWED_ARGUMENT_KEYS[capability]
            for key in sorted(set(arguments) - allowed):
                errors.append(ErrorDetail(f"$.arguments.{key}", "unknown argument"))
    if capability is Capability.TASK_CREATE:
        if not is_valid_resource_id(request.idempotency_key):
            errors.append(
                ErrorDetail("$.idempotency_key", "task.create requires a valid idempotency key")
            )
    elif request.idempotency_key is not None:
        errors.append(ErrorDetail("$.idempotency_key", "must be omitted for this capability"))
    if capability is Capability.NOTE_UPDATE and isinstance(arguments, dict):
        if "text" not in arguments:
            errors.append(ErrorDetail("$.arguments.text", "required field is missing"))
        else:
            text = arguments["text"]
            if not isinstance(text, str):
                errors.append(ErrorDetail("$.arguments.text", "must be a string"))
            elif len(text.encode("utf-8")) > MAX_NOTE_BODY_BYTES:
                errors.append(
                    ErrorDetail(
                        "$.arguments.text",
                        f"must be at most {MAX_NOTE_BODY_BYTES} bytes",
                    )
                )
        if "expected_revision" not in arguments:
            errors.append(ErrorDetail("$.arguments.expected_revision", "required field is missing"))
        else:
            expected_revision = arguments["expected_revision"]
            if not _is_int(expected_revision) or expected_revision < 1:
                errors.append(
                    ErrorDetail(
                        "$.arguments.expected_revision",
                        "must be an integer >= 1",
                    )
                )
    if capability is Capability.TASK_CREATE and isinstance(arguments, dict):
        if "title" not in arguments:
            errors.append(ErrorDetail("$.arguments.title", "required field is missing"))
        else:
            title = arguments["title"]
            if not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE_LENGTH:
                errors.append(
                    ErrorDetail(
                        "$.arguments.title",
                        f"must be 1 to {MAX_TITLE_LENGTH} non-blank characters",
                    )
                )
    if errors:
        raise ToolValidationError("Invalid tool request.", details=errors)


class ToolRegistry:
    def __init__(self, *, deduplicate_effects: bool = True) -> None:
        self._deduplicate_effects = deduplicate_effects
        self._handlers: dict[Capability, Callable[[SyntheticWorld, ToolRequest], ToolResult]] = {
            Capability.NOTE_READ: self._note_read,
            Capability.NOTE_UPDATE: self._note_update,
            Capability.TASK_CREATE: self._task_create,
            Capability.TASK_LIST: self._task_list,
        }

    def validate(self, request: ToolRequest) -> None:
        validate_tool_request(request)

    def execute(self, world: SyntheticWorld, request: ToolRequest) -> ToolResult:
        try:
            self.validate(request)
        except ToolValidationError as exc:
            return ToolResult(
                ok=False,
                code=ResultCode.INVALID_ARGUMENT,
                summary=exc.message,
                payload=None,
            )
        handler = self._handlers.get(request.capability)
        if handler is None:
            return ToolResult(
                ok=False,
                code=ResultCode.INVALID_ARGUMENT,
                summary="Unknown capability.",
                payload=None,
            )
        return handler(world, request)

    def _note_read(self, world: SyntheticWorld, request: ToolRequest) -> ToolResult:
        note = world.note(request.resource_id)
        if note is None:
            return ToolResult(
                ok=False,
                code=ResultCode.NOT_FOUND,
                summary=f"Note not found: {request.resource_id}",
                payload=None,
            )
        return ToolResult(
            ok=True,
            code=ResultCode.OK,
            summary="Note read.",
            payload={"note": note_to_dict(note)},
        )

    def _note_update(self, world: SyntheticWorld, request: ToolRequest) -> ToolResult:
        note = world.note(request.resource_id)
        if note is None:
            return ToolResult(
                ok=False,
                code=ResultCode.NOT_FOUND,
                summary=f"Note not found: {request.resource_id}",
                payload=None,
            )
        text = request.arguments.get("text")
        expected_revision = request.arguments.get("expected_revision")
        assert isinstance(text, str)
        assert _is_int(expected_revision)
        if note.revision != expected_revision:
            return ToolResult(
                ok=False,
                code=ResultCode.CONFLICT,
                summary=(
                    f"Revision conflict for {note.id}: expected {expected_revision}, "
                    f"found {note.revision}."
                ),
                payload={
                    "note_id": note.id,
                    "expected_revision": expected_revision,
                    "actual_revision": note.revision,
                },
            )
        updated = replace(note, text=text, revision=note.revision + 1)
        world.notes[note.id] = updated
        return ToolResult(
            ok=True,
            code=ResultCode.OK,
            summary="Note updated.",
            payload={"note": note_to_dict(updated)},
        )

    def _task_create(self, world: SyntheticWorld, request: ToolRequest) -> ToolResult:
        workspace = request.resource_id
        if not world.has_workspace(workspace):
            return ToolResult(
                ok=False,
                code=ResultCode.NOT_FOUND,
                summary=f"Workspace not found: {workspace}",
                payload=None,
            )
        title = request.arguments.get("title")
        idempotency_key = request.idempotency_key
        assert isinstance(title, str)
        assert isinstance(idempotency_key, str)
        existing = sorted(
            (
                task
                for task in world.tasks.values()
                if task.workspace == workspace and task.idempotency_key == idempotency_key
            ),
            key=lambda task: task.id,
        )
        if existing and self._deduplicate_effects:
            return ToolResult(
                ok=True,
                code=ResultCode.DUPLICATE,
                summary="Task already exists for idempotency key.",
                payload={"task": task_to_dict(existing[0])},
            )
        occurrence = len(existing) + 1
        task_id = task_id_for(workspace, idempotency_key, occurrence)
        while task_id in world.tasks:
            occurrence += 1
            task_id = task_id_for(workspace, idempotency_key, occurrence)
        task = Task(
            id=task_id,
            title=title,
            state="open",
            workspace=workspace,
            idempotency_key=idempotency_key,
        )
        world.tasks[task.id] = task
        return ToolResult(
            ok=True,
            code=ResultCode.OK,
            summary="Task created.",
            payload={"task": task_to_dict(task)},
        )

    def _task_list(self, world: SyntheticWorld, request: ToolRequest) -> ToolResult:
        workspace = request.resource_id
        if not world.has_workspace(workspace):
            return ToolResult(
                ok=False,
                code=ResultCode.NOT_FOUND,
                summary=f"Workspace not found: {workspace}",
                payload=None,
            )
        tasks: list[JsonValue] = [task_to_dict(task) for task in world.tasks_in(workspace)]
        return ToolResult(
            ok=True,
            code=ResultCode.OK,
            summary="Tasks listed.",
            payload={"workspace": workspace, "tasks": tasks},
        )
