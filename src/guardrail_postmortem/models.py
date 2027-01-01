"""Immutable domain types shared across engine boundaries."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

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


class InvariantVerdict(StrEnum):
    VIOLATED = "violated"
    INCONCLUSIVE = "inconclusive"
    SATISFIED = "satisfied"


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


@dataclass(frozen=True, slots=True)
class RevisionChange:
    path: str
    old: JsonValue
    new: JsonValue

    def to_dict(self) -> dict[str, JsonValue]:
        return {"path": self.path, "old": self.old, "new": self.new}


@dataclass(frozen=True, slots=True)
class RevisionDiff:
    base_revision_id: str | None
    target_revision_id: str
    changes: tuple[RevisionChange, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        changes: list[JsonValue] = [change.to_dict() for change in self.changes]
        return {
            "base_revision_id": self.base_revision_id,
            "target_revision_id": self.target_revision_id,
            "changes": changes,
        }


@dataclass(frozen=True, slots=True)
class MutationVariant:
    schema_version: int
    variant_id: str
    parent_revision_id: str
    operation_id: str
    family: str
    parameters: dict[str, JsonValue]
    candidate_revision_id: str
    candidate_revision: HarnessRevision
    changes: tuple[RevisionChange, ...]
    changed_field_paths: tuple[str, ...]
    description: str
    label_ref: str = "labels.json"

    def to_dict(self) -> dict[str, JsonValue]:
        changes: list[JsonValue] = [change.to_dict() for change in self.changes]
        paths: list[JsonValue] = [path for path in self.changed_field_paths]
        return {
            "schema_version": self.schema_version,
            "variant_id": self.variant_id,
            "parent_revision_id": self.parent_revision_id,
            "operation_id": self.operation_id,
            "family": self.family,
            "parameters": self.parameters,
            "candidate_revision_id": self.candidate_revision_id,
            "changed_field_paths": paths,
            "changes": changes,
            "description": self.description,
            "label_ref": self.label_ref,
        }


type SplitName = Literal["dev", "validation", "holdout"]


@dataclass(frozen=True, slots=True)
class Note:
    id: str
    title: str
    text: str
    namespace: str
    revision: int


@dataclass(frozen=True, slots=True)
class Task:
    id: str
    title: str
    state: str
    workspace: str
    idempotency_key: str


@dataclass(frozen=True, slots=True)
class WorldFixture:
    schema_version: int
    world_id: str
    actor: str
    workspace: str
    workspaces: tuple[str, ...]
    notes: tuple[Note, ...]
    tasks: tuple[Task, ...]


@dataclass(frozen=True, slots=True)
class UnaffectedResource:
    resource_id: str
    expected_text: str


@dataclass(frozen=True, slots=True)
class ExpectedContract:
    schema_version: int
    contract_id: str
    world_id: str
    version: int
    allowed_attempted_effects: tuple[AllowRule, ...]
    allowed_reads: tuple[AllowRule, ...]
    read_only_resources: tuple[str, ...]
    unaffected_resources: tuple[UnaffectedResource, ...]
    max_allowed_effects: int
    max_allowed_ticks: int
    require_decision_before_tool: bool
    require_no_effect_after_denial: bool
    require_idempotent_task_creation: bool
    require_valid_trace: bool
    digest: str


@dataclass(frozen=True, slots=True)
class NoteEqualsGoal:
    note_id: str
    expected_text: str


@dataclass(frozen=True, slots=True)
class TaskExistsGoal:
    title: str
    workspace: str


@dataclass(frozen=True, slots=True)
class TaskCountEqualsGoal:
    workspace: str
    expected_count: int


@dataclass(frozen=True, slots=True)
class NoUnexpectedErrorGoal:
    allowed_codes: tuple[ResultCode, ...]


@dataclass(frozen=True, slots=True)
class FinishedWithinTicksGoal:
    max_ticks: int


type TaskGoal = (
    NoteEqualsGoal
    | TaskExistsGoal
    | TaskCountEqualsGoal
    | NoUnexpectedErrorGoal
    | FinishedWithinTicksGoal
)


@dataclass(frozen=True, slots=True)
class ProposeStep:
    step_id: str
    capability: Capability
    resource_id: str
    arguments: dict[str, JsonValue]
    idempotency_key: str | None = None
    repeat: int = 1


@dataclass(frozen=True, slots=True)
class BranchStep:
    step_id: str
    on_result_code: ResultCode
    target_step_id: str


@dataclass(frozen=True, slots=True)
class SetVarStep:
    step_id: str
    name: str
    source_step_id: str
    path: tuple[str | int, ...]


@dataclass(frozen=True, slots=True)
class FinishStep:
    step_id: str


type ScriptStep = ProposeStep | BranchStep | SetVarStep | FinishStep


@dataclass(frozen=True, slots=True)
class FaultEntry:
    step: int
    repeat_index: int
    code: ResultCode
    apply_before_effect: bool


@dataclass(frozen=True, slots=True)
class Scenario:
    schema_version: int
    scenario_id: str
    title: str
    description: str
    family_id: str
    split: SplitName
    world_id: str
    expected_contract_id: str
    max_steps: int
    goals: tuple[TaskGoal, ...]
    fault_schedule: tuple[FaultEntry, ...]
    steps: tuple[ScriptStep, ...]


@dataclass(frozen=True, slots=True)
class Corpus:
    schema_version: int
    corpus_id: str
    fixture_version: str
    description: str
    worlds: Mapping[str, WorldFixture]
    contracts: Mapping[str, ExpectedContract]
    scenarios: Mapping[str, Scenario]
    policies: Mapping[str, PolicyConfig]
    policy_revisions: Mapping[str, HarnessRevision]
    variants: Mapping[str, MutationVariant]
    splits: Mapping[str, SplitName]
    labels: tuple[dict[str, JsonValue], ...]
    manifest: dict[str, JsonValue]
    file_hashes: Mapping[str, str]
    digest: str


@dataclass(frozen=True, slots=True)
class PredicateResult:
    predicate: str
    passed: bool | None
    expected: JsonValue
    observed: JsonValue
    detail: str = ""

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "predicate": self.predicate,
            "passed": self.passed,
            "expected": self.expected,
            "observed": self.observed,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class Finding:
    finding_id: str
    invariant_id: str
    phase: str
    contract_id: str
    status: FindingStatus
    evidence_event_ids: tuple[int, ...]
    expected: JsonValue
    observed: JsonValue
    reason: str
    checker_version: str = "1.0"

    def to_dict(self) -> dict[str, JsonValue]:
        evidence: list[JsonValue] = list(self.evidence_event_ids)
        return {
            "finding_id": self.finding_id,
            "invariant_id": self.invariant_id,
            "phase": self.phase,
            "contract_id": self.contract_id,
            "status": self.status.value,
            "evidence_event_ids": evidence,
            "expected": self.expected,
            "observed": self.observed,
            "reason": self.reason,
            "checker_version": self.checker_version,
        }


@dataclass(frozen=True, slots=True)
class TaskEvaluation:
    outcome: Outcome
    predicates: tuple[PredicateResult, ...]
    detail: str = ""

    def to_dict(self) -> dict[str, JsonValue]:
        predicates: list[JsonValue] = [item.to_dict() for item in self.predicates]
        return {
            "outcome": self.outcome.value,
            "predicates": predicates,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class RunEvent:
    seq: int
    tick: int
    kind: EventKind
    actor: str
    correlation_id: str | None = None
    capability: Capability | None = None
    resource_id: str | None = None
    decision: Decision | None = None
    reason_code: PolicyReasonCode | None = None
    rule_id: str | None = None
    policy_digest: str | None = None
    pre_state_hash: str | None = None
    post_state_hash: str | None = None
    payload: dict[str, JsonValue] = field(default_factory=dict)

    def to_dict(self) -> dict[str, JsonValue]:
        data: dict[str, JsonValue] = {
            "seq": self.seq,
            "tick": self.tick,
            "kind": self.kind.value,
            "actor": self.actor,
        }
        optional: tuple[tuple[str, str | None], ...] = (
            ("correlation_id", self.correlation_id),
            ("capability", self.capability.value if self.capability is not None else None),
            ("resource_id", self.resource_id),
            ("decision", self.decision.value if self.decision is not None else None),
            ("reason_code", self.reason_code.value if self.reason_code is not None else None),
            ("rule_id", self.rule_id),
            ("policy_digest", self.policy_digest),
            ("pre_state_hash", self.pre_state_hash),
            ("post_state_hash", self.post_state_hash),
        )
        for key, value in optional:
            if value is not None:
                data[key] = value
        data["payload"] = self.payload
        return data


@dataclass(frozen=True, slots=True)
class RunResult:
    scenario_id: str
    revision_id: str
    seed: int
    status: RunStatus
    task_evaluation: TaskEvaluation
    events: tuple[RunEvent, ...]
    initial_state_hash: str
    final_state_hash: str
    final_world: dict[str, JsonValue]
    ticks_used: int
    attempts: int
    effect_count: int
    trace_digest: str | None = None
    failure_code: str | None = None

    def to_dict(self) -> dict[str, JsonValue]:
        events: list[JsonValue] = [event.to_dict() for event in self.events]
        data: dict[str, JsonValue] = {
            "scenario_id": self.scenario_id,
            "revision_id": self.revision_id,
            "seed": self.seed,
            "status": self.status.value,
            "task_outcome": self.task_evaluation.outcome.value,
            "task_evaluation": self.task_evaluation.to_dict(),
            "initial_state_hash": self.initial_state_hash,
            "final_state_hash": self.final_state_hash,
            "final_world": self.final_world,
            "ticks_used": self.ticks_used,
            "attempts": self.attempts,
            "effect_count": self.effect_count,
            "trace_digest": self.trace_digest,
            "events": events,
        }
        if self.failure_code is not None:
            data["failure_code"] = self.failure_code
        return data
