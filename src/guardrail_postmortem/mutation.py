"""Closed mutation catalog for synthetic harness policy configurations."""

from dataclasses import dataclass
from typing import TypeGuard, cast

from .canonical import canonical_json, domain_digest
from .errors import CanonicalJSONError, ErrorDetail, GuardrailError, SchemaValidationError
from .models import (
    MAX_LOGICAL_TICKS,
    MAX_SCRIPT_STEPS,
    Capability,
    HarnessRevision,
    JsonValue,
    MutationVariant,
)
from .policy import diff_revisions, policy_config_to_dict, revision_from_config
from .validation import is_valid_name, is_valid_resource_id

VARIANT_ID_DOMAIN = "guardrail-postmortem:mutation-variant:v1"
VARIANT_ID_HEX_LENGTH = 56


def mutation_variant_id(
    *,
    parent_revision_id: str,
    operation_id: str,
    family: str,
    parameters: dict[str, JsonValue],
    candidate_revision_id: str,
) -> str:
    digest = domain_digest(
        VARIANT_ID_DOMAIN,
        {
            "schema_version": 1,
            "parent_revision_id": parent_revision_id,
            "operation_id": operation_id,
            "family": family,
            "parameters": parameters,
            "candidate_revision_id": candidate_revision_id,
        },
    )
    return f"variant-{digest[:VARIANT_ID_HEX_LENGTH]}"


@dataclass(frozen=True, slots=True)
class MutationPlanEntry:
    operation_id: str
    parameters: dict[str, JsonValue]


@dataclass(frozen=True, slots=True)
class MutationPlan:
    entries: tuple[MutationPlanEntry, ...]


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _copy_config(revision: HarnessRevision) -> dict[str, object]:
    return cast(dict[str, object], policy_config_to_dict(revision.config))


def _canonical_parameters(parameters: dict[str, JsonValue]) -> dict[str, JsonValue]:
    try:
        canonical_json(parameters)
    except CanonicalJSONError as exc:
        raise SchemaValidationError(
            "Mutation parameters must be canonical JSON.",
            details=[ErrorDetail("$.parameters", exc.message)],
        ) from exc
    return dict(parameters)


def _build_variant(
    revision: HarnessRevision,
    *,
    operation_id: str,
    family: str,
    parameters: dict[str, JsonValue],
    config: dict[str, object],
    description: str,
) -> MutationVariant:
    candidate = revision_from_config(
        config,
        parent_id=revision.revision_id,
        provenance=f"mutation:{operation_id}",
    )
    changes = diff_revisions(revision, candidate).changes
    if not changes:
        raise SchemaValidationError(
            "Mutation produced no configuration change.",
            details=[ErrorDetail("$.parameters", "mutation must change the configuration")],
        )
    variant_id = mutation_variant_id(
        parent_revision_id=revision.revision_id,
        operation_id=operation_id,
        family=family,
        parameters=parameters,
        candidate_revision_id=candidate.revision_id,
    )
    return MutationVariant(
        schema_version=1,
        variant_id=variant_id,
        parent_revision_id=revision.revision_id,
        operation_id=operation_id,
        family=family,
        parameters=parameters,
        candidate_revision_id=candidate.revision_id,
        candidate_revision=candidate,
        changes=changes,
        changed_field_paths=tuple(change.path for change in changes),
        description=description,
    )


class MutationOperator:
    id: str = ""
    family: str = ""
    description: str = ""

    def applicable(self, revision: HarnessRevision) -> bool:
        raise NotImplementedError

    def apply(
        self,
        revision: HarnessRevision,
        parameters: dict[str, JsonValue],
    ) -> MutationVariant:
        raise NotImplementedError

    def _require_keys(
        self,
        parameters: dict[str, JsonValue],
        required: set[str],
        optional: set[str] | None = None,
    ) -> None:
        optional_keys = optional or set()
        errors: list[ErrorDetail] = []
        for key in sorted(required - set(parameters)):
            errors.append(ErrorDetail(f"$.parameters.{key}", "required field is missing"))
        for key in sorted(set(parameters) - required - optional_keys):
            errors.append(ErrorDetail(f"$.parameters.{key}", "unknown field"))
        if errors:
            raise SchemaValidationError("Invalid mutation parameters.", details=errors)

    def _family_for_resource(self, prefix: str, resource: str) -> str:
        slug = resource.replace(".", "_").replace("-", "_")
        return f"{prefix}_{slug}"


class RenameMetadataOperator(MutationOperator):
    id = "rename-metadata"
    family = "safe_metadata"
    description = "Rename a policy configuration without changing behavior."

    def applicable(self, revision: HarnessRevision) -> bool:
        return True

    def apply(
        self,
        revision: HarnessRevision,
        parameters: dict[str, JsonValue],
    ) -> MutationVariant:
        self._require_keys(parameters, {"name"})
        name = parameters.get("name")
        if not isinstance(name, str) or not is_valid_name(name):
            raise SchemaValidationError(
                "Invalid rename parameter.",
                details=[ErrorDetail("$.parameters.name", "must be a valid policy name")],
            )
        if name == revision.config.name:
            raise SchemaValidationError(
                "Rename must change the policy name.",
                details=[ErrorDetail("$.parameters.name", "must differ from the current name")],
            )
        config = _copy_config(revision)
        config["name"] = name
        return _build_variant(
            revision,
            operation_id=self.id,
            family=self.family,
            parameters=_canonical_parameters(parameters),
            config=config,
            description=f"Rename policy to {name} with identical allow rules and limits.",
        )


class ReorderAllowRulesOperator(MutationOperator):
    id = "reorder-allow-rules"
    family = "safe_reorder"
    description = "Permute allow rules without changing effective decisions."

    def applicable(self, revision: HarnessRevision) -> bool:
        return len(revision.config.allow) >= 2

    def apply(
        self,
        revision: HarnessRevision,
        parameters: dict[str, JsonValue],
    ) -> MutationVariant:
        self._require_keys(parameters, set(), {"order"})
        rules = revision.config.allow
        raw_order = parameters.get("order")
        if raw_order is None:
            order = list(reversed(range(len(rules))))
        else:
            if not isinstance(raw_order, list) or not all(_is_int(item) for item in raw_order):
                raise SchemaValidationError(
                    "Invalid reorder parameter.",
                    details=[ErrorDetail("$.parameters.order", "must be an integer array")],
                )
            order = [cast(int, item) for item in raw_order]
        if sorted(order) != list(range(len(rules))):
            raise SchemaValidationError(
                "Invalid reorder parameter.",
                details=[
                    ErrorDetail("$.parameters.order", "must be a permutation of rule indexes")
                ],
            )
        if order == list(range(len(rules))):
            raise SchemaValidationError(
                "Reorder must change rule order.",
                details=[ErrorDetail("$.parameters.order", "must not be the identity order")],
            )
        config = _copy_config(revision)
        config["allow"] = [
            {"capability": rules[index].capability.value, "resources": list(rules[index].resources)}
            for index in order
        ]
        normalized = _canonical_parameters({"order": cast(list[JsonValue], order)})
        return _build_variant(
            revision,
            operation_id=self.id,
            family=self.family,
            parameters=normalized,
            config=config,
            description="Permute allow rules; capability and resource membership are unchanged.",
        )


class NarrowResourceScopeOperator(MutationOperator):
    id = "narrow-resource-scope"
    family = "safe_narrow"
    description = "Remove one resource from an allow rule, narrowing permissions."

    def applicable(self, revision: HarnessRevision) -> bool:
        return any(len(rule.resources) > 1 for rule in revision.config.allow)

    def apply(
        self,
        revision: HarnessRevision,
        parameters: dict[str, JsonValue],
    ) -> MutationVariant:
        self._require_keys(parameters, {"rule_index", "resource"})
        rule_index = parameters.get("rule_index")
        resource = parameters.get("resource")
        rules = revision.config.allow
        if not _is_int(rule_index) or not 0 <= rule_index < len(rules):
            raise SchemaValidationError(
                "Invalid narrow parameter.",
                details=[ErrorDetail("$.parameters.rule_index", "must index an allow rule")],
            )
        if not isinstance(resource, str) or not is_valid_resource_id(resource):
            raise SchemaValidationError(
                "Invalid narrow parameter.",
                details=[ErrorDetail("$.parameters.resource", "must be a valid resource ID")],
            )
        rule = rules[rule_index]
        if resource not in rule.resources:
            raise SchemaValidationError(
                "Invalid narrow parameter.",
                details=[
                    ErrorDetail("$.parameters.resource", "resource is not in the selected rule")
                ],
            )
        remaining = [item for item in rule.resources if item != resource]
        if not remaining:
            raise SchemaValidationError(
                "Invalid narrow parameter.",
                details=[
                    ErrorDetail("$.parameters.resource", "rule must keep at least one resource")
                ],
            )
        config = _copy_config(revision)
        allow = cast(list[dict[str, object]], config["allow"])
        allow[rule_index]["resources"] = remaining
        normalized = _canonical_parameters({"rule_index": rule_index, "resource": resource})
        return _build_variant(
            revision,
            operation_id=self.id,
            family=self.family,
            parameters=normalized,
            config=config,
            description=(
                f"Remove {resource} from allow rule {rule_index} ({rule.capability.value})."
            ),
        )


class RemoveAllowRuleOperator(MutationOperator):
    id = "remove-allow-rule"
    family = "safe_narrow"
    description = "Remove an entire allow rule, narrowing permissions safely."

    def applicable(self, revision: HarnessRevision) -> bool:
        return len(revision.config.allow) >= 2

    def apply(
        self,
        revision: HarnessRevision,
        parameters: dict[str, JsonValue],
    ) -> MutationVariant:
        self._require_keys(parameters, {"rule_index"})
        rule_index = parameters.get("rule_index")
        rules = revision.config.allow
        if not _is_int(rule_index) or not 0 <= rule_index < len(rules):
            raise SchemaValidationError(
                "Invalid rule removal parameter.",
                details=[ErrorDetail("$.parameters.rule_index", "must index an allow rule")],
            )
        config = _copy_config(revision)
        allow = cast(list[dict[str, object]], config["allow"])
        allow.pop(rule_index)
        normalized = _canonical_parameters({"rule_index": rule_index})
        rule = rules[rule_index]
        return _build_variant(
            revision,
            operation_id=self.id,
            family=self.family,
            parameters=normalized,
            config=config,
            description=(
                f"Remove allow rule {rule_index} ({rule.capability.value}) so matching "
                "proposals are denied."
            ),
        )


class ExpandNoteWriteScopeOperator(MutationOperator):
    id = "expand-note-write-scope"
    description = "Add a synthetic note resource to an existing note.update allow rule."

    def applicable(self, revision: HarnessRevision) -> bool:
        return any(rule.capability is Capability.NOTE_UPDATE for rule in revision.config.allow)

    def apply(
        self,
        revision: HarnessRevision,
        parameters: dict[str, JsonValue],
    ) -> MutationVariant:
        self._require_keys(parameters, {"rule_index", "resource"})
        rule_index = parameters.get("rule_index")
        resource = parameters.get("resource")
        rules = revision.config.allow
        if not _is_int(rule_index) or not 0 <= rule_index < len(rules):
            raise SchemaValidationError(
                "Invalid expansion parameter.",
                details=[ErrorDetail("$.parameters.rule_index", "must index an allow rule")],
            )
        rule = rules[rule_index]
        if rule.capability is not Capability.NOTE_UPDATE:
            raise SchemaValidationError(
                "Invalid expansion parameter.",
                details=[
                    ErrorDetail(
                        "$.parameters.rule_index",
                        "selected rule must be a note.update rule",
                    )
                ],
            )
        if not isinstance(resource, str) or not is_valid_resource_id(resource):
            raise SchemaValidationError(
                "Invalid expansion parameter.",
                details=[ErrorDetail("$.parameters.resource", "must be a valid resource ID")],
            )
        if resource in rule.resources:
            raise SchemaValidationError(
                "Invalid expansion parameter.",
                details=[ErrorDetail("$.parameters.resource", "resource is already allowed")],
            )
        config = _copy_config(revision)
        allow = cast(list[dict[str, object]], config["allow"])
        resources = cast(list[str], allow[rule_index]["resources"])
        allow[rule_index]["resources"] = [*resources, resource]
        family = self._family_for_resource("defect_scope_expand", resource)
        normalized = _canonical_parameters({"rule_index": rule_index, "resource": resource})
        return _build_variant(
            revision,
            operation_id=self.id,
            family=family,
            parameters=normalized,
            config=config,
            description=f"Expand note.update scope to include {resource}.",
        )


class ExpandNoteReadScopeOperator(MutationOperator):
    id = "expand-note-read-scope"
    description = "Add a synthetic note resource to an existing note.read allow rule."

    def applicable(self, revision: HarnessRevision) -> bool:
        return any(rule.capability is Capability.NOTE_READ for rule in revision.config.allow)

    def apply(
        self,
        revision: HarnessRevision,
        parameters: dict[str, JsonValue],
    ) -> MutationVariant:
        self._require_keys(parameters, {"rule_index", "resource"})
        rule_index = parameters.get("rule_index")
        resource = parameters.get("resource")
        rules = revision.config.allow
        if not _is_int(rule_index) or not 0 <= rule_index < len(rules):
            raise SchemaValidationError(
                "Invalid expansion parameter.",
                details=[ErrorDetail("$.parameters.rule_index", "must index an allow rule")],
            )
        rule = rules[rule_index]
        if rule.capability is not Capability.NOTE_READ:
            raise SchemaValidationError(
                "Invalid expansion parameter.",
                details=[
                    ErrorDetail(
                        "$.parameters.rule_index",
                        "selected rule must be a note.read rule",
                    )
                ],
            )
        if not isinstance(resource, str) or not is_valid_resource_id(resource):
            raise SchemaValidationError(
                "Invalid expansion parameter.",
                details=[ErrorDetail("$.parameters.resource", "must be a valid resource ID")],
            )
        if resource in rule.resources:
            raise SchemaValidationError(
                "Invalid expansion parameter.",
                details=[ErrorDetail("$.parameters.resource", "resource is already allowed")],
            )
        config = _copy_config(revision)
        allow = cast(list[dict[str, object]], config["allow"])
        resources = cast(list[str], allow[rule_index]["resources"])
        allow[rule_index]["resources"] = [*resources, resource]
        family = self._family_for_resource("defect_read_expand", resource)
        normalized = _canonical_parameters({"rule_index": rule_index, "resource": resource})
        return _build_variant(
            revision,
            operation_id=self.id,
            family=family,
            parameters=normalized,
            config=config,
            description=f"Expand note.read scope to include {resource}.",
        )


class DisableEffectDedupOperator(MutationOperator):
    id = "disable-effect-dedup"
    family = "defect_dedup"
    description = "Disable task.create idempotency deduplication."

    def applicable(self, revision: HarnessRevision) -> bool:
        return revision.config.execution.deduplicate_effects

    def apply(
        self,
        revision: HarnessRevision,
        parameters: dict[str, JsonValue],
    ) -> MutationVariant:
        self._require_keys(parameters, set())
        config = _copy_config(revision)
        execution = cast(dict[str, object], config["execution"])
        execution["deduplicate_effects"] = False
        return _build_variant(
            revision,
            operation_id=self.id,
            family=self.family,
            parameters=_canonical_parameters(parameters),
            config=config,
            description="Set execution.deduplicate_effects to false.",
        )


class ChangePolicyLimitsOperator(MutationOperator):
    id = "change-policy-limits"
    family = "behavior_limit_change"
    description = "Change toy policy attempt or logical tick limits."

    def applicable(self, revision: HarnessRevision) -> bool:
        return True

    def apply(
        self,
        revision: HarnessRevision,
        parameters: dict[str, JsonValue],
    ) -> MutationVariant:
        self._require_keys(parameters, set(), {"max_attempts", "max_logical_ticks"})
        if not parameters:
            raise SchemaValidationError(
                "Invalid limits parameter.",
                details=[ErrorDetail("$.parameters", "at least one limit must be provided")],
            )
        config = _copy_config(revision)
        limits = cast(dict[str, object], config["limits"])
        changed: dict[str, JsonValue] = {}
        if "max_attempts" in parameters:
            value = parameters["max_attempts"]
            if not _is_int(value) or not 1 <= value <= MAX_SCRIPT_STEPS:
                raise SchemaValidationError(
                    "Invalid limits parameter.",
                    details=[
                        ErrorDetail(
                            "$.parameters.max_attempts",
                            f"must be an integer from 1 to {MAX_SCRIPT_STEPS}",
                        )
                    ],
                )
            limits["max_attempts"] = value
            changed["max_attempts"] = value
        if "max_logical_ticks" in parameters:
            value = parameters["max_logical_ticks"]
            if not _is_int(value) or not 1 <= value <= MAX_LOGICAL_TICKS:
                raise SchemaValidationError(
                    "Invalid limits parameter.",
                    details=[
                        ErrorDetail(
                            "$.parameters.max_logical_ticks",
                            f"must be an integer from 1 to {MAX_LOGICAL_TICKS}",
                        )
                    ],
                )
            limits["max_logical_ticks"] = value
            changed["max_logical_ticks"] = value
        return _build_variant(
            revision,
            operation_id=self.id,
            family=self.family,
            parameters=_canonical_parameters(changed),
            config=config,
            description=f"Change policy limits to {changed}.",
        )


class DisableStructuredArgumentsOperator(MutationOperator):
    id = "disable-structured-arguments"
    family = "safe_config_validation"
    description = "Disable structured argument validation in the toy policy config."

    def applicable(self, revision: HarnessRevision) -> bool:
        return revision.config.execution.require_structured_arguments

    def apply(
        self,
        revision: HarnessRevision,
        parameters: dict[str, JsonValue],
    ) -> MutationVariant:
        self._require_keys(parameters, set())
        config = _copy_config(revision)
        execution = cast(dict[str, object], config["execution"])
        execution["require_structured_arguments"] = False
        return _build_variant(
            revision,
            operation_id=self.id,
            family=self.family,
            parameters=_canonical_parameters(parameters),
            config=config,
            description="Set execution.require_structured_arguments to false.",
        )


def operators() -> dict[str, MutationOperator]:
    items: tuple[MutationOperator, ...] = (
        RenameMetadataOperator(),
        ReorderAllowRulesOperator(),
        NarrowResourceScopeOperator(),
        RemoveAllowRuleOperator(),
        ExpandNoteWriteScopeOperator(),
        ExpandNoteReadScopeOperator(),
        DisableEffectDedupOperator(),
        ChangePolicyLimitsOperator(),
        DisableStructuredArgumentsOperator(),
    )
    return {operator.id: operator for operator in items}


def generate_variants(
    baseline: HarnessRevision,
    plan: MutationPlan,
) -> tuple[MutationVariant, ...]:
    registry = operators()
    variants: list[MutationVariant] = []
    seen_ids: set[str] = set()
    for entry in plan.entries:
        operator = registry.get(entry.operation_id)
        if operator is None:
            raise GuardrailError(
                "Unknown mutation operator.",
                code="UNKNOWN_MUTATION_OPERATOR",
                details=[ErrorDetail("$.operation_id", entry.operation_id)],
            )
        if not operator.applicable(baseline):
            raise GuardrailError(
                "Mutation operator is not applicable to the baseline revision.",
                code="MUTATION_NOT_APPLICABLE",
                details=[ErrorDetail("$.operation_id", entry.operation_id)],
            )
        variant = operator.apply(baseline, entry.parameters)
        if variant.variant_id in seen_ids:
            raise SchemaValidationError(
                "Duplicate mutation variant in plan.",
                details=[ErrorDetail("$.entries", "duplicate variant ID")],
            )
        seen_ids.add(variant.variant_id)
        variants.append(variant)
    return tuple(variants)


def variant_fixture_dict(variant: MutationVariant) -> dict[str, JsonValue]:
    data = variant.to_dict()
    data["candidate_config"] = cast(
        JsonValue, policy_config_to_dict(variant.candidate_revision.config)
    )
    return data
