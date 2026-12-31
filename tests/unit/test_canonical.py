import pytest

from guardrail_postmortem.canonical import (
    canonical_digest,
    canonical_json,
    domain_digest,
    stable_id,
)
from guardrail_postmortem.errors import CanonicalJSONError
from guardrail_postmortem.policy import revision_from_config


def test_canonical_json_sorts_keys_and_uses_compact_separators() -> None:
    assert canonical_json({"b": [True, None, "x"], "a": 1}) == b'{"a":1,"b":[true,null,"x"]}'


def test_key_reordering_does_not_change_digest() -> None:
    first = {"b": 2, "a": {"y": 1, "x": 2}}
    second = {"a": {"x": 2, "y": 1}, "b": 2}
    assert canonical_digest(first) == canonical_digest(second)


def test_unicode_is_encoded_as_utf8_without_ascii_escaping() -> None:
    assert canonical_json({"name": "caf\u00e9"}) == '{"name":"caf\u00e9"}'.encode()


@pytest.mark.parametrize(
    "value",
    [
        1.5,
        float("nan"),
        float("inf"),
        {1: "non-string key"},
        ("tuple",),
        {"set"},
        b"bytes",
        object(),
    ],
)
def test_canonical_json_rejects_non_json_values(value: object) -> None:
    with pytest.raises(CanonicalJSONError):
        canonical_json(value)


def test_canonical_json_rejects_lone_surrogate() -> None:
    with pytest.raises(CanonicalJSONError):
        canonical_json({"bad": "\ud800"})


def test_domain_separation_changes_digest() -> None:
    assert domain_digest("domain-a", {"x": 1}) != domain_digest("domain-b", {"x": 1})


def test_stable_id_is_deterministic_and_domain_specific() -> None:
    first = stable_id("task", "guardrail-postmortem:task-id:v1", {"key": "abc"})
    second = stable_id("task", "guardrail-postmortem:task-id:v1", {"key": "abc"})
    other = stable_id("task", "guardrail-postmortem:task-id:v2", {"key": "abc"})
    assert first == second
    assert first != other
    assert first.startswith("task-")
    assert len(first) < 128


def test_changing_one_permission_changes_revision_digest(
    baseline_policy_dict: object,
) -> None:
    assert callable(baseline_policy_dict)
    baseline = baseline_policy_dict()
    changed = baseline_policy_dict()
    changed["allow"] = [
        {
            "capability": "note.read",
            "resources": ["note.personal.agenda", "note.team.draft"],
        },
        {
            "capability": "note.update",
            "resources": ["note.personal.agenda", "note.team.draft"],
        },
        {"capability": "task.create", "resources": ["workspace.personal"]},
        {"capability": "task.list", "resources": ["workspace.personal"]},
    ]
    first = revision_from_config(baseline)
    second = revision_from_config(changed)
    assert first.digest != second.digest
    assert first.revision_id != second.revision_id


def test_same_policy_content_yields_same_revision_id(
    baseline_policy_dict: object,
) -> None:
    assert callable(baseline_policy_dict)
    first = revision_from_config(baseline_policy_dict(), parent_id=None, provenance="fixture")
    second = revision_from_config(
        baseline_policy_dict(), parent_id="rev-parent", provenance="local"
    )
    assert first.revision_id == second.revision_id
    assert first.digest == second.digest
    assert second.parent_id == "rev-parent"
