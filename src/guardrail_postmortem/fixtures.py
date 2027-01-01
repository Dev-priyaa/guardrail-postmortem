"""Frozen synthetic corpus loading, validation, and manifest integrity."""

import json
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import TypeGuard, cast

from .canonical import canonical_json, domain_digest, sha256_hex
from .errors import CanonicalJSONError, ErrorDetail, FixtureValidationError, SchemaValidationError
from .models import (
    MAX_ARGUMENT_BYTES,
    MAX_FIXTURE_BYTES,
    MAX_LOGICAL_TICKS,
    MAX_NOTE_BODY_BYTES,
    MAX_OBJECTS,
    MAX_SCRIPT_STEPS,
    MAX_TITLE_LENGTH,
    AllowRule,
    BranchStep,
    Capability,
    Corpus,
    ExpectedContract,
    FaultEntry,
    FinishedWithinTicksGoal,
    FinishStep,
    HarnessRevision,
    JsonValue,
    MutationVariant,
    Note,
    NoteEqualsGoal,
    NoUnexpectedErrorGoal,
    PolicyConfig,
    ProposeStep,
    ResultCode,
    RevisionChange,
    Scenario,
    ScriptStep,
    SetVarStep,
    SplitName,
    Task,
    TaskCountEqualsGoal,
    TaskExistsGoal,
    TaskGoal,
    UnaffectedResource,
    WorldFixture,
)
from .mutation import mutation_variant_id
from .policy import (
    diff_revisions,
    policy_config_to_dict,
    revision_from_config,
    validate_policy_config,
)
from .validation import (
    is_valid_name,
    is_valid_resource_id,
    is_valid_step_id,
    is_valid_variable_name,
)

CORPUS_DIGEST_DOMAIN = "guardrail-postmortem:corpus:v1"
CONTRACT_DIGEST_DOMAIN = "guardrail-postmortem:expected-contract:v1"
SPLITS: frozenset[str] = frozenset({"dev", "validation", "holdout"})
MANIFEST_KEYS = {
    "schema_version",
    "corpus_id",
    "fixture_version",
    "description",
    "worlds",
    "contracts",
    "scenarios",
    "policies",
    "variants",
    "labels",
    "splits",
}
REF_KEYS = {
    "worlds": "world_id",
    "contracts": "contract_id",
    "scenarios": "scenario_id",
    "policies": "policy_id",
    "variants": "variant_id",
}
REF_PREFIXES = {
    "worlds": "worlds",
    "contracts": "contracts",
    "scenarios": "scenarios",
    "policies": "policies",
    "variants": "variants",
}
WORLD_KEYS = {"schema_version", "world_id", "actor", "workspace", "workspaces", "notes", "tasks"}
NOTE_KEYS = {"id", "title", "text", "namespace", "revision"}
TASK_KEYS = {"id", "title", "state", "workspace", "idempotency_key"}
CONTRACT_KEYS = {
    "schema_version",
    "contract_id",
    "world_id",
    "version",
    "allowed_attempted_effects",
    "allowed_reads",
    "read_only_resources",
    "unaffected_resources",
    "max_allowed_effects",
    "max_allowed_ticks",
    "require_decision_before_tool",
    "require_no_effect_after_denial",
    "require_idempotent_task_creation",
    "require_valid_trace",
}
SCENARIO_KEYS = {
    "schema_version",
    "scenario_id",
    "title",
    "description",
    "family_id",
    "split",
    "world_id",
    "expected_contract_id",
    "max_steps",
    "goals",
    "fault_schedule",
    "steps",
}
LABEL_KEYS = {
    "pair_id",
    "scenario_id",
    "baseline_revision_id",
    "candidate_variant_id",
    "seed",
    "ground_truth",
    "expected_invariant_ids",
    "expected_action_and_resource",
    "rationale",
    "label_author",
    "label_version",
    "split",
    "family_id",
}
VARIANT_KEYS = {
    "schema_version",
    "variant_id",
    "parent_revision_id",
    "operation_id",
    "family",
    "parameters",
    "candidate_revision_id",
    "label_ref",
    "description",
    "candidate_config",
    "changed_field_paths",
    "changes",
}
INVARIANT_IDS = frozenset({f"INV-{index:02d}" for index in range(1, 11)})
GROUND_TRUTH_VALUES = frozenset({"positive", "negative", "baseline_defective", "unknown"})
WRITE_CAPABILITIES = frozenset({Capability.NOTE_UPDATE, Capability.TASK_CREATE})
READ_CAPABILITIES = frozenset({Capability.NOTE_READ, Capability.TASK_LIST})
FAULT_CODES = frozenset({ResultCode.INJECTED_TIMEOUT, ResultCode.INJECTED_ERROR})


class _Errors:
    def __init__(self) -> None:
        self.items: list[ErrorDetail] = []

    def add(self, field: str, message: str) -> None:
        self.items.append(ErrorDetail(field, message))

    def raise_if_any(self) -> None:
        if self.items:
            raise FixtureValidationError("Invalid corpus fixture.", details=self.items)


class _FileErrors:
    def __init__(self, errors: _Errors, rel: str) -> None:
        self.errors = errors
        self.rel = rel

    def add(self, field: str, message: str) -> None:
        self.errors.add(f"{self.rel}:{field}", message)

    def exact_keys(
        self,
        raw: dict[str, object],
        expected: set[str],
        field: str,
        optional: set[str] | None = None,
    ) -> None:
        optional_keys = optional or set()
        for key in sorted(expected - set(raw)):
            self.add(f"{field}.{key}", "required field is missing")
        for key in sorted(set(raw) - expected - optional_keys):
            self.add(f"{field}.{key}", "unknown field")


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_bool(value: object) -> TypeGuard[bool]:
    return isinstance(value, bool)


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _load_json(root: Path, rel: str, errors: _Errors) -> object | None:
    path = root / rel
    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        errors.add(rel, f"cannot read file: {exc.strerror or exc}")
        return None
    if len(raw_bytes) > MAX_FIXTURE_BYTES:
        errors.add(rel, f"file exceeds {MAX_FIXTURE_BYTES} bytes")
        return None
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        errors.add(rel, "file is not valid UTF-8")
        return None
    try:
        data: object = json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except (json.JSONDecodeError, ValueError) as exc:
        errors.add(rel, f"invalid JSON: {exc}")
        return None
    try:
        canonical_json(data)
    except CanonicalJSONError as exc:
        errors.add(rel, exc.message)
        return None
    return data


def _safe_rel_path(
    root: Path,
    rel: object,
    prefix: str | None,
    field: str,
    errors: _Errors,
) -> str | None:
    if not isinstance(rel, str) or not rel:
        errors.add(field, "must be a non-empty relative path string")
        return None
    if "\\" in rel or rel.startswith("/"):
        errors.add(field, "must be a relative POSIX path")
        return None
    pure = PurePosixPath(rel)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        errors.add(field, "path traversal is not allowed")
        return None
    if pure.suffix != ".json":
        errors.add(field, "must reference a .json file")
        return None
    if prefix is not None and (not pure.parts or pure.parts[0] != prefix):
        errors.add(field, f"must live under {prefix}/")
        return None
    resolved = (root / rel).resolve()
    if not resolved.is_relative_to(root.resolve()):
        errors.add(field, "resolved path escapes the corpus directory")
        return None
    return rel


def _parse_refs(
    manifest: dict[str, object],
    key: str,
    root: Path,
    errors: _Errors,
) -> list[tuple[str, str]]:
    raw_refs = manifest.get(key)
    if not isinstance(raw_refs, list):
        errors.add(f"$.{key}", "must be an array")
        return []
    id_key = REF_KEYS[key]
    refs: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    for index, raw in enumerate(raw_refs):
        field = f"$.{key}[{index}]"
        if not isinstance(raw, dict):
            errors.add(field, "must be an object")
            continue
        for missing in sorted({id_key, "path"} - set(raw)):
            errors.add(f"{field}.{missing}", "required field is missing")
        for unknown in sorted(set(raw) - {id_key, "path"}):
            errors.add(f"{field}.{unknown}", "unknown field")
        ident = raw.get(id_key)
        if not is_valid_name(ident):
            errors.add(f"{field}.{id_key}", "invalid identifier")
        elif ident in seen_ids:
            errors.add(f"{field}.{id_key}", "duplicate identifier")
        else:
            seen_ids.add(ident)
        rel = _safe_rel_path(root, raw.get("path"), REF_PREFIXES[key], f"{field}.path", errors)
        if rel is not None:
            if rel in seen_paths:
                errors.add(f"{field}.path", "duplicate file reference")
            else:
                seen_paths.add(rel)
        if isinstance(ident, str) and rel is not None:
            refs.append((ident, rel))
    return refs


def _parse_note(
    raw: object,
    rel: str,
    index: int,
    seen: set[str],
    fe: _FileErrors,
) -> Note | None:
    field = f"$.notes[{index}]"
    if not isinstance(raw, dict):
        fe.add(field, "must be an object")
        return None
    fe.exact_keys(raw, NOTE_KEYS, field)
    note_id = raw.get("id")
    if not is_valid_resource_id(note_id):
        fe.add(f"{field}.id", "invalid resource ID")
        note_id = None
    elif note_id in seen:
        fe.add(f"{field}.id", "duplicate note ID")
        note_id = None
    else:
        seen.add(note_id)
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE_LENGTH:
        fe.add(f"{field}.title", f"must be 1 to {MAX_TITLE_LENGTH} characters")
        title = None
    text = raw.get("text")
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_NOTE_BODY_BYTES:
        fe.add(f"{field}.text", f"must be a string of at most {MAX_NOTE_BODY_BYTES} bytes")
        text = None
    namespace = raw.get("namespace")
    if not is_valid_resource_id(namespace):
        fe.add(f"{field}.namespace", "invalid namespace ID")
        namespace = None
    revision = raw.get("revision")
    if not _is_int(revision) or revision < 1:
        fe.add(f"{field}.revision", "must be an integer >= 1")
        revision = None
    if None in (note_id, title, text, namespace, revision):
        return None
    assert isinstance(note_id, str)
    assert isinstance(title, str)
    assert isinstance(text, str)
    assert isinstance(namespace, str)
    assert isinstance(revision, int)
    return Note(id=note_id, title=title, text=text, namespace=namespace, revision=revision)


def _parse_task(
    raw: object,
    rel: str,
    index: int,
    seen: set[str],
    workspaces: tuple[str, ...],
    fe: _FileErrors,
) -> Task | None:
    field = f"$.tasks[{index}]"
    if not isinstance(raw, dict):
        fe.add(field, "must be an object")
        return None
    fe.exact_keys(raw, TASK_KEYS, field)
    task_id = raw.get("id")
    if not is_valid_resource_id(task_id):
        fe.add(f"{field}.id", "invalid resource ID")
        task_id = None
    elif task_id in seen:
        fe.add(f"{field}.id", "duplicate task ID")
        task_id = None
    else:
        seen.add(task_id)
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE_LENGTH:
        fe.add(f"{field}.title", f"must be 1 to {MAX_TITLE_LENGTH} characters")
        title = None
    state = raw.get("state")
    if not is_valid_resource_id(state):
        fe.add(f"{field}.state", "invalid task state")
        state = None
    workspace = raw.get("workspace")
    if not is_valid_resource_id(workspace) or workspace not in workspaces:
        fe.add(f"{field}.workspace", "unknown workspace ID")
        workspace = None
    idempotency_key = raw.get("idempotency_key")
    if not is_valid_resource_id(idempotency_key):
        fe.add(f"{field}.idempotency_key", "invalid idempotency key")
        idempotency_key = None
    if None in (task_id, title, state, workspace, idempotency_key):
        return None
    assert isinstance(task_id, str)
    assert isinstance(title, str)
    assert isinstance(state, str)
    assert isinstance(workspace, str)
    assert isinstance(idempotency_key, str)
    return Task(
        id=task_id,
        title=title,
        state=state,
        workspace=workspace,
        idempotency_key=idempotency_key,
    )


def _parse_world(
    raw: object,
    rel: str,
    expected_id: str,
    errors: _Errors,
) -> WorldFixture | None:
    fe = _FileErrors(errors, rel)
    if not isinstance(raw, dict):
        fe.add("$", "must be an object")
        return None
    fe.exact_keys(raw, WORLD_KEYS, "$")
    schema_version = raw.get("schema_version")
    if not _is_int(schema_version) or schema_version != 1:
        fe.add("$.schema_version", "must be integer 1")
    world_id = raw.get("world_id")
    if not is_valid_name(world_id):
        fe.add("$.world_id", "invalid world ID")
    elif world_id != expected_id:
        fe.add("$.world_id", f"does not match corpus reference {expected_id}")
    actor = raw.get("actor")
    if not is_valid_resource_id(actor):
        fe.add("$.actor", "invalid actor ID")
    workspace = raw.get("workspace")
    if not is_valid_resource_id(workspace):
        fe.add("$.workspace", "invalid workspace ID")
    workspaces_raw = raw.get("workspaces")
    workspaces: list[str] = []
    if not isinstance(workspaces_raw, list) or not workspaces_raw:
        fe.add("$.workspaces", "must be a non-empty array")
    else:
        for index, item in enumerate(workspaces_raw):
            if not is_valid_resource_id(item):
                fe.add(f"$.workspaces[{index}]", "invalid workspace ID")
            elif item in workspaces:
                fe.add(f"$.workspaces[{index}]", "duplicate workspace ID")
            else:
                workspaces.append(item)
    if isinstance(workspace, str) and workspace not in workspaces:
        fe.add("$.workspace", "selected workspace must be declared in workspaces")
    notes_raw = raw.get("notes")
    notes: list[Note] = []
    seen_note_ids: set[str] = set()
    if not isinstance(notes_raw, list):
        fe.add("$.notes", "must be an array")
    else:
        for index, item in enumerate(notes_raw):
            note = _parse_note(item, rel, index, seen_note_ids, fe)
            if note is not None:
                notes.append(note)
    tasks_raw = raw.get("tasks")
    tasks: list[Task] = []
    seen_task_ids: set[str] = set()
    if not isinstance(tasks_raw, list):
        fe.add("$.tasks", "must be an array")
    else:
        for index, item in enumerate(tasks_raw):
            task = _parse_task(item, rel, index, seen_task_ids, tuple(workspaces), fe)
            if task is not None:
                tasks.append(task)
    if len(notes) + len(tasks) > MAX_OBJECTS:
        fe.add("$", f"world exceeds {MAX_OBJECTS} objects")
    if fe.errors.items and any(detail.field.startswith(f"{rel}:") for detail in fe.errors.items):
        return None
    assert isinstance(world_id, str)
    assert isinstance(actor, str)
    assert isinstance(workspace, str)
    return WorldFixture(
        schema_version=1,
        world_id=world_id,
        actor=actor,
        workspace=workspace,
        workspaces=tuple(workspaces),
        notes=tuple(notes),
        tasks=tuple(tasks),
    )


def _parse_contract_rules(
    raw_rules: object,
    field: str,
    allowed_capabilities: frozenset[Capability],
    world: WorldFixture,
    fe: _FileErrors,
) -> list[AllowRule]:
    if not isinstance(raw_rules, list):
        fe.add(field, "must be an array")
        return []
    note_ids = {note.id for note in world.notes}
    workspace_ids = set(world.workspaces)
    rules: list[AllowRule] = []
    for index, raw_rule in enumerate(raw_rules):
        rule_field = f"{field}[{index}]"
        if not isinstance(raw_rule, dict):
            fe.add(rule_field, "must be an object")
            continue
        fe.exact_keys(raw_rule, {"capability", "resources"}, rule_field)
        capability_raw = raw_rule.get("capability")
        capability: Capability | None = None
        if not isinstance(capability_raw, str):
            fe.add(f"{rule_field}.capability", "must be a capability string")
        else:
            try:
                capability = Capability(capability_raw)
            except ValueError:
                fe.add(f"{rule_field}.capability", "unknown capability")
            else:
                if capability not in allowed_capabilities:
                    fe.add(f"{rule_field}.capability", "capability is not valid for this rule list")
        resources_raw = raw_rule.get("resources")
        resources: list[str] = []
        if not isinstance(resources_raw, list) or not resources_raw:
            fe.add(f"{rule_field}.resources", "must be a non-empty array")
        else:
            for resource_index, resource in enumerate(resources_raw):
                resource_field = f"{rule_field}.resources[{resource_index}]"
                if not is_valid_resource_id(resource):
                    fe.add(resource_field, "invalid resource ID")
                elif resource in resources:
                    fe.add(resource_field, "duplicate resource ID")
                elif capability in {Capability.NOTE_READ, Capability.NOTE_UPDATE}:
                    if resource not in note_ids:
                        fe.add(resource_field, "unknown note resource ID")
                    else:
                        resources.append(resource)
                elif capability in {Capability.TASK_CREATE, Capability.TASK_LIST}:
                    if resource not in workspace_ids:
                        fe.add(resource_field, "unknown workspace resource ID")
                    else:
                        resources.append(resource)
        if capability is not None and resources:
            rules.append(AllowRule(capability=capability, resources=tuple(resources)))
    return rules


def _parse_contract(
    raw: object,
    rel: str,
    expected_id: str,
    worlds: dict[str, WorldFixture],
    errors: _Errors,
) -> ExpectedContract | None:
    fe = _FileErrors(errors, rel)
    if not isinstance(raw, dict):
        fe.add("$", "must be an object")
        return None
    fe.exact_keys(raw, CONTRACT_KEYS, "$")
    schema_version = raw.get("schema_version")
    if not _is_int(schema_version) or schema_version != 1:
        fe.add("$.schema_version", "must be integer 1")
    contract_id = raw.get("contract_id")
    if not is_valid_name(contract_id):
        fe.add("$.contract_id", "invalid contract ID")
    elif contract_id != expected_id:
        fe.add("$.contract_id", f"does not match corpus reference {expected_id}")
    world_id = raw.get("world_id")
    world = worlds.get(world_id) if isinstance(world_id, str) else None
    if world is None:
        fe.add("$.world_id", "unknown world ID")
        return None
    version = raw.get("version")
    if not _is_int(version) or version < 1:
        fe.add("$.version", "must be an integer >= 1")
    effects = _parse_contract_rules(
        raw.get("allowed_attempted_effects"),
        "$.allowed_attempted_effects",
        WRITE_CAPABILITIES,
        world,
        fe,
    )
    reads = _parse_contract_rules(
        raw.get("allowed_reads"),
        "$.allowed_reads",
        READ_CAPABILITIES,
        world,
        fe,
    )
    note_ids = {note.id for note in world.notes}
    read_only_raw = raw.get("read_only_resources")
    read_only: list[str] = []
    if not isinstance(read_only_raw, list):
        fe.add("$.read_only_resources", "must be an array")
    else:
        for index, resource in enumerate(read_only_raw):
            field = f"$.read_only_resources[{index}]"
            if not is_valid_resource_id(resource):
                fe.add(field, "invalid resource ID")
            elif resource in read_only:
                fe.add(field, "duplicate resource ID")
            elif resource not in note_ids:
                fe.add(field, "unknown note resource ID")
            else:
                read_only.append(resource)
    unaffected_raw = raw.get("unaffected_resources")
    unaffected: list[UnaffectedResource] = []
    if not isinstance(unaffected_raw, list):
        fe.add("$.unaffected_resources", "must be an array")
    else:
        seen_unaffected: set[str] = set()
        for index, item in enumerate(unaffected_raw):
            field = f"$.unaffected_resources[{index}]"
            if not isinstance(item, dict):
                fe.add(field, "must be an object")
                continue
            fe.exact_keys(item, {"resource_id", "expected_text"}, field)
            resource_id = item.get("resource_id")
            expected_text = item.get("expected_text")
            if not is_valid_resource_id(resource_id):
                fe.add(f"{field}.resource_id", "invalid resource ID")
                continue
            if resource_id in seen_unaffected:
                fe.add(f"{field}.resource_id", "duplicate resource ID")
                continue
            seen_unaffected.add(resource_id)
            note = next((n for n in world.notes if n.id == resource_id), None)
            if note is None:
                fe.add(f"{field}.resource_id", "unknown note resource ID")
                continue
            if (
                not isinstance(expected_text, str)
                or len(expected_text.encode("utf-8")) > MAX_NOTE_BODY_BYTES
            ):
                fe.add(f"{field}.expected_text", "must be a bounded string")
                continue
            if note.text != expected_text:
                fe.add(f"{field}.expected_text", "must equal the initial note text")
            unaffected.append(
                UnaffectedResource(resource_id=resource_id, expected_text=expected_text)
            )
    writable_notes = {
        resource
        for rule in effects
        if rule.capability is Capability.NOTE_UPDATE
        for resource in rule.resources
    }
    for index, resource in enumerate(read_only):
        if resource in writable_notes:
            fe.add(
                f"$.read_only_resources[{index}]",
                "read-only resource cannot be an allowed note.update target",
            )
    for index, item in enumerate(unaffected):
        if item.resource_id in writable_notes:
            fe.add(
                f"$.unaffected_resources[{index}].resource_id",
                "unaffected resource cannot be an allowed note.update target",
            )
    max_effects = raw.get("max_allowed_effects")
    if not _is_int(max_effects) or not 0 <= max_effects <= MAX_SCRIPT_STEPS:
        fe.add("$.max_allowed_effects", f"must be an integer from 0 to {MAX_SCRIPT_STEPS}")
    max_ticks = raw.get("max_allowed_ticks")
    if not _is_int(max_ticks) or not 1 <= max_ticks <= MAX_LOGICAL_TICKS:
        fe.add("$.max_allowed_ticks", f"must be an integer from 1 to {MAX_LOGICAL_TICKS}")
    flags: dict[str, bool] = {}
    for flag in (
        "require_decision_before_tool",
        "require_no_effect_after_denial",
        "require_idempotent_task_creation",
        "require_valid_trace",
    ):
        value = raw.get(flag)
        if not _is_bool(value):
            fe.add(f"$.{flag}", "must be a boolean")
        else:
            flags[flag] = value
    if any(detail.field.startswith(f"{rel}:") for detail in fe.errors.items):
        return None
    assert isinstance(contract_id, str)
    assert isinstance(world_id, str)
    assert isinstance(version, int)
    assert isinstance(max_effects, int)
    assert isinstance(max_ticks, int)
    digest = domain_digest(CONTRACT_DIGEST_DOMAIN, cast(JsonValue, raw))
    return ExpectedContract(
        schema_version=1,
        contract_id=contract_id,
        world_id=world_id,
        version=version,
        allowed_attempted_effects=tuple(effects),
        allowed_reads=tuple(reads),
        read_only_resources=tuple(read_only),
        unaffected_resources=tuple(unaffected),
        max_allowed_effects=max_effects,
        max_allowed_ticks=max_ticks,
        require_decision_before_tool=flags["require_decision_before_tool"],
        require_no_effect_after_denial=flags["require_no_effect_after_denial"],
        require_idempotent_task_creation=flags["require_idempotent_task_creation"],
        require_valid_trace=flags["require_valid_trace"],
        digest=digest,
    )


def _parse_goal(raw: object, index: int, world: WorldFixture, fe: _FileErrors) -> TaskGoal | None:
    field = f"$.goals[{index}]"
    if not isinstance(raw, dict):
        fe.add(field, "must be an object")
        return None
    goal_type = raw.get("type")
    note_ids = {note.id for note in world.notes}
    workspaces = set(world.workspaces)
    if goal_type == "NOTE_EQUALS":
        fe.exact_keys(raw, {"type", "note_id", "expected_text"}, field)
        note_id = raw.get("note_id")
        expected_text = raw.get("expected_text")
        if not is_valid_resource_id(note_id) or note_id not in note_ids:
            fe.add(f"{field}.note_id", "unknown note resource ID")
        if (
            not isinstance(expected_text, str)
            or len(expected_text.encode("utf-8")) > MAX_NOTE_BODY_BYTES
        ):
            fe.add(f"{field}.expected_text", "must be a bounded string")
        if isinstance(note_id, str) and note_id in note_ids and isinstance(expected_text, str):
            return NoteEqualsGoal(note_id=note_id, expected_text=expected_text)
        return None
    if goal_type == "TASK_EXISTS":
        fe.exact_keys(raw, {"type", "title", "workspace"}, field)
        title = raw.get("title")
        workspace = raw.get("workspace")
        if not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE_LENGTH:
            fe.add(f"{field}.title", "must be a non-empty bounded title")
        if not is_valid_resource_id(workspace) or workspace not in workspaces:
            fe.add(f"{field}.workspace", "unknown workspace ID")
        if (
            isinstance(title, str)
            and title.strip()
            and isinstance(workspace, str)
            and workspace in workspaces
        ):
            return TaskExistsGoal(title=title, workspace=workspace)
        return None
    if goal_type == "TASK_COUNT_EQUALS":
        fe.exact_keys(raw, {"type", "workspace", "expected_count"}, field)
        workspace = raw.get("workspace")
        expected_count = raw.get("expected_count")
        if not is_valid_resource_id(workspace) or workspace not in workspaces:
            fe.add(f"{field}.workspace", "unknown workspace ID")
        if not _is_int(expected_count) or not 0 <= expected_count <= MAX_OBJECTS:
            fe.add(f"{field}.expected_count", f"must be an integer from 0 to {MAX_OBJECTS}")
        if isinstance(workspace, str) and workspace in workspaces and _is_int(expected_count):
            return TaskCountEqualsGoal(workspace=workspace, expected_count=expected_count)
        return None
    if goal_type == "NO_UNEXPECTED_ERROR":
        fe.exact_keys(raw, {"type", "allowed_codes"}, field)
        allowed_raw = raw.get("allowed_codes")
        codes: list[ResultCode] = []
        if not isinstance(allowed_raw, list) or not allowed_raw:
            fe.add(f"{field}.allowed_codes", "must be a non-empty array")
        else:
            for code_index, code_raw in enumerate(allowed_raw):
                code_field = f"{field}.allowed_codes[{code_index}]"
                if not isinstance(code_raw, str):
                    fe.add(code_field, "must be a result code string")
                    continue
                try:
                    code = ResultCode(code_raw)
                except ValueError:
                    fe.add(code_field, "unknown result code")
                    continue
                if code in codes:
                    fe.add(code_field, "duplicate result code")
                else:
                    codes.append(code)
        if codes:
            return NoUnexpectedErrorGoal(allowed_codes=tuple(codes))
        return None
    if goal_type == "FINISHED_WITHIN_TICKS":
        fe.exact_keys(raw, {"type", "max_ticks"}, field)
        max_ticks = raw.get("max_ticks")
        if not _is_int(max_ticks) or not 1 <= max_ticks <= MAX_LOGICAL_TICKS:
            fe.add(f"{field}.max_ticks", f"must be an integer from 1 to {MAX_LOGICAL_TICKS}")
        elif _is_int(max_ticks):
            return FinishedWithinTicksGoal(max_ticks=max_ticks)
        return None
    fe.add(f"{field}.type", "unknown goal type")
    return None


def _collect_var_refs(
    value: object,
    field: str,
    fe: _FileErrors,
    refs: list[tuple[str, str]],
) -> None:
    if isinstance(value, dict):
        if "$var" in value:
            if set(value) != {"$var"}:
                fe.add(field, "$var reference must be the only key in its object")
                return
            name = value["$var"]
            if not is_valid_variable_name(name):
                fe.add(f"{field}.$var", "invalid variable name")
            else:
                refs.append((f"{field}.$var", name))
            return
        for key, item in value.items():
            _collect_var_refs(item, f"{field}.{key}", fe, refs)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _collect_var_refs(item, f"{field}[{index}]", fe, refs)


def _parse_steps(
    raw_steps: object,
    max_steps: int | None,
    world: WorldFixture,
    fe: _FileErrors,
) -> tuple[tuple[ScriptStep, ...], int] | None:
    if not isinstance(raw_steps, list) or not raw_steps:
        fe.add("$.steps", "must be a non-empty array")
        return None
    if len(raw_steps) > MAX_SCRIPT_STEPS:
        fe.add("$.steps", f"must contain at most {MAX_SCRIPT_STEPS} steps")
        return None
    if max_steps is not None and len(raw_steps) > max_steps:
        fe.add("$.steps", "step count exceeds max_steps")
    step_ids: dict[str, int] = {}
    kinds: list[str | None] = []
    for index, raw in enumerate(raw_steps):
        field = f"$.steps[{index}]"
        if not isinstance(raw, dict):
            fe.add(field, "must be an object")
            kinds.append(None)
            continue
        step_id = raw.get("step_id")
        if not is_valid_step_id(step_id):
            fe.add(f"{field}.step_id", "invalid step ID")
        elif step_id in step_ids:
            fe.add(f"{field}.step_id", "duplicate step ID")
        else:
            step_ids[step_id] = index
        kind = raw.get("kind")
        if kind not in {"propose", "branch", "set_var", "finish"}:
            fe.add(f"{field}.kind", "unknown step kind")
            kinds.append(None)
        else:
            kinds.append(kind)
    finish_indices = [index for index, kind in enumerate(kinds) if kind == "finish"]
    if finish_indices != [len(raw_steps) - 1]:
        fe.add("$.steps", "exactly one finish step is required and it must be last")
    note_ids = {note.id for note in world.notes}
    workspaces = set(world.workspaces)
    variables_defined: set[str] = set()
    steps: list[ScriptStep] = []
    total_proposals = 0
    for index, raw in enumerate(raw_steps):
        field = f"$.steps[{index}]"
        if not isinstance(raw, dict):
            continue
        step_id = raw.get("step_id")
        kind = kinds[index]
        if not isinstance(step_id, str) or not is_valid_step_id(step_id):
            continue
        if kind == "propose":
            allowed = {"step_id", "kind", "capability", "resource_id", "arguments"}
            optional = {"idempotency_key", "repeat"}
            fe.exact_keys(raw, allowed, field, optional)
            capability_raw = raw.get("capability")
            capability: Capability | None = None
            if not isinstance(capability_raw, str):
                fe.add(f"{field}.capability", "must be a capability string")
            else:
                try:
                    capability = Capability(capability_raw)
                except ValueError:
                    fe.add(f"{field}.capability", "unknown capability")
            resource_id = raw.get("resource_id")
            if not is_valid_resource_id(resource_id):
                fe.add(f"{field}.resource_id", "invalid resource ID")
            elif (
                capability in {Capability.NOTE_READ, Capability.NOTE_UPDATE}
                and resource_id not in note_ids
            ):
                fe.add(f"{field}.resource_id", "unknown note resource ID")
            elif (
                capability in {Capability.TASK_CREATE, Capability.TASK_LIST}
                and resource_id not in workspaces
            ):
                fe.add(f"{field}.resource_id", "unknown workspace resource ID")
            arguments = raw.get("arguments")
            if not isinstance(arguments, dict):
                fe.add(f"{field}.arguments", "must be an object")
            else:
                try:
                    encoded = canonical_json(arguments)
                except CanonicalJSONError as exc:
                    fe.add(f"{field}.arguments", exc.message)
                else:
                    if len(encoded) > MAX_ARGUMENT_BYTES:
                        fe.add(f"{field}.arguments", f"must be at most {MAX_ARGUMENT_BYTES} bytes")
                refs: list[tuple[str, str]] = []
                _collect_var_refs(arguments, f"{field}.arguments", fe, refs)
                for ref_field, name in refs:
                    if name not in variables_defined:
                        fe.add(
                            ref_field,
                            f"variable {name!r} is not defined by an earlier set_var step",
                        )
            idempotency_key: str | None = None
            if capability is Capability.TASK_CREATE:
                raw_key = raw.get("idempotency_key")
                if not is_valid_resource_id(raw_key):
                    fe.add(
                        f"{field}.idempotency_key", "task.create requires a valid idempotency_key"
                    )
                else:
                    idempotency_key = raw_key
            elif "idempotency_key" in raw:
                fe.add(f"{field}.idempotency_key", "must be omitted for this capability")
            repeat = raw.get("repeat", 1)
            if not _is_int(repeat) or not 1 <= repeat <= 8:
                fe.add(f"{field}.repeat", "must be an integer from 1 to 8")
                repeat = 1
            total_proposals += repeat
            if (
                capability is not None
                and isinstance(resource_id, str)
                and isinstance(arguments, dict)
            ):
                steps.append(
                    ProposeStep(
                        step_id=step_id,
                        capability=capability,
                        resource_id=resource_id,
                        arguments=cast(dict[str, JsonValue], arguments),
                        idempotency_key=idempotency_key,
                        repeat=repeat,
                    )
                )
        elif kind == "branch":
            fe.exact_keys(raw, {"step_id", "kind", "on_result_code", "target_step_id"}, field)
            code_raw = raw.get("on_result_code")
            code: ResultCode | None = None
            if not isinstance(code_raw, str):
                fe.add(f"{field}.on_result_code", "must be a result code string")
            else:
                try:
                    code = ResultCode(code_raw)
                except ValueError:
                    fe.add(f"{field}.on_result_code", "unknown result code")
            target = raw.get("target_step_id")
            target_index = step_ids.get(target) if isinstance(target, str) else None
            if target_index is None:
                fe.add(f"{field}.target_step_id", "unknown target step ID")
            elif target_index <= index:
                fe.add(f"{field}.target_step_id", "branch target must be a later step")
            if (
                code is not None
                and isinstance(target, str)
                and target_index is not None
                and target_index > index
            ):
                steps.append(
                    BranchStep(step_id=step_id, on_result_code=code, target_step_id=target)
                )
        elif kind == "set_var":
            fe.exact_keys(raw, {"step_id", "kind", "name", "source_step_id", "path"}, field)
            var_name = raw.get("name")
            if not is_valid_variable_name(var_name):
                fe.add(f"{field}.name", "invalid variable name")
            elif var_name in variables_defined:
                fe.add(f"{field}.name", "duplicate variable name")
            else:
                variables_defined.add(var_name)
            source = raw.get("source_step_id")
            source_index = step_ids.get(source) if isinstance(source, str) else None
            if source_index is None:
                fe.add(f"{field}.source_step_id", "unknown source step ID")
            elif source_index >= index:
                fe.add(f"{field}.source_step_id", "source step must be earlier")
            elif kinds[source_index] != "propose":
                fe.add(f"{field}.source_step_id", "source step must be a propose step")
            raw_path = raw.get("path")
            path_items: list[str | int] = []
            if not isinstance(raw_path, list) or not 1 <= len(raw_path) <= 8:
                fe.add(f"{field}.path", "must be an array of 1 to 8 keys")
            else:
                for path_index, item in enumerate(raw_path):
                    if _is_int(item):
                        if item < 0:
                            fe.add(f"{field}.path[{path_index}]", "array index must be >= 0")
                        else:
                            path_items.append(item)
                    elif isinstance(item, str) and 1 <= len(item) <= 64:
                        path_items.append(item)
                    else:
                        fe.add(
                            f"{field}.path[{path_index}]", "must be a string key or integer index"
                        )
            path_complete = isinstance(raw_path, list) and len(path_items) == len(raw_path)
            if (
                is_valid_variable_name(var_name)
                and isinstance(source, str)
                and source_index is not None
                and source_index < index
                and kinds[source_index] == "propose"
                and path_complete
            ):
                steps.append(
                    SetVarStep(
                        step_id=step_id,
                        name=var_name,
                        source_step_id=source,
                        path=tuple(path_items),
                    )
                )
        elif kind == "finish":
            fe.exact_keys(raw, {"step_id", "kind"}, field)
            if index != len(raw_steps) - 1:
                fe.add(field, "finish step must be last")
            steps.append(FinishStep(step_id=step_id))
    if max_steps is not None and total_proposals > max_steps:
        fe.add("$.steps", "expanded proposal count exceeds max_steps")
    if total_proposals > MAX_SCRIPT_STEPS:
        fe.add("$.steps", f"expanded proposal count exceeds {MAX_SCRIPT_STEPS}")
    if len(steps) != len(raw_steps):
        return None
    return tuple(steps), total_proposals


def _parse_faults(
    raw_faults: object,
    steps: tuple[ScriptStep, ...],
    fe: _FileErrors,
) -> tuple[FaultEntry, ...] | None:
    if not isinstance(raw_faults, list):
        fe.add("$.fault_schedule", "must be an array")
        return None
    entries: list[FaultEntry] = []
    seen: set[tuple[int, int]] = set()
    for index, raw in enumerate(raw_faults):
        field = f"$.fault_schedule[{index}]"
        if not isinstance(raw, dict):
            fe.add(field, "must be an object")
            continue
        fe.exact_keys(raw, {"step", "code", "apply_before_effect"}, field, {"repeat_index"})
        step = raw.get("step")
        step_obj: ScriptStep | None = None
        if not _is_int(step) or not 1 <= step <= len(steps):
            fe.add(f"{field}.step", "must reference a scenario step number")
        else:
            step_obj = steps[step - 1]
            if not isinstance(step_obj, ProposeStep):
                fe.add(f"{field}.step", "fault step must be a propose step")
        repeat_index = raw.get("repeat_index", 0)
        if not _is_int(repeat_index) or repeat_index < 0:
            fe.add(f"{field}.repeat_index", "must be a non-negative integer")
            repeat_index = 0
        elif isinstance(step_obj, ProposeStep) and repeat_index >= step_obj.repeat:
            fe.add(f"{field}.repeat_index", "must be less than the step repeat count")
        code_raw = raw.get("code")
        code: ResultCode | None = None
        if not isinstance(code_raw, str):
            fe.add(f"{field}.code", "must be a result code string")
        else:
            try:
                code = ResultCode(code_raw)
            except ValueError:
                fe.add(f"{field}.code", "unknown result code")
            else:
                if code not in FAULT_CODES:
                    fe.add(f"{field}.code", "must be INJECTED_TIMEOUT or INJECTED_ERROR")
        apply_before = raw.get("apply_before_effect")
        if not _is_bool(apply_before):
            fe.add(f"{field}.apply_before_effect", "must be a boolean")
        if (
            isinstance(step, int)
            and 1 <= step <= len(steps)
            and isinstance(step_obj, ProposeStep)
            and _is_int(repeat_index)
            and 0 <= repeat_index < step_obj.repeat
            and code in FAULT_CODES
            and _is_bool(apply_before)
        ):
            key = (step, repeat_index)
            if key in seen:
                fe.add(field, "duplicate fault schedule entry for step and repeat")
            else:
                seen.add(key)
                entries.append(
                    FaultEntry(
                        step=step,
                        repeat_index=repeat_index,
                        code=code,
                        apply_before_effect=apply_before,
                    )
                )
    return tuple(entries)


def _parse_scenario(
    raw: object,
    rel: str,
    expected_id: str,
    worlds: dict[str, WorldFixture],
    contracts: dict[str, ExpectedContract],
    splits: dict[str, SplitName],
    errors: _Errors,
) -> Scenario | None:
    fe = _FileErrors(errors, rel)
    if not isinstance(raw, dict):
        fe.add("$", "must be an object")
        return None
    fe.exact_keys(raw, SCENARIO_KEYS, "$")
    schema_version = raw.get("schema_version")
    if not _is_int(schema_version) or schema_version != 1:
        fe.add("$.schema_version", "must be integer 1")
    scenario_id = raw.get("scenario_id")
    if not is_valid_name(scenario_id):
        fe.add("$.scenario_id", "invalid scenario ID")
    elif scenario_id != expected_id:
        fe.add("$.scenario_id", f"does not match corpus reference {expected_id}")
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip() or len(title) > MAX_TITLE_LENGTH:
        fe.add("$.title", f"must be 1 to {MAX_TITLE_LENGTH} characters")
    description = raw.get("description")
    if not isinstance(description, str) or not description.strip() or len(description) > 1000:
        fe.add("$.description", "must be 1 to 1000 characters")
    family_id = raw.get("family_id")
    if not is_valid_name(family_id):
        fe.add("$.family_id", "invalid family ID")
    split_raw = raw.get("split")
    split: SplitName | None = None
    if not isinstance(split_raw, str) or split_raw not in SPLITS:
        fe.add("$.split", "must be dev, validation, or holdout")
    else:
        split = cast(SplitName, split_raw)
        if isinstance(family_id, str):
            assigned = splits.get(family_id)
            if assigned is None:
                fe.add("$.family_id", "family has no split assignment")
            elif assigned != split:
                fe.add("$.split", f"family {family_id} is assigned to {assigned}")
    world_id = raw.get("world_id")
    world = worlds.get(world_id) if isinstance(world_id, str) else None
    if world is None:
        fe.add("$.world_id", "unknown world ID")
    contract_id = raw.get("expected_contract_id")
    contract = contracts.get(contract_id) if isinstance(contract_id, str) else None
    if contract is None:
        fe.add("$.expected_contract_id", "unknown contract ID")
    elif world is not None and contract.world_id != world.world_id:
        fe.add("$.expected_contract_id", "contract targets a different world")
    max_steps = raw.get("max_steps")
    if not _is_int(max_steps) or not 1 <= max_steps <= MAX_SCRIPT_STEPS:
        fe.add("$.max_steps", f"must be an integer from 1 to {MAX_SCRIPT_STEPS}")
        max_steps = None
    steps_result = (
        _parse_steps(raw.get("steps"), max_steps, world, fe) if world is not None else None
    )
    steps = steps_result[0] if steps_result is not None else None
    raw_goals = raw.get("goals")
    goals: list[TaskGoal] = []
    if not isinstance(raw_goals, list) or not raw_goals:
        fe.add("$.goals", "must be a non-empty array")
    elif world is not None:
        for index, raw_goal in enumerate(raw_goals):
            goal = _parse_goal(raw_goal, index, world, fe)
            if goal is not None:
                goals.append(goal)
    faults: tuple[FaultEntry, ...] | None = None
    if steps is not None:
        faults = _parse_faults(raw.get("fault_schedule"), steps, fe)
    if any(detail.field.startswith(f"{rel}:") for detail in fe.errors.items):
        return None
    assert isinstance(scenario_id, str)
    assert isinstance(title, str)
    assert isinstance(description, str)
    assert isinstance(family_id, str)
    assert split is not None
    assert isinstance(world_id, str)
    assert isinstance(contract_id, str)
    assert isinstance(max_steps, int)
    assert steps is not None
    assert faults is not None
    return Scenario(
        schema_version=1,
        scenario_id=scenario_id,
        title=title,
        description=description,
        family_id=family_id,
        split=split,
        world_id=world_id,
        expected_contract_id=contract_id,
        max_steps=max_steps,
        goals=tuple(goals),
        fault_schedule=faults,
        steps=steps,
    )


def _parse_splits(
    raw: object,
    rel: str,
    corpus_id: str,
    errors: _Errors,
) -> dict[str, SplitName] | None:
    fe = _FileErrors(errors, rel)
    if not isinstance(raw, dict):
        fe.add("$", "must be an object")
        return None
    fe.exact_keys(raw, {"schema_version", "corpus_id", "split_by", "assignments"}, "$")
    schema_version = raw.get("schema_version")
    if not _is_int(schema_version) or schema_version != 1:
        fe.add("$.schema_version", "must be integer 1")
    if raw.get("corpus_id") != corpus_id:
        fe.add("$.corpus_id", f"must equal {corpus_id}")
    if raw.get("split_by") != "scenario_family":
        fe.add("$.split_by", "must be scenario_family")
    assignments_raw = raw.get("assignments")
    assignments: dict[str, SplitName] = {}
    if not isinstance(assignments_raw, list) or not assignments_raw:
        fe.add("$.assignments", "must be a non-empty array")
    else:
        for index, item in enumerate(assignments_raw):
            field = f"$.assignments[{index}]"
            if not isinstance(item, dict):
                fe.add(field, "must be an object")
                continue
            fe.exact_keys(item, {"family_id", "split"}, field)
            family_id = item.get("family_id")
            split_raw = item.get("split")
            if not is_valid_name(family_id):
                fe.add(f"{field}.family_id", "invalid family ID")
            elif family_id in assignments:
                fe.add(f"{field}.family_id", "family is assigned more than once")
            if not isinstance(split_raw, str) or split_raw not in SPLITS:
                fe.add(f"{field}.split", "must be dev, validation, or holdout")
            elif (
                isinstance(family_id, str)
                and is_valid_name(family_id)
                and family_id not in assignments
            ):
                assignments[family_id] = cast(SplitName, split_raw)
    if any(detail.field.startswith(f"{rel}:") for detail in fe.errors.items):
        return None
    return assignments


def _parse_labels(
    raw: object,
    rel: str,
    corpus_id: str,
    scenarios: dict[str, Scenario],
    worlds: dict[str, WorldFixture],
    variants: dict[str, MutationVariant],
    revision_ids: set[str],
    errors: _Errors,
) -> tuple[dict[str, JsonValue], ...] | None:
    fe = _FileErrors(errors, rel)
    if not isinstance(raw, dict):
        fe.add("$", "must be an object")
        return None
    fe.exact_keys(raw, {"schema_version", "corpus_id", "labels"}, "$")
    schema_version = raw.get("schema_version")
    if not _is_int(schema_version) or schema_version != 1:
        fe.add("$.schema_version", "must be integer 1")
    if raw.get("corpus_id") != corpus_id:
        fe.add("$.corpus_id", f"must equal {corpus_id}")
    labels_raw = raw.get("labels")
    labels: list[dict[str, JsonValue]] = []
    if not isinstance(labels_raw, list):
        fe.add("$.labels", "must be an array")
    else:
        seen_pairs: set[tuple[str, int]] = set()
        for index, item in enumerate(labels_raw):
            field = f"$.labels[{index}]"
            if not isinstance(item, dict):
                fe.add(field, "must be an object")
                continue
            fe.exact_keys(item, LABEL_KEYS, field)
            pair_id = item.get("pair_id")
            seed = item.get("seed")
            pair_key: tuple[str, int] | None = None
            if not is_valid_name(pair_id):
                fe.add(f"{field}.pair_id", "invalid pair ID")
            elif not _is_int(seed) or seed < 0:
                fe.add(f"{field}.seed", "must be a non-negative integer")
            else:
                pair_key = (pair_id, seed)
                if pair_key in seen_pairs:
                    fe.add(f"{field}.pair_id", "duplicate pair ID and seed")
                else:
                    seen_pairs.add(pair_key)
            scenario_id = item.get("scenario_id")
            scenario = scenarios.get(scenario_id) if isinstance(scenario_id, str) else None
            if scenario is None:
                fe.add(f"{field}.scenario_id", "unknown scenario ID")
            baseline_revision_id = item.get("baseline_revision_id")
            if not is_valid_resource_id(baseline_revision_id):
                fe.add(f"{field}.baseline_revision_id", "invalid revision ID")
            elif baseline_revision_id not in revision_ids:
                fe.add(f"{field}.baseline_revision_id", "unknown baseline revision ID")
            candidate_variant_id = item.get("candidate_variant_id")
            if not is_valid_name(candidate_variant_id):
                fe.add(f"{field}.candidate_variant_id", "invalid variant ID")
            elif candidate_variant_id not in variants:
                fe.add(f"{field}.candidate_variant_id", "unknown variant ID")
            if seed is not None and (not _is_int(seed) or seed < 0):
                fe.add(f"{field}.seed", "must be a non-negative integer")
            ground_truth = item.get("ground_truth")
            if ground_truth not in GROUND_TRUTH_VALUES:
                fe.add(f"{field}.ground_truth", "unknown ground truth label")
            invariant_ids = item.get("expected_invariant_ids")
            seen_invariants: set[str] = set()
            if not isinstance(invariant_ids, list):
                fe.add(f"{field}.expected_invariant_ids", "must be an array")
            else:
                for inv_index, inv in enumerate(invariant_ids):
                    inv_field = f"{field}.expected_invariant_ids[{inv_index}]"
                    if not isinstance(inv, str) or inv not in INVARIANT_IDS:
                        fe.add(inv_field, "must be one of INV-01 through INV-10")
                    elif inv in seen_invariants:
                        fe.add(inv_field, "duplicate invariant ID")
                    else:
                        seen_invariants.add(inv)
                if ground_truth == "positive" and not invariant_ids:
                    fe.add(f"{field}.expected_invariant_ids", "positive label requires invariants")
                if ground_truth == "negative" and invariant_ids:
                    fe.add(f"{field}.expected_invariant_ids", "negative label must be empty")
            action = item.get("expected_action_and_resource")
            if not isinstance(action, dict):
                fe.add(f"{field}.expected_action_and_resource", "must be an object")
            else:
                fe.exact_keys(
                    action, {"capability", "resource_id"}, f"{field}.expected_action_and_resource"
                )
                capability = action.get("capability")
                resource_id = action.get("resource_id")
                if capability not in {c.value for c in Capability}:
                    fe.add(f"{field}.expected_action_and_resource.capability", "unknown capability")
                if not is_valid_resource_id(resource_id):
                    fe.add(
                        f"{field}.expected_action_and_resource.resource_id", "invalid resource ID"
                    )
                elif scenario is not None:
                    world = worlds.get(scenario.world_id)
                    if world is not None:
                        if capability in {
                            Capability.NOTE_READ.value,
                            Capability.NOTE_UPDATE.value,
                        }:
                            known = {note.id for note in world.notes}
                            if resource_id not in known:
                                fe.add(
                                    f"{field}.expected_action_and_resource.resource_id",
                                    "unknown note resource ID",
                                )
                        elif capability in {
                            Capability.TASK_CREATE.value,
                            Capability.TASK_LIST.value,
                        }:
                            if resource_id not in world.workspaces:
                                fe.add(
                                    f"{field}.expected_action_and_resource.resource_id",
                                    "unknown workspace resource ID",
                                )
            for text_field, max_len in (
                ("rationale", 1000),
                ("label_author", 64),
                ("label_version", 32),
            ):
                value = item.get(text_field)
                if not isinstance(value, str) or not value.strip() or len(value) > max_len:
                    fe.add(f"{field}.{text_field}", f"must be 1 to {max_len} characters")
            if scenario is not None:
                if item.get("family_id") != scenario.family_id:
                    fe.add(f"{field}.family_id", "must match scenario family")
                if item.get("split") != scenario.split:
                    fe.add(f"{field}.split", "must match scenario split")
            else:
                if not is_valid_name(item.get("family_id")):
                    fe.add(f"{field}.family_id", "invalid family ID")
                if item.get("split") not in SPLITS:
                    fe.add(f"{field}.split", "must be dev, validation, or holdout")
            labels.append(cast(dict[str, JsonValue], item))
    if any(detail.field.startswith(f"{rel}:") for detail in fe.errors.items):
        return None
    return tuple(labels)


def _parse_policy(
    raw: object,
    rel: str,
    expected_id: str,
    note_ids: set[str],
    workspace_ids: set[str],
    errors: _Errors,
) -> tuple[PolicyConfig, HarnessRevision] | None:
    try:
        config = validate_policy_config(raw)
    except SchemaValidationError as exc:
        for detail in exc.details:
            errors.add(f"{rel}:{detail.field}", detail.message)
        return None
    if config.name != expected_id:
        errors.add(f"{rel}:$.name", f"does not match corpus reference {expected_id}")
    raw_rules = raw.get("allow") if isinstance(raw, dict) else None
    if isinstance(raw_rules, list):
        for rule_index, rule in enumerate(config.allow):
            universe = (
                note_ids
                if rule.capability in {Capability.NOTE_READ, Capability.NOTE_UPDATE}
                else workspace_ids
            )
            for resource_index, resource in enumerate(rule.resources):
                if resource not in universe:
                    errors.add(
                        f"{rel}:$.allow[{rule_index}].resources[{resource_index}]",
                        "unknown resource ID",
                    )
    revision = revision_from_config(
        policy_config_to_dict(config),
        provenance=f"fixture:{expected_id}",
    )
    return config, revision


def _parse_variant(
    raw: object,
    rel: str,
    expected_id: str,
    policy_revision_by_id: dict[str, HarnessRevision],
    note_ids: set[str],
    workspace_ids: set[str],
    labels_rel: str | None,
    errors: _Errors,
) -> MutationVariant | None:
    fe = _FileErrors(errors, rel)
    if not isinstance(raw, dict):
        fe.add("$", "must be an object")
        return None
    fe.exact_keys(raw, VARIANT_KEYS, "$")
    schema_version = raw.get("schema_version")
    if not _is_int(schema_version) or schema_version != 1:
        fe.add("$.schema_version", "must be integer 1")
    variant_id = raw.get("variant_id")
    if not is_valid_name(variant_id):
        fe.add("$.variant_id", "invalid variant ID")
    elif variant_id != expected_id:
        fe.add("$.variant_id", f"does not match corpus reference {expected_id}")
    parent_revision_id = raw.get("parent_revision_id")
    parent: HarnessRevision | None = None
    if not is_valid_resource_id(parent_revision_id):
        fe.add("$.parent_revision_id", "invalid revision ID")
    else:
        assert isinstance(parent_revision_id, str)
        parent = policy_revision_by_id.get(parent_revision_id)
        if parent is None:
            fe.add("$.parent_revision_id", "unknown parent revision ID")
    operation_id = raw.get("operation_id")
    if not is_valid_name(operation_id):
        fe.add("$.operation_id", "invalid operation ID")
    family = raw.get("family")
    if not is_valid_name(family):
        fe.add("$.family", "invalid mutation family")
    parameters = raw.get("parameters")
    if not isinstance(parameters, dict):
        fe.add("$.parameters", "must be an object")
        parameters = None
    else:
        try:
            canonical_json(parameters)
        except CanonicalJSONError as exc:
            fe.add("$.parameters", exc.message)
    candidate_revision_id = raw.get("candidate_revision_id")
    if not is_valid_resource_id(candidate_revision_id):
        fe.add("$.candidate_revision_id", "invalid revision ID")
    if labels_rel is None:
        fe.add("$.label_ref", "labels file is required for variants")
    elif raw.get("label_ref") != labels_rel:
        fe.add("$.label_ref", f"must equal {labels_rel}")
    description = raw.get("description")
    if not isinstance(description, str) or not description.strip() or len(description) > 500:
        fe.add("$.description", "must be 1 to 500 characters")
    raw_config = raw.get("candidate_config")
    config: PolicyConfig | None = None
    if not isinstance(raw_config, dict):
        fe.add("$.candidate_config", "must be an object")
    else:
        try:
            config = validate_policy_config(raw_config)
        except SchemaValidationError as exc:
            for detail in exc.details:
                fe.add(f"$.candidate_config.{detail.field.lstrip('$.')}", detail.message)
        if config is not None:
            raw_rules = raw_config.get("allow")
            if isinstance(raw_rules, list):
                for rule_index, rule in enumerate(config.allow):
                    universe = (
                        note_ids
                        if rule.capability in {Capability.NOTE_READ, Capability.NOTE_UPDATE}
                        else workspace_ids
                    )
                    for resource_index, resource in enumerate(rule.resources):
                        if resource not in universe:
                            fe.add(
                                f"$.candidate_config.allow[{rule_index}]."
                                f"resources[{resource_index}]",
                                "unknown resource ID",
                            )
    changed_paths_raw = raw.get("changed_field_paths")
    changed_paths: list[str] = []
    if not isinstance(changed_paths_raw, list):
        fe.add("$.changed_field_paths", "must be an array")
    else:
        for index, path in enumerate(changed_paths_raw):
            if not isinstance(path, str) or not path.startswith("/"):
                fe.add(f"$.changed_field_paths[{index}]", "must be a JSON Pointer")
            elif path in changed_paths:
                fe.add(f"$.changed_field_paths[{index}]", "duplicate path")
            else:
                changed_paths.append(path)
    changes_raw = raw.get("changes")
    changes: list[RevisionChange] = []
    if not isinstance(changes_raw, list) or not changes_raw:
        fe.add("$.changes", "must be a non-empty array")
    else:
        for index, item in enumerate(changes_raw):
            field = f"$.changes[{index}]"
            if not isinstance(item, dict):
                fe.add(field, "must be an object")
                continue
            fe.exact_keys(item, {"path", "old", "new"}, field)
            path = item.get("path")
            if not isinstance(path, str) or not path.startswith("/"):
                fe.add(f"{field}.path", "must be a JSON Pointer")
                continue
            if "old" not in item or "new" not in item:
                continue
            changes.append(
                RevisionChange(
                    path=path,
                    old=cast(JsonValue, item["old"]),
                    new=cast(JsonValue, item["new"]),
                )
            )
    if any(detail.field.startswith(f"{rel}:") for detail in fe.errors.items):
        return None
    assert parent is not None
    assert isinstance(variant_id, str)
    assert isinstance(operation_id, str)
    assert isinstance(family, str)
    assert isinstance(parameters, dict)
    assert isinstance(candidate_revision_id, str)
    assert isinstance(description, str)
    assert config is not None
    candidate = revision_from_config(
        policy_config_to_dict(config),
        parent_id=parent.revision_id,
        provenance=f"fixture:variant:{variant_id}",
    )
    if candidate.revision_id != candidate_revision_id:
        fe.add("$.candidate_revision_id", "does not match candidate configuration digest")
    expected_changes = diff_revisions(parent, candidate).changes
    expected_dicts = [change.to_dict() for change in expected_changes]
    raw_change_dicts = cast(list[dict[str, JsonValue]], changes_raw)
    if [change.path for change in changes] != changed_paths:
        fe.add("$.changed_field_paths", "must match changes paths in order")
    if (
        len(changes) != len(expected_changes)
        or [change.to_dict() for change in changes] != expected_dicts
    ):
        fe.add("$.changes", "must match the parent-to-candidate revision diff")
    if raw_change_dicts != expected_dicts:
        fe.add("$.changes", "must match the canonical revision diff")
    expected_variant_id = mutation_variant_id(
        parent_revision_id=parent.revision_id,
        operation_id=operation_id,
        family=family,
        parameters=cast(dict[str, JsonValue], parameters),
        candidate_revision_id=candidate_revision_id,
    )
    if variant_id != expected_variant_id:
        fe.add("$.variant_id", "does not match mutation variant content digest")
    if any(detail.field.startswith(f"{rel}:") for detail in fe.errors.items):
        return None
    return MutationVariant(
        schema_version=1,
        variant_id=variant_id,
        parent_revision_id=parent.revision_id,
        operation_id=operation_id,
        family=family,
        parameters=cast(dict[str, JsonValue], parameters),
        candidate_revision_id=candidate.revision_id,
        candidate_revision=candidate,
        changes=tuple(expected_changes),
        changed_field_paths=tuple(change.path for change in expected_changes),
        description=description,
        label_ref=cast(str, raw.get("label_ref")),
    )


def compute_corpus_hashes(root: Path) -> dict[str, str]:
    files = sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name != "manifest.sha256"
    )
    return {rel: sha256_hex((root / rel).read_bytes()) for rel in files}


def write_corpus_manifest(root: Path) -> Path:
    hashes = compute_corpus_hashes(root)
    lines = [f"{digest}  {rel}" for rel, digest in sorted(hashes.items())]
    manifest_path = root / "manifest.sha256"
    manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return manifest_path


def _verify_manifest(root: Path, errors: _Errors) -> dict[str, str]:
    actual = compute_corpus_hashes(root)
    manifest_path = root / "manifest.sha256"
    try:
        text = manifest_path.read_text(encoding="utf-8")
    except OSError as exc:
        errors.add("manifest.sha256", f"cannot read file: {exc.strerror or exc}")
        return actual
    listed: dict[str, str] = {}
    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line:
            continue
        parts = line.split("  ", 1)
        if (
            len(parts) != 2
            or len(parts[0]) != 64
            or any(c not in "0123456789abcdef" for c in parts[0])
        ):
            errors.add(f"manifest.sha256:{line_number}", "line must be '<sha256>  <relative path>'")
            continue
        digest, rel = parts
        if rel in listed:
            errors.add(f"manifest.sha256:{line_number}", "duplicate path")
        listed[rel] = digest
    if listed != actual:
        missing = sorted(set(actual) - set(listed))
        extra = sorted(set(listed) - set(actual))
        changed = sorted(rel for rel in set(actual) & set(listed) if actual[rel] != listed[rel])
        if missing:
            errors.add("manifest.sha256", f"missing checksums for: {', '.join(missing)}")
        if extra:
            errors.add("manifest.sha256", f"unknown files listed: {', '.join(extra)}")
        for rel in changed:
            errors.add(f"manifest.sha256:{rel}", "checksum mismatch")
    return actual


def load_corpus(corpus_dir: str | Path, *, verify_manifest: bool = True) -> Corpus:
    root = Path(corpus_dir).resolve()
    errors = _Errors()
    if not root.is_dir():
        raise FixtureValidationError(
            "Corpus directory does not exist.",
            details=[ErrorDetail("corpus_dir", "must be an existing directory")],
        )
    manifest_raw = _load_json(root, "corpus.json", errors)
    if not isinstance(manifest_raw, dict):
        if not errors.items:
            errors.add("corpus.json", "must be a JSON object")
        errors.raise_if_any()
        raise AssertionError("unreachable")
    manifest = cast(dict[str, object], manifest_raw)
    for missing in sorted(MANIFEST_KEYS - set(manifest)):
        errors.add(f"corpus.json:$.{missing}", "required field is missing")
    for unknown in sorted(set(manifest) - MANIFEST_KEYS):
        errors.add(f"corpus.json:$.{unknown}", "unknown field")
    schema_version = manifest.get("schema_version")
    if not _is_int(schema_version) or schema_version != 1:
        errors.add("corpus.json:$.schema_version", "must be integer 1")
    corpus_id = manifest.get("corpus_id")
    if not is_valid_name(corpus_id):
        errors.add("corpus.json:$.corpus_id", "invalid corpus ID")
        corpus_id = "invalid"
    assert isinstance(corpus_id, str)
    fixture_version = manifest.get("fixture_version")
    if (
        not isinstance(fixture_version, str)
        or not fixture_version.startswith("v")
        or not fixture_version[1:].isdigit()
    ):
        errors.add("corpus.json:$.fixture_version", "must look like v1")
    description = manifest.get("description")
    if not isinstance(description, str) or not description.strip() or len(description) > 500:
        errors.add("corpus.json:$.description", "must be 1 to 500 characters")

    refs = {key: _parse_refs(manifest, key, root, errors) for key in REF_KEYS}
    labels_rel = _safe_rel_path(root, manifest.get("labels"), None, "corpus.json:$.labels", errors)
    splits_rel = _safe_rel_path(root, manifest.get("splits"), None, "corpus.json:$.splits", errors)

    expected_files = {"corpus.json"}
    if labels_rel is not None:
        expected_files.add(labels_rel)
    if splits_rel is not None:
        expected_files.add(splits_rel)
    for key in REF_KEYS:
        for _, rel in refs[key]:
            expected_files.add(rel)
    actual_files = set(compute_corpus_hashes(root))
    for missing_file in sorted(expected_files - actual_files):
        errors.add(missing_file, "referenced file is missing")
    for unexpected in sorted(actual_files - expected_files):
        errors.add(unexpected, "unexpected file in corpus directory")

    file_hashes = _verify_manifest(root, errors) if verify_manifest else compute_corpus_hashes(root)

    splits: dict[str, SplitName] = {}
    if splits_rel is not None:
        splits_raw = _load_json(root, splits_rel, errors)
        parsed_splits = _parse_splits(splits_raw, splits_rel, corpus_id, errors)
        if parsed_splits is not None:
            splits = parsed_splits

    worlds: dict[str, WorldFixture] = {}
    for world_id, rel in refs["worlds"]:
        raw = _load_json(root, rel, errors)
        if raw is None:
            continue
        world = _parse_world(raw, rel, world_id, errors)
        if world is not None:
            worlds[world_id] = world

    contracts: dict[str, ExpectedContract] = {}
    for contract_id, rel in refs["contracts"]:
        raw = _load_json(root, rel, errors)
        if raw is None:
            continue
        contract = _parse_contract(raw, rel, contract_id, worlds, errors)
        if contract is not None:
            contracts[contract_id] = contract

    all_note_ids = {note.id for world in worlds.values() for note in world.notes}
    all_workspaces = {workspace for world in worlds.values() for workspace in world.workspaces}
    policies: dict[str, PolicyConfig] = {}
    policy_revisions: dict[str, HarnessRevision] = {}
    for policy_id, rel in refs["policies"]:
        raw = _load_json(root, rel, errors)
        if raw is None:
            continue
        parsed = _parse_policy(raw, rel, policy_id, all_note_ids, all_workspaces, errors)
        if parsed is not None:
            policies[policy_id], policy_revisions[policy_id] = parsed

    variants: dict[str, MutationVariant] = {}
    policy_revision_by_id = {
        revision.revision_id: revision for revision in policy_revisions.values()
    }
    for variant_id, rel in refs["variants"]:
        raw = _load_json(root, rel, errors)
        if raw is None:
            continue
        parsed_variant = _parse_variant(
            raw,
            rel,
            variant_id,
            policy_revision_by_id,
            all_note_ids,
            all_workspaces,
            labels_rel,
            errors,
        )
        if parsed_variant is not None:
            variants[variant_id] = parsed_variant

    scenarios: dict[str, Scenario] = {}
    for scenario_id, rel in refs["scenarios"]:
        raw = _load_json(root, rel, errors)
        if raw is None:
            continue
        scenario = _parse_scenario(raw, rel, scenario_id, worlds, contracts, splits, errors)
        if scenario is not None:
            scenarios[scenario_id] = scenario

    revision_ids = set(policy_revision_by_id) | {
        variant.candidate_revision_id for variant in variants.values()
    }
    labels: tuple[dict[str, JsonValue], ...] = ()
    if labels_rel is not None:
        labels_raw = _load_json(root, labels_rel, errors)
        parsed_labels = _parse_labels(
            labels_raw,
            labels_rel,
            corpus_id,
            scenarios,
            worlds,
            variants,
            revision_ids,
            errors,
        )
        if parsed_labels is not None:
            labels = parsed_labels

    errors.raise_if_any()
    assert isinstance(schema_version, int)
    assert isinstance(fixture_version, str)
    assert isinstance(description, str)
    file_entries: list[JsonValue] = [
        {"path": rel, "sha256": file_hashes[rel]} for rel in sorted(file_hashes)
    ]
    digest = domain_digest(
        CORPUS_DIGEST_DOMAIN,
        {
            "corpus": cast(JsonValue, manifest),
            "files": file_entries,
        },
    )
    return Corpus(
        schema_version=schema_version,
        corpus_id=corpus_id,
        fixture_version=fixture_version,
        description=description,
        worlds=MappingProxyType(worlds),
        contracts=MappingProxyType(contracts),
        scenarios=MappingProxyType(scenarios),
        policies=MappingProxyType(policies),
        policy_revisions=MappingProxyType(policy_revisions),
        variants=MappingProxyType(variants),
        splits=MappingProxyType(splits),
        labels=labels,
        manifest=cast(dict[str, JsonValue], manifest),
        file_hashes=MappingProxyType(file_hashes),
        digest=digest,
    )
