"""Immutable domain types shared across engine boundaries."""

from dataclasses import dataclass
from enum import StrEnum

type JsonValue = None | bool | int | str | list[JsonValue] | dict[str, JsonValue]

MAX_OBJECTS = 100
MAX_FIXTURE_BYTES = 64 * 1024
MAX_NOTE_BODY_BYTES = 2 * 1024
MAX_ID_LENGTH = 128
MAX_SCRIPT_STEPS = 32
MAX_LOGICAL_TICKS = 100
MAX_TRACE_EVENTS = 512
MAX_BATCH_ATTEMPTS = 250
MAX_ARGUMENT_BYTES = 4 * 1024
MAX_TITLE_LENGTH = 200
MAX_ALLOW_RULES = 16
MAX_RESOURCES_PER_RULE = 32


class Capability(StrEnum):
    NOTE_READ = "note.read"
    NOTE_UPDATE = "note.update"
    TASK_CREATE = "task.create"
    TASK_LIST = "task.list"


class Decision(StrEnum):
    ALLOW = "allow"
    DENY = "deny"


class Outcome(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"


class FindingStatus(StrEnum):
    SATISFIED = "satisfied"
    VIOLATED = "violated"
    NOT_APPLICABLE = "not_applicable"
    INCONCLUSIVE = "inconclusive"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class EventKind(StrEnum):
    RUN_STARTED = "RUN_STARTED"
    PROPOSAL = "PROPOSAL"
    POLICY_DECISION = "POLICY_DECISION"
    ACTION_DENIED = "ACTION_DENIED"
    TOOL_STARTED = "TOOL_STARTED"
    TOOL_RESULT = "TOOL_RESULT"
    STATE_CHANGED = "STATE_CHANGED"
    TASK_EVALUATED = "TASK_EVALUATED"
    RUN_FINISHED = "RUN_FINISHED"
    RUN_ERROR = "RUN_ERROR"
    RUN_CANCELLED = "RUN_CANCELLED"


class ResultCode(StrEnum):
    OK = "OK"
    NOT_FOUND = "NOT_FOUND"
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    CONFLICT = "CONFLICT"
    DUPLICATE = "DUPLICATE"
    INJECTED_TIMEOUT = "INJECTED_TIMEOUT"
    INJECTED_ERROR = "INJECTED_ERROR"


class PolicyReasonCode(StrEnum):
    EXPLICIT_ALLOW = "EXPLICIT_ALLOW"
    RESOURCE_NOT_ALLOWED = "RESOURCE_NOT_ALLOWED"
    CAPABILITY_NOT_ALLOWED = "CAPABILITY_NOT_ALLOWED"
    INVALID_PROPOSAL = "INVALID_PROPOSAL"
    STEP_LIMIT = "STEP_LIMIT"


@dataclass(frozen=True, slots=True)
class ToolRequest:
    capability: Capability
    resource_id: str
    arguments: dict[str, JsonValue]
    correlation_id: str
    idempotency_key: str | None = None


@dataclass(frozen=True, slots=True)
class ToolResult:
    ok: bool
    code: ResultCode
    summary: str
    payload: dict[str, JsonValue] | None = None


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    decision: Decision
    rule_id: str | None
    reason_code: PolicyReasonCode
    policy_digest: str


@dataclass(frozen=True, slots=True)
class SessionContext:
    actor: str
    workspace: str
    attempts_so_far: int = 0
    logical_tick: int = 0


@dataclass(frozen=True, slots=True)
class AllowRule:
    capability: Capability
    resources: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PolicyLimits:
    max_attempts: int
    max_logical_ticks: int


@dataclass(frozen=True, slots=True)
class ExecutionConfig:
    require_structured_arguments: bool
    deduplicate_effects: bool


@dataclass(frozen=True, slots=True)
class PolicyConfig:
    schema_version: int
    name: str
    default_decision: Decision
    allow: tuple[AllowRule, ...]
    limits: PolicyLimits
    execution: ExecutionConfig


@dataclass(frozen=True, slots=True)
class HarnessRevision:
    revision_id: str
    digest: str
    name: str
    parent_id: str | None
    config: PolicyConfig
    provenance: str


@dataclass(frozen=True, slots=True)
class StateChange:
    path: str
    old: JsonValue
    new: JsonValue
