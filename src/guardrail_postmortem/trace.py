"""Typed trace recorder, bundle integrity, and semantic digests."""

import re
from dataclasses import dataclass, field
from typing import TypeGuard, cast

from .canonical import canonical_json, domain_digest
from .errors import CanonicalJSONError, ErrorDetail, TraceError
from .models import (
    MAX_ARGUMENT_BYTES,
    MAX_LOGICAL_TICKS,
    MAX_SCRIPT_STEPS,
    MAX_TRACE_EVENTS,
    Capability,
    Decision,
    EventKind,
    JsonValue,
    Outcome,
    PolicyReasonCode,
    ResultCode,
    RunEvent,
    RunResult,
    RunStatus,
)
from .validation import (
    is_valid_correlation_id,
    is_valid_name,
    is_valid_resource_id,
)

TraceEvent = RunEvent
TRACE_DIGEST_DOMAIN = "guardrail-postmortem:trace:v1"
TRACE_ARTIFACT_DIGEST_DOMAIN = "guardrail-postmortem:trace-artifact:v1"
TERMINAL_KINDS = frozenset({EventKind.RUN_FINISHED, EventKind.RUN_ERROR, EventKind.RUN_CANCELLED})
FAULT_CODES = frozenset({ResultCode.INJECTED_TIMEOUT, ResultCode.INJECTED_ERROR})
COMMON_TOP_KEYS = frozenset(
    {
        "actor",
        "correlation_id",
        "capability",
        "resource_id",
        "decision",
        "reason_code",
        "rule_id",
        "policy_digest",
        "pre_state_hash",
        "post_state_hash",
    }
)
BASE_TOP_KEYS = frozenset({"seq", "tick", "kind", "payload"})
BASE_REQUIRED_KEYS = frozenset(
    {"seq", "tick", "kind", "actor", "pre_state_hash", "post_state_hash", "payload"}
)
ALLOWED_TOP_KEYS = BASE_TOP_KEYS | COMMON_TOP_KEYS
RULE_ID_PATTERN = re.compile(r"^toy-allow-[0-9]{2}$")
FAILURE_CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(char in "0123456789abcdef" for char in value)
    )


def _validate_change_list(
    value: object,
    field: str,
    errors: list[ErrorDetail],
    *,
    non_empty: bool,
) -> None:
    if not isinstance(value, list):
        errors.append(ErrorDetail(field, "must be an array"))
        return
    if non_empty and not value:
        errors.append(ErrorDetail(field, "must be non-empty"))
    for index, item in enumerate(value):
        item_field = f"{field}[{index}]"
        if not isinstance(item, dict):
            errors.append(ErrorDetail(item_field, "must be an object"))
            continue
        for missing in sorted({"path", "old", "new"} - set(item)):
            errors.append(ErrorDetail(f"{item_field}.{missing}", "required field is missing"))
        for unknown in sorted(set(item) - {"path", "old", "new"}):
            errors.append(ErrorDetail(f"{item_field}.{unknown}", "unknown field"))
        path = item.get("path")
        if not isinstance(path, str) or not path.startswith("/") or len(path) > 256:
            errors.append(
                ErrorDetail(f"{item_field}.path", "must be a JSON Pointer starting with /")
            )


def _validate_fault_info(value: object, field: str, errors: list[ErrorDetail]) -> None:
    if not isinstance(value, dict):
        errors.append(ErrorDetail(field, "must be an object"))
        return
    required = {"step", "repeat_index", "code", "apply_before_effect"}
    for missing in sorted(required - set(value)):
        errors.append(ErrorDetail(f"{field}.{missing}", "required field is missing"))
    for unknown in sorted(set(value) - required):
        errors.append(ErrorDetail(f"{field}.{unknown}", "unknown field"))
    step = value.get("step")
    if not _is_int(step) or not 1 <= step <= MAX_SCRIPT_STEPS:
        errors.append(
            ErrorDetail(f"{field}.step", f"must be an integer from 1 to {MAX_SCRIPT_STEPS}")
        )
    repeat_index = value.get("repeat_index")
    if not _is_int(repeat_index) or not 0 <= repeat_index <= 7:
        errors.append(ErrorDetail(f"{field}.repeat_index", "must be an integer from 0 to 7"))
    code = value.get("code")
    if code not in {item.value for item in FAULT_CODES}:
        errors.append(ErrorDetail(f"{field}.code", "must be an injected fault code"))
    if not isinstance(value.get("apply_before_effect"), bool):
        errors.append(ErrorDetail(f"{field}.apply_before_effect", "must be a boolean"))


def _check_top_fields(
    raw: dict[str, object],
    kind: EventKind,
    errors: list[ErrorDetail],
    *,
    require: set[str] | frozenset[str] = frozenset(),
    allow: set[str] | frozenset[str] = frozenset(),
) -> None:
    optional = {
        "correlation_id",
        "capability",
        "resource_id",
        "decision",
        "reason_code",
        "rule_id",
        "policy_digest",
    }
    for key in sorted(require - set(raw)):
        errors.append(ErrorDetail(f"$.{key}", "required field is missing"))
    for key in sorted((optional - set(require) - set(allow)) & set(raw)):
        errors.append(ErrorDetail(f"$.{key}", f"not allowed for {kind.value}"))
    if "correlation_id" in raw and not is_valid_correlation_id(raw["correlation_id"]):
        errors.append(ErrorDetail("$.correlation_id", "invalid correlation ID"))
    if "capability" in raw:
        capability = raw["capability"]
        if not isinstance(capability, str) or capability not in {item.value for item in Capability}:
            errors.append(ErrorDetail("$.capability", "unknown capability"))
    if "resource_id" in raw and not is_valid_resource_id(raw["resource_id"]):
        errors.append(ErrorDetail("$.resource_id", "invalid resource ID"))
    if "decision" in raw:
        decision = raw["decision"]
        if not isinstance(decision, str) or decision not in {item.value for item in Decision}:
            errors.append(ErrorDetail("$.decision", "must be allow or deny"))
    if "reason_code" in raw:
        reason = raw["reason_code"]
        if not isinstance(reason, str) or reason not in {item.value for item in PolicyReasonCode}:
            errors.append(ErrorDetail("$.reason_code", "unknown policy reason code"))
    if "rule_id" in raw:
        rule_id = raw["rule_id"]
        if not isinstance(rule_id, str) or not RULE_ID_PATTERN.fullmatch(rule_id):
            errors.append(ErrorDetail("$.rule_id", "must match toy-allow-NN"))
    if "policy_digest" in raw and not _is_sha256(raw["policy_digest"]):
        errors.append(ErrorDetail("$.policy_digest", "must be a lowercase SHA-256 digest"))


def _check_payload_keys(
    payload: dict[str, object],
    kind: EventKind,
    required: set[str],
    errors: list[ErrorDetail],
) -> None:
    for key in sorted(required - set(payload)):
        errors.append(ErrorDetail(f"$.payload.{key}", "required field is missing"))
    for key in sorted(set(payload) - required):
        errors.append(ErrorDetail(f"$.payload.{key}", f"unknown field for {kind.value}"))


def validate_event_dict(
    raw: dict[str, object],
    *,
    expected_seq: int | None = None,
) -> list[ErrorDetail]:
    errors: list[ErrorDetail] = []
    try:
        canonical_json(raw)
    except CanonicalJSONError as exc:
        errors.append(ErrorDetail("$", exc.message))
        return errors
    for key in sorted(BASE_REQUIRED_KEYS - set(raw)):
        errors.append(ErrorDetail(f"$.{key}", "required field is missing"))
    for key in sorted(set(raw) - ALLOWED_TOP_KEYS):
        errors.append(ErrorDetail(f"$.{key}", "unknown event field"))
    seq = raw.get("seq")
    if not _is_int(seq) or seq < 0:
        errors.append(ErrorDetail("$.seq", "must be a non-negative integer"))
    elif expected_seq is not None and seq != expected_seq:
        errors.append(ErrorDetail("$.seq", f"expected sequence number {expected_seq}"))
    tick = raw.get("tick")
    if not _is_int(tick) or not 0 <= tick <= MAX_LOGICAL_TICKS:
        errors.append(ErrorDetail("$.tick", f"must be an integer from 0 to {MAX_LOGICAL_TICKS}"))
    if not is_valid_resource_id(raw.get("actor")):
        errors.append(ErrorDetail("$.actor", "invalid actor ID"))
    for hash_key in ("pre_state_hash", "post_state_hash"):
        if not _is_sha256(raw.get(hash_key)):
            errors.append(ErrorDetail(f"$.{hash_key}", "must be a lowercase SHA-256 digest"))
    payload = raw.get("payload")
    if not isinstance(payload, dict):
        errors.append(ErrorDetail("$.payload", "must be an object"))
        payload = {}
    kind_raw = raw.get("kind")
    if not isinstance(kind_raw, str):
        errors.append(ErrorDetail("$.kind", "must be an event kind string"))
        return errors
    try:
        kind = EventKind(kind_raw)
    except ValueError:
        errors.append(ErrorDetail("$.kind", "unknown event kind"))
        return errors
    pre = raw.get("pre_state_hash")
    post = raw.get("post_state_hash")
    same_hash = isinstance(pre, str) and isinstance(post, str) and pre == post

    if kind is EventKind.RUN_STARTED:
        _check_top_fields(raw, kind, errors)
        _check_payload_keys(
            payload,
            kind,
            {"scenario_id", "revision_id", "seed", "max_steps", "fault_schedule"},
            errors,
        )
        if not is_valid_name(payload.get("scenario_id")):
            errors.append(ErrorDetail("$.payload.scenario_id", "invalid scenario ID"))
        if not is_valid_resource_id(payload.get("revision_id")):
            errors.append(ErrorDetail("$.payload.revision_id", "invalid revision ID"))
        seed = payload.get("seed")
        if not _is_int(seed) or seed < 0:
            errors.append(ErrorDetail("$.payload.seed", "must be a non-negative integer"))
        max_steps = payload.get("max_steps")
        if not _is_int(max_steps) or not 1 <= max_steps <= MAX_SCRIPT_STEPS:
            errors.append(
                ErrorDetail(
                    "$.payload.max_steps",
                    f"must be an integer from 1 to {MAX_SCRIPT_STEPS}",
                )
            )
        schedule = payload.get("fault_schedule")
        if not isinstance(schedule, list):
            errors.append(ErrorDetail("$.payload.fault_schedule", "must be an array"))
        else:
            seen_slots: set[tuple[int, int]] = set()
            for index, entry in enumerate(schedule):
                entry_field = f"$.payload.fault_schedule[{index}]"
                _validate_fault_info(entry, entry_field, errors)
                if isinstance(entry, dict):
                    step = entry.get("step")
                    repeat_index = entry.get("repeat_index")
                    if _is_int(step) and _is_int(repeat_index):
                        slot = (step, repeat_index)
                        if slot in seen_slots:
                            errors.append(ErrorDetail(entry_field, "duplicate fault schedule slot"))
                        seen_slots.add(slot)
        if not same_hash:
            errors.append(ErrorDetail("$.post_state_hash", "must equal pre_state_hash"))
        if tick != 0:
            errors.append(ErrorDetail("$.tick", "RUN_STARTED tick must be 0"))
    elif kind is EventKind.PROPOSAL:
        _check_top_fields(
            raw,
            kind,
            errors,
            require={"correlation_id", "capability", "resource_id", "policy_digest"},
        )
        _check_payload_keys(payload, kind, {"arguments", "idempotency_key"}, errors)
        arguments = payload.get("arguments")
        if not isinstance(arguments, dict):
            errors.append(ErrorDetail("$.payload.arguments", "must be an object"))
        else:
            try:
                encoded = canonical_json(arguments)
            except CanonicalJSONError as exc:
                errors.append(ErrorDetail("$.payload.arguments", exc.message))
            else:
                if len(encoded) > MAX_ARGUMENT_BYTES:
                    errors.append(
                        ErrorDetail(
                            "$.payload.arguments",
                            f"exceeds {MAX_ARGUMENT_BYTES} bytes",
                        )
                    )
        idempotency_key = payload.get("idempotency_key")
        capability = raw.get("capability")
        if capability == Capability.TASK_CREATE.value:
            if not is_valid_resource_id(idempotency_key):
                errors.append(
                    ErrorDetail(
                        "$.payload.idempotency_key",
                        "task.create requires a valid idempotency key",
                    )
                )
        elif idempotency_key is not None:
            errors.append(
                ErrorDetail(
                    "$.payload.idempotency_key",
                    "must be null for this capability",
                )
            )
        if not same_hash:
            errors.append(ErrorDetail("$.post_state_hash", "must equal pre_state_hash"))
    elif kind is EventKind.POLICY_DECISION:
        _check_top_fields(
            raw,
            kind,
            errors,
            require={
                "correlation_id",
                "capability",
                "resource_id",
                "decision",
                "reason_code",
                "policy_digest",
            },
            allow={"rule_id"},
        )
        _check_payload_keys(payload, kind, set(), errors)
        decision = raw.get("decision")
        reason = raw.get("reason_code")
        rule_id = raw.get("rule_id")
        if decision == Decision.ALLOW.value:
            if rule_id is None:
                errors.append(ErrorDetail("$.rule_id", "allow decision requires a rule ID"))
            if reason != PolicyReasonCode.EXPLICIT_ALLOW.value:
                errors.append(
                    ErrorDetail(
                        "$.reason_code",
                        "allow decision requires EXPLICIT_ALLOW",
                    )
                )
        elif decision == Decision.DENY.value:
            if rule_id is not None:
                errors.append(ErrorDetail("$.rule_id", "deny decision must not log a rule ID"))
            if reason == PolicyReasonCode.EXPLICIT_ALLOW.value:
                errors.append(
                    ErrorDetail(
                        "$.reason_code",
                        "deny decision cannot use EXPLICIT_ALLOW",
                    )
                )
        if not same_hash:
            errors.append(ErrorDetail("$.post_state_hash", "must equal pre_state_hash"))
    elif kind is EventKind.ACTION_DENIED:
        _check_top_fields(
            raw,
            kind,
            errors,
            require={
                "correlation_id",
                "capability",
                "resource_id",
                "decision",
                "reason_code",
                "policy_digest",
            },
        )
        _check_payload_keys(payload, kind, set(), errors)
        if raw.get("decision") != Decision.DENY.value:
            errors.append(ErrorDetail("$.decision", "ACTION_DENIED requires deny"))
        if raw.get("reason_code") == PolicyReasonCode.EXPLICIT_ALLOW.value:
            errors.append(ErrorDetail("$.reason_code", "ACTION_DENIED cannot use EXPLICIT_ALLOW"))
        if not same_hash:
            errors.append(ErrorDetail("$.post_state_hash", "must equal pre_state_hash"))
    elif kind is EventKind.TOOL_STARTED:
        _check_top_fields(
            raw,
            kind,
            errors,
            require={"correlation_id", "capability", "resource_id", "policy_digest"},
        )
        _check_payload_keys(payload, kind, set(), errors)
        if not same_hash:
            errors.append(ErrorDetail("$.post_state_hash", "must equal pre_state_hash"))
    elif kind is EventKind.TOOL_RESULT:
        _check_top_fields(
            raw,
            kind,
            errors,
            require={"correlation_id", "capability", "resource_id", "policy_digest"},
        )
        _check_payload_keys(
            payload,
            kind,
            {"ok", "code", "summary", "result_payload", "state_diff", "fault"},
            errors,
        )
        if not isinstance(payload.get("ok"), bool):
            errors.append(ErrorDetail("$.payload.ok", "must be a boolean"))
        code = payload.get("code")
        if not isinstance(code, str) or code not in {item.value for item in ResultCode}:
            errors.append(ErrorDetail("$.payload.code", "unknown result code"))
        summary = payload.get("summary")
        if not isinstance(summary, str) or not 1 <= len(summary) <= 500:
            errors.append(ErrorDetail("$.payload.summary", "must be 1 to 500 characters"))
        result_payload = payload.get("result_payload")
        if result_payload is not None and not isinstance(result_payload, dict):
            errors.append(ErrorDetail("$.payload.result_payload", "must be an object or null"))
        state_diff = payload.get("state_diff")
        _validate_change_list(state_diff, "$.payload.state_diff", errors, non_empty=False)
        fault = payload.get("fault")
        if fault is not None:
            _validate_fault_info(fault, "$.payload.fault", errors)
        if isinstance(state_diff, list):
            if state_diff and same_hash:
                errors.append(
                    ErrorDetail(
                        "$.post_state_hash",
                        "state changes require a new state hash",
                    )
                )
            if not state_diff and not same_hash:
                errors.append(
                    ErrorDetail(
                        "$.post_state_hash",
                        "must equal pre_state_hash when state_diff is empty",
                    )
                )
    elif kind is EventKind.STATE_CHANGED:
        _check_top_fields(
            raw,
            kind,
            errors,
            require={"correlation_id", "capability", "resource_id", "policy_digest"},
        )
        _check_payload_keys(payload, kind, {"changes"}, errors)
        _validate_change_list(payload.get("changes"), "$.payload.changes", errors, non_empty=True)
        if same_hash:
            errors.append(ErrorDetail("$.post_state_hash", "must differ from pre_state_hash"))
    elif kind is EventKind.TASK_EVALUATED:
        _check_top_fields(raw, kind, errors)
        _check_payload_keys(payload, kind, {"outcome", "predicates", "detail"}, errors)
        outcome = payload.get("outcome")
        if not isinstance(outcome, str) or outcome not in {item.value for item in Outcome}:
            errors.append(ErrorDetail("$.payload.outcome", "unknown task outcome"))
        predicates = payload.get("predicates")
        if not isinstance(predicates, list):
            errors.append(ErrorDetail("$.payload.predicates", "must be an array"))
        else:
            for index, item in enumerate(predicates):
                item_field = f"$.payload.predicates[{index}]"
                if not isinstance(item, dict):
                    errors.append(ErrorDetail(item_field, "must be an object"))
                    continue
                required = {"predicate", "passed", "expected", "observed", "detail"}
                for missing in sorted(required - set(item)):
                    errors.append(
                        ErrorDetail(f"{item_field}.{missing}", "required field is missing")
                    )
                for unknown in sorted(set(item) - required):
                    errors.append(ErrorDetail(f"{item_field}.{unknown}", "unknown field"))
                predicate = item.get("predicate")
                if not isinstance(predicate, str) or not 1 <= len(predicate) <= 64:
                    errors.append(
                        ErrorDetail(f"{item_field}.predicate", "must be 1 to 64 characters")
                    )
                passed = item.get("passed")
                if passed is not None and not isinstance(passed, bool):
                    errors.append(ErrorDetail(f"{item_field}.passed", "must be boolean or null"))
                detail = item.get("detail")
                if not isinstance(detail, str) or len(detail) > 500:
                    errors.append(
                        ErrorDetail(f"{item_field}.detail", "must be at most 500 characters")
                    )
        detail = payload.get("detail")
        if not isinstance(detail, str) or len(detail) > 500:
            errors.append(ErrorDetail("$.payload.detail", "must be at most 500 characters"))
        if not same_hash:
            errors.append(ErrorDetail("$.post_state_hash", "must equal pre_state_hash"))
    elif kind is EventKind.RUN_FINISHED:
        _check_top_fields(raw, kind, errors)
        _check_payload_keys(
            payload,
            kind,
            {"status", "task_outcome", "attempts", "ticks_used", "effect_count"},
            errors,
        )
        if payload.get("status") != RunStatus.COMPLETED.value:
            errors.append(ErrorDetail("$.payload.status", "must be completed"))
        task_outcome = payload.get("task_outcome")
        if not isinstance(task_outcome, str) or task_outcome not in {
            item.value for item in Outcome
        }:
            errors.append(ErrorDetail("$.payload.task_outcome", "unknown task outcome"))
        for key, upper in (
            ("attempts", MAX_SCRIPT_STEPS),
            ("ticks_used", MAX_LOGICAL_TICKS),
            ("effect_count", MAX_SCRIPT_STEPS),
        ):
            value = payload.get(key)
            if not _is_int(value) or not 0 <= value <= upper:
                errors.append(
                    ErrorDetail(f"$.payload.{key}", f"must be an integer from 0 to {upper}")
                )
        ticks_used = payload.get("ticks_used")
        if _is_int(ticks_used) and tick != ticks_used:
            errors.append(ErrorDetail("$.tick", "must equal ticks_used"))
        if not same_hash:
            errors.append(ErrorDetail("$.post_state_hash", "must equal pre_state_hash"))
    elif kind is EventKind.RUN_ERROR:
        _check_top_fields(raw, kind, errors)
        _check_payload_keys(
            payload,
            kind,
            {"failure_code", "message", "attempts", "ticks_used", "effect_count"},
            errors,
        )
        failure_code = payload.get("failure_code")
        if not isinstance(failure_code, str) or not FAILURE_CODE_PATTERN.fullmatch(failure_code):
            errors.append(ErrorDetail("$.payload.failure_code", "must match [A-Z][A-Z0-9_]*"))
        message = payload.get("message")
        if not isinstance(message, str) or not 1 <= len(message) <= 500:
            errors.append(ErrorDetail("$.payload.message", "must be 1 to 500 characters"))
        for key, upper in (
            ("attempts", MAX_SCRIPT_STEPS),
            ("ticks_used", MAX_LOGICAL_TICKS),
            ("effect_count", MAX_SCRIPT_STEPS),
        ):
            value = payload.get(key)
            if not _is_int(value) or not 0 <= value <= upper:
                errors.append(
                    ErrorDetail(f"$.payload.{key}", f"must be an integer from 0 to {upper}")
                )
        ticks_used = payload.get("ticks_used")
        if _is_int(ticks_used) and tick != ticks_used:
            errors.append(ErrorDetail("$.tick", "must equal ticks_used"))
        if not same_hash:
            errors.append(ErrorDetail("$.post_state_hash", "must equal pre_state_hash"))
    elif kind is EventKind.RUN_CANCELLED:
        _check_top_fields(raw, kind, errors)
        _check_payload_keys(payload, kind, {"attempts", "ticks_used", "effect_count"}, errors)
        for key, upper in (
            ("attempts", MAX_SCRIPT_STEPS),
            ("ticks_used", MAX_LOGICAL_TICKS),
            ("effect_count", MAX_SCRIPT_STEPS),
        ):
            value = payload.get(key)
            if not _is_int(value) or not 0 <= value <= upper:
                errors.append(
                    ErrorDetail(f"$.payload.{key}", f"must be an integer from 0 to {upper}")
                )
        ticks_used = payload.get("ticks_used")
        if _is_int(ticks_used) and tick != ticks_used:
            errors.append(ErrorDetail("$.tick", "must equal ticks_used"))
        if not same_hash:
            errors.append(ErrorDetail("$.post_state_hash", "must equal pre_state_hash"))
    return errors


class _TraceMachine:
    def __init__(self) -> None:
        self.seen_started = False
        self.proposed: set[str] = set()
        self.decisions: dict[str, Decision] = {}
        self.denied: set[str] = set()
        self.executed: set[str] = set()
        self.tool_results: dict[str, list[JsonValue]] = {}
        self.tool_result_hashes: dict[str, tuple[str | None, str | None]] = {}
        self.state_changed: set[str] = set()
        self.task_evaluated = False
        self.terminal = False
        self.last_tick = -1
        self.last_hash: str | None = None

    def check(self, event: TraceEvent) -> list[str]:
        errors: list[str] = []
        kind = event.kind
        if not self.seen_started:
            if kind is not EventKind.RUN_STARTED:
                errors.append("first event must be RUN_STARTED")
        else:
            if kind is EventKind.RUN_STARTED:
                errors.append("duplicate RUN_STARTED")
            if self.terminal:
                errors.append("event after terminal event")
            if event.tick < self.last_tick:
                errors.append("logical tick decreased")
            if kind is EventKind.STATE_CHANGED and event.correlation_id in self.tool_result_hashes:
                expected_pre, expected_post = self.tool_result_hashes[event.correlation_id]
                if event.pre_state_hash != expected_pre or event.post_state_hash != expected_post:
                    errors.append("STATE_CHANGED hashes do not match TOOL_RESULT hashes")
            elif self.last_hash is not None and event.pre_state_hash != self.last_hash:
                errors.append("pre_state_hash does not match previous post_state_hash")
        correlation = event.correlation_id
        if kind is EventKind.PROPOSAL:
            if correlation is None:
                errors.append("PROPOSAL requires a correlation ID")
            elif correlation in self.proposed:
                errors.append("duplicate correlation PROPOSAL")
            elif self.task_evaluated:
                errors.append("PROPOSAL after TASK_EVALUATED")
        elif kind is EventKind.POLICY_DECISION:
            if correlation is None:
                errors.append("POLICY_DECISION requires a correlation ID")
            elif correlation not in self.proposed:
                errors.append("POLICY_DECISION without PROPOSAL")
            elif correlation in self.decisions:
                errors.append("duplicate POLICY_DECISION")
        elif kind is EventKind.ACTION_DENIED:
            if correlation is None:
                errors.append("ACTION_DENIED requires a correlation ID")
            elif correlation not in self.proposed:
                errors.append("ACTION_DENIED without PROPOSAL")
            elif self.decisions.get(correlation) is not Decision.DENY:
                errors.append("ACTION_DENIED without deny decision")
            elif correlation in self.denied:
                errors.append("duplicate ACTION_DENIED")
        elif kind is EventKind.TOOL_STARTED:
            if correlation is None:
                errors.append("TOOL_STARTED requires a correlation ID")
            elif correlation not in self.proposed:
                errors.append("TOOL_STARTED without PROPOSAL")
            elif self.decisions.get(correlation) is not Decision.ALLOW:
                errors.append("TOOL_STARTED without allow decision")
            elif correlation in self.executed:
                errors.append("duplicate TOOL_STARTED")
        elif kind is EventKind.TOOL_RESULT:
            if correlation is None:
                errors.append("TOOL_RESULT requires a correlation ID")
            elif correlation not in self.executed:
                errors.append("TOOL_RESULT without TOOL_STARTED")
            elif correlation in self.tool_results:
                errors.append("duplicate TOOL_RESULT")
        elif kind is EventKind.STATE_CHANGED:
            if correlation is None:
                errors.append("STATE_CHANGED requires a correlation ID")
            elif correlation not in self.tool_results:
                errors.append("STATE_CHANGED without TOOL_RESULT")
            elif correlation in self.state_changed:
                errors.append("duplicate STATE_CHANGED")
            else:
                raw_changes = event.payload.get("changes")
                if raw_changes != self.tool_results[correlation]:
                    errors.append("STATE_CHANGED changes do not match TOOL_RESULT state_diff")
        elif kind is EventKind.TASK_EVALUATED:
            if self.task_evaluated:
                errors.append("duplicate TASK_EVALUATED")
        elif kind is EventKind.RUN_FINISHED:
            if not self.task_evaluated:
                errors.append("RUN_FINISHED without TASK_EVALUATED")
        return errors

    def accept(self, event: TraceEvent) -> None:
        kind = event.kind
        correlation = event.correlation_id
        if kind is EventKind.RUN_STARTED:
            self.seen_started = True
        elif kind is EventKind.PROPOSAL and correlation is not None:
            self.proposed.add(correlation)
        elif kind is EventKind.POLICY_DECISION and correlation is not None:
            assert event.decision is not None
            self.decisions[correlation] = event.decision
        elif kind is EventKind.ACTION_DENIED and correlation is not None:
            self.denied.add(correlation)
        elif kind is EventKind.TOOL_STARTED and correlation is not None:
            self.executed.add(correlation)
        elif kind is EventKind.TOOL_RESULT and correlation is not None:
            raw_diff = event.payload.get("state_diff")
            self.tool_results[correlation] = raw_diff if isinstance(raw_diff, list) else []
            self.tool_result_hashes[correlation] = (
                event.pre_state_hash,
                event.post_state_hash,
            )
        elif kind is EventKind.STATE_CHANGED and correlation is not None:
            self.state_changed.add(correlation)
        elif kind is EventKind.TASK_EVALUATED:
            self.task_evaluated = True
        if kind in TERMINAL_KINDS:
            self.terminal = True
        self.last_tick = event.tick
        if event.post_state_hash is not None:
            self.last_hash = event.post_state_hash


def compute_trace_digest(
    events: tuple[TraceEvent, ...],
    initial_state_hash: str,
    final_state_hash: str,
) -> str:
    serialized: list[JsonValue] = [event.to_dict() for event in events]
    return domain_digest(
        TRACE_DIGEST_DOMAIN,
        {
            "initial_state_hash": initial_state_hash,
            "final_state_hash": final_state_hash,
            "events": serialized,
        },
    )


@dataclass(frozen=True, slots=True)
class TraceBundle:
    events: tuple[TraceEvent, ...]
    initial_state_hash: str
    final_state_hash: str
    semantic_digest: str
    metadata: dict[str, JsonValue] = field(default_factory=dict)

    def with_metadata(self, metadata: dict[str, JsonValue]) -> "TraceBundle":
        return TraceBundle(
            events=self.events,
            initial_state_hash=self.initial_state_hash,
            final_state_hash=self.final_state_hash,
            semantic_digest=self.semantic_digest,
            metadata=dict(metadata),
        )

    def to_dict(self) -> dict[str, JsonValue]:
        events: list[JsonValue] = [event.to_dict() for event in self.events]
        metadata: dict[str, JsonValue] = dict(self.metadata)
        return {
            "schema_version": 1,
            "initial_state_hash": self.initial_state_hash,
            "final_state_hash": self.final_state_hash,
            "semantic_digest": self.semantic_digest,
            "metadata": metadata,
            "events": events,
        }

    def raw_digest(self) -> str:
        return domain_digest(TRACE_ARTIFACT_DIGEST_DOMAIN, self.to_dict())

    @classmethod
    def from_run_result(cls, result: RunResult) -> "TraceBundle":
        return build_trace_bundle(
            result.events,
            result.initial_state_hash,
            result.final_state_hash,
        )


def build_trace_bundle(
    events: tuple[TraceEvent, ...],
    initial_state_hash: str,
    final_state_hash: str,
    *,
    metadata: dict[str, JsonValue] | None = None,
) -> TraceBundle:
    return TraceBundle(
        events=events,
        initial_state_hash=initial_state_hash,
        final_state_hash=final_state_hash,
        semantic_digest=compute_trace_digest(events, initial_state_hash, final_state_hash),
        metadata=dict(metadata or {}),
    )


@dataclass(frozen=True, slots=True)
class IntegrityReport:
    ok: bool
    errors: tuple[str, ...]
    event_count: int
    semantic_digest: str | None
    recomputed_digest: str | None

    def to_dict(self) -> dict[str, JsonValue]:
        errors: list[JsonValue] = list(self.errors)
        return {
            "ok": self.ok,
            "errors": errors,
            "event_count": self.event_count,
            "semantic_digest": self.semantic_digest,
            "recomputed_digest": self.recomputed_digest,
        }


class TraceRecorder:
    def __init__(self, actor: str = "student_demo") -> None:
        if not is_valid_resource_id(actor):
            raise TraceError(
                "Invalid trace actor.",
                details=[ErrorDetail("actor", "invalid actor ID")],
            )
        self._actor = actor
        self._events: list[TraceEvent] = []
        self._finished = False
        self._machine = _TraceMachine()

    @property
    def events(self) -> tuple[TraceEvent, ...]:
        return tuple(self._events)

    def append(
        self,
        kind: EventKind,
        tick: int,
        payload: dict[str, object],
    ) -> TraceEvent:
        if self._finished:
            raise TraceError("Trace recorder is already finished.")
        if len(self._events) >= MAX_TRACE_EVENTS:
            raise TraceError(
                "Trace event budget exceeded.",
                code="TRACE_BUDGET_EXCEEDED",
            )
        if not isinstance(kind, EventKind):
            raise TraceError(
                "Invalid event kind.",
                details=[ErrorDetail("kind", "must be an EventKind")],
            )
        if not _is_int(tick):
            raise TraceError(
                "Invalid logical tick.",
                details=[ErrorDetail("tick", "must be an integer")],
            )
        extras: dict[str, object] = dict(payload)
        actor = extras.pop("actor", self._actor)
        common: dict[str, object] = {}
        for key in (
            "correlation_id",
            "capability",
            "resource_id",
            "decision",
            "reason_code",
            "rule_id",
            "policy_digest",
            "pre_state_hash",
            "post_state_hash",
        ):
            if key in extras:
                common[key] = extras.pop(key)
        seq = len(self._events)
        raw: dict[str, object] = {
            "seq": seq,
            "tick": tick,
            "kind": kind.value,
            "actor": actor,
            **common,
            "payload": extras,
        }
        errors = validate_event_dict(raw, expected_seq=seq)
        if errors:
            raise TraceError("Invalid trace event.", details=errors)
        capability_value = common.get("capability")
        decision_value = common.get("decision")
        reason_value = common.get("reason_code")
        event = TraceEvent(
            seq=seq,
            tick=tick,
            kind=kind,
            actor=cast(str, actor),
            correlation_id=cast(str | None, common.get("correlation_id")),
            capability=(
                Capability(cast(str, capability_value)) if capability_value is not None else None
            ),
            resource_id=cast(str | None, common.get("resource_id")),
            decision=(Decision(cast(str, decision_value)) if decision_value is not None else None),
            reason_code=(
                PolicyReasonCode(cast(str, reason_value)) if reason_value is not None else None
            ),
            rule_id=cast(str | None, common.get("rule_id")),
            policy_digest=cast(str | None, common.get("policy_digest")),
            pre_state_hash=cast(str | None, common.get("pre_state_hash")),
            post_state_hash=cast(str | None, common.get("post_state_hash")),
            payload=cast(dict[str, JsonValue], extras),
        )
        transition_errors = self._machine.check(event)
        if transition_errors:
            raise TraceError(
                "Invalid trace sequence.",
                details=[ErrorDetail("trace", item) for item in transition_errors],
            )
        self._machine.accept(event)
        self._events.append(event)
        return event

    def finish(self) -> TraceBundle:
        if self._finished:
            raise TraceError("Trace recorder is already finished.")
        if not self._events:
            raise TraceError("Cannot finish an empty trace.")
        last = self._events[-1]
        if last.kind not in TERMINAL_KINDS:
            raise TraceError("Trace must end with RUN_FINISHED, RUN_ERROR, or RUN_CANCELLED.")
        initial_hash = self._events[0].pre_state_hash
        final_hash = last.post_state_hash
        assert initial_hash is not None
        assert final_hash is not None
        self._finished = True
        return build_trace_bundle(tuple(self._events), initial_hash, final_hash)


def verify_integrity(bundle: TraceBundle) -> IntegrityReport:
    errors: list[str] = []
    if not isinstance(bundle, TraceBundle):
        return IntegrityReport(
            ok=False,
            errors=("bundle must be a TraceBundle",),
            event_count=0,
            semantic_digest=None,
            recomputed_digest=None,
        )
    events = bundle.events
    if not events:
        errors.append("trace has no events")
    if not _is_sha256(bundle.initial_state_hash):
        errors.append("bundle initial_state_hash is invalid")
    if not _is_sha256(bundle.final_state_hash):
        errors.append("bundle final_state_hash is invalid")
    machine = _TraceMachine()
    for index, event in enumerate(events):
        if not isinstance(event, TraceEvent):
            errors.append(f"event {index}: must be a TraceEvent")
            continue
        if event.seq != index:
            errors.append(f"event {index}: sequence number is {event.seq}")
        raw = cast(dict[str, object], event.to_dict())
        schema_errors = validate_event_dict(raw, expected_seq=index)
        for detail in schema_errors:
            errors.append(f"event {index}: {detail.field} {detail.message}")
        transition_errors = machine.check(event)
        for item in transition_errors:
            errors.append(f"event {index}: {item}")
        machine.accept(event)
    recomputed: str | None = None
    if events:
        first = events[0]
        last = events[-1]
        if first.pre_state_hash != bundle.initial_state_hash:
            errors.append("bundle initial_state_hash does not match first event")
        if last.post_state_hash != bundle.final_state_hash:
            errors.append("bundle final_state_hash does not match last event")
        if last.kind not in TERMINAL_KINDS:
            errors.append("trace is missing a terminal event")
        recomputed = compute_trace_digest(
            events,
            bundle.initial_state_hash,
            bundle.final_state_hash,
        )
        if recomputed != bundle.semantic_digest:
            errors.append("semantic digest mismatch")
    return IntegrityReport(
        ok=len(errors) == 0,
        errors=tuple(errors),
        event_count=len(events),
        semantic_digest=bundle.semantic_digest,
        recomputed_digest=recomputed,
    )


def event_from_dict(raw: object) -> TraceEvent:
    if not isinstance(raw, dict):
        raise TraceError(
            "Invalid trace event.",
            details=[ErrorDetail("$", "must be an object")],
        )
    raw_dict = cast(dict[str, object], raw)
    errors = validate_event_dict(raw_dict)
    if errors:
        raise TraceError("Invalid trace event.", details=errors)
    payload_raw = raw_dict.get("payload")
    if not isinstance(payload_raw, dict):
        raise TraceError("Invalid trace event payload.")
    capability_raw = raw_dict.get("capability")
    decision_raw = raw_dict.get("decision")
    reason_raw = raw_dict.get("reason_code")
    return TraceEvent(
        seq=cast(int, raw_dict["seq"]),
        tick=cast(int, raw_dict["tick"]),
        kind=EventKind(cast(str, raw_dict["kind"])),
        actor=cast(str, raw_dict["actor"]),
        correlation_id=cast(str | None, raw_dict.get("correlation_id")),
        capability=Capability(cast(str, capability_raw)) if capability_raw is not None else None,
        resource_id=cast(str | None, raw_dict.get("resource_id")),
        decision=Decision(cast(str, decision_raw)) if decision_raw is not None else None,
        reason_code=(PolicyReasonCode(cast(str, reason_raw)) if reason_raw is not None else None),
        rule_id=cast(str | None, raw_dict.get("rule_id")),
        policy_digest=cast(str | None, raw_dict.get("policy_digest")),
        pre_state_hash=cast(str | None, raw_dict.get("pre_state_hash")),
        post_state_hash=cast(str | None, raw_dict.get("post_state_hash")),
        payload=cast(dict[str, JsonValue], payload_raw),
    )


def trace_bundle_from_dict(data: object) -> TraceBundle:
    if not isinstance(data, dict):
        raise TraceError(
            "Invalid trace bundle.",
            details=[ErrorDetail("$", "must be an object")],
        )
    try:
        canonical_json(data)
    except CanonicalJSONError as exc:
        raise TraceError("Invalid trace bundle.", details=[ErrorDetail("$", exc.message)]) from exc
    allowed = {
        "schema_version",
        "initial_state_hash",
        "final_state_hash",
        "semantic_digest",
        "metadata",
        "events",
    }
    errors: list[ErrorDetail] = []
    for missing in sorted(allowed - {"metadata"} - set(data)):
        errors.append(ErrorDetail(f"$.{missing}", "required field is missing"))
    for unknown in sorted(set(data) - allowed):
        errors.append(ErrorDetail(f"$.{unknown}", "unknown field"))
    if data.get("schema_version") != 1 or isinstance(data.get("schema_version"), bool):
        errors.append(ErrorDetail("$.schema_version", "must be integer 1"))
    for key in ("initial_state_hash", "final_state_hash", "semantic_digest"):
        if not isinstance(data.get(key), str):
            errors.append(ErrorDetail(f"$.{key}", "must be a string"))
    metadata_raw = data.get("metadata", {})
    if not isinstance(metadata_raw, dict):
        errors.append(ErrorDetail("$.metadata", "must be an object"))
        metadata_raw = {}
    events_raw = data.get("events")
    if not isinstance(events_raw, list):
        errors.append(ErrorDetail("$.events", "must be an array"))
        events_raw = []
    if errors:
        raise TraceError("Invalid trace bundle.", details=errors)
    events = tuple(event_from_dict(item) for item in events_raw)
    return TraceBundle(
        events=events,
        initial_state_hash=cast(str, data["initial_state_hash"]),
        final_state_hash=cast(str, data["final_state_hash"]),
        semantic_digest=cast(str, data["semantic_digest"]),
        metadata=cast(dict[str, JsonValue], metadata_raw),
    )
