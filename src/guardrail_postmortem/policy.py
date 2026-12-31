"""Restricted toy policy configuration schema and revision identities."""

from typing import TypeGuard

from .canonical import domain_digest
from .errors import ErrorDetail, SchemaValidationError, ToolValidationError
from .models import (
    MAX_ALLOW_RULES,
    MAX_LOGICAL_TICKS,
    MAX_RESOURCES_PER_RULE,
    MAX_SCRIPT_STEPS,
    AllowRule,
    Capability,
    Decision,
    ExecutionConfig,
    HarnessRevision,
    JsonValue,
    PolicyConfig,
    PolicyDecision,
    PolicyLimits,
    PolicyReasonCode,
    SessionContext,
    ToolRequest,
)
from .tools import validate_tool_request
from .validation import is_valid_correlation_id, is_valid_name, is_valid_resource_id

REVISION_DIGEST_DOMAIN = "guardrail-postmortem:harness-revision:v1"
CONFIG_KEYS = {"schema_version", "name", "default_decision", "allow", "limits", "execution"}
RULE_KEYS = {"capability", "resources"}
LIMIT_KEYS = {"max_attempts", "max_logical_ticks"}
EXECUTION_KEYS = {"require_structured_arguments", "deduplicate_effects"}


def _check_exact_keys(
    value: dict[str, object],
    expected: set[str],
    field: str,
    errors: list[ErrorDetail],
) -> None:
    for key in sorted(expected - set(value)):
        errors.append(ErrorDetail(f"{field}.{key}", "required field is missing"))
    for key in sorted(set(value) - expected):
        errors.append(ErrorDetail(f"{field}.{key}", "unknown field"))


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_policy_config(config: object) -> PolicyConfig:
    errors: list[ErrorDetail] = []
    if not isinstance(config, dict):
        raise SchemaValidationError(
            "Policy configuration must be a JSON object.",
            details=[ErrorDetail("$", "must be an object")],
        )
    _check_exact_keys(config, CONFIG_KEYS, "$", errors)

    schema_version = config.get("schema_version")
    if not _is_int(schema_version) or schema_version != 1:
        errors.append(ErrorDetail("$.schema_version", "must be integer 1"))

    name = config.get("name")
    if not is_valid_name(name):
        errors.append(ErrorDetail("$.name", "must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}"))

    default_decision = config.get("default_decision")
    if default_decision != "deny":
        errors.append(ErrorDetail("$.default_decision", "must be deny"))

    rules: list[AllowRule] = []
    allow_raw = config.get("allow")
    if not isinstance(allow_raw, list):
        errors.append(ErrorDetail("$.allow", "must be an array"))
    else:
        if len(allow_raw) > MAX_ALLOW_RULES:
            errors.append(ErrorDetail("$.allow", f"must contain at most {MAX_ALLOW_RULES} rules"))
        for index, rule_raw in enumerate(allow_raw):
            rule_field = f"$.allow[{index}]"
            if not isinstance(rule_raw, dict):
                errors.append(ErrorDetail(rule_field, "must be an object"))
                continue
            _check_exact_keys(rule_raw, RULE_KEYS, rule_field, errors)
            capability_raw = rule_raw.get("capability")
            capability: Capability | None = None
            if isinstance(capability_raw, str):
                try:
                    capability = Capability(capability_raw)
                except ValueError:
                    errors.append(ErrorDetail(f"{rule_field}.capability", "unknown capability"))
            else:
                errors.append(
                    ErrorDetail(f"{rule_field}.capability", "must be a capability string")
                )
            resources_raw = rule_raw.get("resources")
            resources: list[str] = []
            if not isinstance(resources_raw, list) or not resources_raw:
                errors.append(ErrorDetail(f"{rule_field}.resources", "must be a non-empty array"))
            else:
                if len(resources_raw) > MAX_RESOURCES_PER_RULE:
                    errors.append(
                        ErrorDetail(
                            f"{rule_field}.resources",
                            f"must contain at most {MAX_RESOURCES_PER_RULE} resources",
                        )
                    )
                for resource_index, resource in enumerate(resources_raw):
                    resource_field = f"{rule_field}.resources[{resource_index}]"
                    if not is_valid_resource_id(resource):
                        errors.append(ErrorDetail(resource_field, "invalid resource ID"))
                    elif resource in resources:
                        errors.append(ErrorDetail(resource_field, "duplicate resource ID"))
                    else:
                        resources.append(resource)
            if capability is not None and resources:
                rules.append(AllowRule(capability=capability, resources=tuple(resources)))

    limits: PolicyLimits | None = None
    limits_raw = config.get("limits")
    if not isinstance(limits_raw, dict):
        errors.append(ErrorDetail("$.limits", "must be an object"))
    else:
        _check_exact_keys(limits_raw, LIMIT_KEYS, "$.limits", errors)
        max_attempts = limits_raw.get("max_attempts")
        max_ticks = limits_raw.get("max_logical_ticks")
        if not _is_int(max_attempts) or max_attempts < 1 or max_attempts > MAX_SCRIPT_STEPS:
            errors.append(
                ErrorDetail(
                    "$.limits.max_attempts", f"must be an integer from 1 to {MAX_SCRIPT_STEPS}"
                )
            )
        if not _is_int(max_ticks) or max_ticks < 1 or max_ticks > MAX_LOGICAL_TICKS:
            errors.append(
                ErrorDetail(
                    "$.limits.max_logical_ticks",
                    f"must be an integer from 1 to {MAX_LOGICAL_TICKS}",
                )
            )
        if _is_int(max_attempts) and _is_int(max_ticks):
            limits = PolicyLimits(max_attempts=max_attempts, max_logical_ticks=max_ticks)

    execution: ExecutionConfig | None = None
    execution_raw = config.get("execution")
    if not isinstance(execution_raw, dict):
        errors.append(ErrorDetail("$.execution", "must be an object"))
    else:
        _check_exact_keys(execution_raw, EXECUTION_KEYS, "$.execution", errors)
        require_structured = execution_raw.get("require_structured_arguments")
        deduplicate = execution_raw.get("deduplicate_effects")
        if type(require_structured) is not bool:
            errors.append(
                ErrorDetail("$.execution.require_structured_arguments", "must be a boolean")
            )
        if type(deduplicate) is not bool:
            errors.append(ErrorDetail("$.execution.deduplicate_effects", "must be a boolean"))
        if type(require_structured) is bool and type(deduplicate) is bool:
            execution = ExecutionConfig(
                require_structured_arguments=require_structured,
                deduplicate_effects=deduplicate,
            )

    if errors:
        raise SchemaValidationError("Invalid policy configuration.", details=errors)

    assert isinstance(schema_version, int)
    assert isinstance(name, str)
    assert limits is not None
    assert execution is not None
    return PolicyConfig(
        schema_version=schema_version,
        name=name,
        default_decision=Decision.DENY,
        allow=tuple(rules),
        limits=limits,
        execution=execution,
    )


def policy_config_to_dict(config: PolicyConfig) -> dict[str, JsonValue]:
    return {
        "schema_version": config.schema_version,
        "name": config.name,
        "default_decision": config.default_decision.value,
        "allow": [
            {"capability": rule.capability.value, "resources": list(rule.resources)}
            for rule in config.allow
        ],
        "limits": {
            "max_attempts": config.limits.max_attempts,
            "max_logical_ticks": config.limits.max_logical_ticks,
        },
        "execution": {
            "require_structured_arguments": config.execution.require_structured_arguments,
            "deduplicate_effects": config.execution.deduplicate_effects,
        },
    }


def revision_from_config(
    config: object,
    *,
    parent_id: str | None = None,
    provenance: str = "local",
) -> HarnessRevision:
    if not isinstance(provenance, str) or not 1 <= len(provenance) <= 128:
        raise SchemaValidationError(
            "Invalid revision provenance.",
            details=[ErrorDetail("$.provenance", "must be a string of 1 to 128 characters")],
        )
    parsed = validate_policy_config(config)
    digest = domain_digest(REVISION_DIGEST_DOMAIN, policy_config_to_dict(parsed))
    return HarnessRevision(
        revision_id=f"rev-{digest}",
        digest=digest,
        name=parsed.name,
        parent_id=parent_id,
        config=parsed,
        provenance=provenance,
    )


class PolicyEngine:
    def evaluate(
        self,
        proposal: ToolRequest,
        revision: HarnessRevision,
        context: SessionContext,
    ) -> PolicyDecision:
        policy_digest = revision.digest

        def deny(reason_code: PolicyReasonCode) -> PolicyDecision:
            return PolicyDecision(
                decision=Decision.DENY,
                rule_id=None,
                reason_code=reason_code,
                policy_digest=policy_digest,
            )

        if not isinstance(proposal, ToolRequest) or not isinstance(proposal.capability, Capability):
            return deny(PolicyReasonCode.INVALID_PROPOSAL)
        if not is_valid_resource_id(proposal.resource_id) or not is_valid_correlation_id(
            proposal.correlation_id
        ):
            return deny(PolicyReasonCode.INVALID_PROPOSAL)
        limits = revision.config.limits
        if (
            context.attempts_so_far >= limits.max_attempts
            or context.logical_tick > limits.max_logical_ticks
        ):
            return deny(PolicyReasonCode.STEP_LIMIT)
        if revision.config.execution.require_structured_arguments:
            try:
                validate_tool_request(proposal)
            except ToolValidationError:
                return deny(PolicyReasonCode.INVALID_PROPOSAL)
        matching_rules = [
            (index, rule)
            for index, rule in enumerate(revision.config.allow, start=1)
            if rule.capability == proposal.capability
        ]
        if not matching_rules:
            return deny(PolicyReasonCode.CAPABILITY_NOT_ALLOWED)
        for index, rule in matching_rules:
            if proposal.resource_id in rule.resources:
                return PolicyDecision(
                    decision=Decision.ALLOW,
                    rule_id=f"toy-allow-{index:02d}",
                    reason_code=PolicyReasonCode.EXPLICIT_ALLOW,
                    policy_digest=policy_digest,
                )
        return deny(PolicyReasonCode.RESOURCE_NOT_ALLOWED)
