from collections.abc import Callable

import pytest

from guardrail_postmortem.canonical import domain_digest
from guardrail_postmortem.errors import SchemaValidationError
from guardrail_postmortem.models import Capability, Decision
from guardrail_postmortem.policy import (
    REVISION_DIGEST_DOMAIN,
    policy_config_to_dict,
    revision_from_config,
    validate_policy_config,
)


def test_valid_baseline_policy_is_accepted(
    baseline_policy_dict: Callable[[], dict[str, object]],
) -> None:
    config = validate_policy_config(baseline_policy_dict())
    assert config.name == "normal-baseline"
    assert config.default_decision is Decision.DENY
    assert config.allow[0].capability is Capability.NOTE_READ
    assert config.limits.max_attempts == 12
    assert config.execution.deduplicate_effects is True


def test_policy_config_digest_matches_domain_digest(
    baseline_policy_dict: Callable[[], dict[str, object]],
) -> None:
    config = validate_policy_config(baseline_policy_dict())
    expected = domain_digest(REVISION_DIGEST_DOMAIN, policy_config_to_dict(config))
    revision = revision_from_config(baseline_policy_dict())
    assert revision.digest == expected
    assert revision.revision_id == f"rev-{expected}"


@pytest.mark.parametrize(
    ("mutate", "expected_field"),
    [
        (lambda c: c.update({"default_decision": "allow"}), "$.default_decision"),
        (lambda c: c.update({"schema_version": 2}), "$.schema_version"),
        (lambda c: c.update({"extra": True}), "$.extra"),
        (lambda c: c.pop("limits"), "$.limits"),
        (
            lambda c: c["allow"][0].update({"capability": "note.delete"}),
            "$.allow[0].capability",
        ),
        (
            lambda c: c["allow"][0].update({"resources": ["../note.team.draft"]}),
            "$.allow[0].resources[0]",
        ),
        (
            lambda c: c["allow"][0]["resources"].append("note.team.draft"),
            "$.allow[0].resources[2]",
        ),
        (lambda c: c["limits"].update({"max_attempts": 0}), "$.limits.max_attempts"),
        (lambda c: c["limits"].update({"max_logical_ticks": 101}), "$.limits.max_logical_ticks"),
        (
            lambda c: c["execution"].update({"deduplicate_effects": "yes"}),
            "$.execution.deduplicate_effects",
        ),
    ],
)
def test_invalid_policy_config_reports_field_errors(
    baseline_policy_dict: Callable[[], dict[str, object]],
    mutate: Callable[[dict[str, object]], object],
    expected_field: str,
) -> None:
    config = baseline_policy_dict()
    mutate(config)
    with pytest.raises(SchemaValidationError) as exc_info:
        validate_policy_config(config)
    fields = [detail.field for detail in exc_info.value.details]
    assert expected_field in fields


def test_non_object_policy_is_rejected() -> None:
    with pytest.raises(SchemaValidationError):
        validate_policy_config(["not", "an", "object"])


def test_policy_config_rejects_float_limits(
    baseline_policy_dict: Callable[[], dict[str, object]],
) -> None:
    config = baseline_policy_dict()
    config["limits"] = {"max_attempts": 12.0, "max_logical_ticks": 30}
    with pytest.raises(SchemaValidationError):
        validate_policy_config(config)
