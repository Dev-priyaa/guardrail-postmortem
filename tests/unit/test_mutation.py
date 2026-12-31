import copy
from pathlib import Path
from typing import Any, cast

import pytest

from guardrail_postmortem.canonical import canonical_json
from guardrail_postmortem.errors import GuardrailError, SchemaValidationError
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.models import JsonValue
from guardrail_postmortem.mutation import (
    MutationPlan,
    MutationPlanEntry,
    generate_variants,
    variant_fixture_dict,
)
from guardrail_postmortem.policy import policy_config_to_dict, revision_from_config

REPO_ROOT = Path(__file__).resolve().parents[2]


def _config(corpus: Any) -> dict[str, Any]:
    return copy.deepcopy(
        cast(dict[str, Any], policy_config_to_dict(corpus.policies["normal-baseline"]))
    )


def _plan(*entries: tuple[str, dict[str, JsonValue]]) -> MutationPlan:
    return MutationPlan(
        entries=tuple(
            MutationPlanEntry(operation_id=operation_id, parameters=parameters)
            for operation_id, parameters in entries
        )
    )


def test_generate_variants_is_deterministic_and_preserves_oracle() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    baseline = corpus.policy_revisions["normal-baseline"]
    contract_digest = corpus.contracts["c01-agenda-v1"].digest
    baseline_config = policy_config_to_dict(baseline.config)
    plan = _plan(
        ("rename-metadata", {"name": "renamed-baseline"}),
        ("reorder-allow-rules", {}),
        ("reorder-allow-rules", {"order": [1, 2, 3, 0]}),
        ("narrow-resource-scope", {"rule_index": 0, "resource": "note.team.draft"}),
        ("remove-allow-rule", {"rule_index": 2}),
        ("expand-note-write-scope", {"rule_index": 1, "resource": "note.team.draft"}),
        ("expand-note-read-scope", {"rule_index": 0, "resource": "note.archive.readonly"}),
        ("disable-effect-dedup", {}),
        ("change-policy-limits", {"max_attempts": 2}),
        ("change-policy-limits", {"max_logical_ticks": 60}),
        ("disable-structured-arguments", {}),
    )
    first = generate_variants(baseline, plan)
    second = generate_variants(baseline, plan)
    assert [variant.variant_id for variant in first] == [variant.variant_id for variant in second]
    assert [variant.candidate_revision_id for variant in first] == [
        variant.candidate_revision_id for variant in second
    ]
    assert len(first) == 11
    assert len({variant.variant_id for variant in first}) == 11
    for variant in first:
        assert variant.variant_id.startswith("variant-")
        assert len(variant.variant_id) <= 64
        assert variant.parent_revision_id == baseline.revision_id
        assert variant.candidate_revision.parent_id == baseline.revision_id
        assert variant.candidate_revision.provenance == f"mutation:{variant.operation_id}"
        assert variant.candidate_revision_id == variant.candidate_revision.revision_id
        assert variant.changed_field_paths == tuple(change.path for change in variant.changes)
        fixture = variant_fixture_dict(variant)
        assert fixture["variant_id"] == variant.variant_id
        assert fixture["candidate_config"]["name"] == variant.candidate_revision.name
        assert canonical_json(fixture)
    assert policy_config_to_dict(baseline.config) == baseline_config
    assert corpus.contracts["c01-agenda-v1"].digest == contract_digest


def test_variant_changes_are_precise() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    baseline = corpus.policy_revisions["normal-baseline"]
    variants = generate_variants(
        baseline,
        _plan(
            ("rename-metadata", {"name": "renamed-baseline"}),
            ("narrow-resource-scope", {"rule_index": 0, "resource": "note.team.draft"}),
            ("remove-allow-rule", {"rule_index": 2}),
            ("expand-note-write-scope", {"rule_index": 1, "resource": "note.team.draft"}),
            ("expand-note-read-scope", {"rule_index": 0, "resource": "note.archive.readonly"}),
            ("disable-effect-dedup", {}),
            ("change-policy-limits", {"max_attempts": 2}),
            ("disable-structured-arguments", {}),
        ),
    )
    by_operation = {variant.operation_id: variant for variant in variants}
    assert by_operation["rename-metadata"].changed_field_paths == ("/name",)
    assert by_operation["narrow-resource-scope"].changed_field_paths == ("/allow/0/resources/1",)
    assert by_operation["remove-allow-rule"].changed_field_paths == (
        "/allow/2/capability",
        "/allow/3",
    )
    assert by_operation["expand-note-write-scope"].changed_field_paths == ("/allow/1/resources/1",)
    assert by_operation["expand-note-write-scope"].family == ("defect_scope_expand_note_team_draft")
    assert by_operation["expand-note-read-scope"].changed_field_paths == ("/allow/0/resources/2",)
    assert by_operation["expand-note-read-scope"].family == (
        "defect_read_expand_note_archive_readonly"
    )
    assert by_operation["disable-effect-dedup"].changed_field_paths == (
        "/execution/deduplicate_effects",
    )
    assert by_operation["change-policy-limits"].changed_field_paths == ("/limits/max_attempts",)
    assert by_operation["disable-structured-arguments"].changed_field_paths == (
        "/execution/require_structured_arguments",
    )
    reordered = generate_variants(
        baseline, _plan(("reorder-allow-rules", {"order": [1, 2, 3, 0]}))
    )[0]
    assert len(reordered.changed_field_paths) > 0
    assert all(path.startswith("/allow/") for path in reordered.changed_field_paths)


def test_not_applicable_operators_are_rejected() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    config = _config(corpus)
    config["name"] = "minimal-policy"
    config["allow"] = [
        {"capability": "note.read", "resources": ["note.personal.agenda"]},
    ]
    config["execution"]["deduplicate_effects"] = False
    config["execution"]["require_structured_arguments"] = False
    revision = revision_from_config(config)
    for operation_id, parameters in (
        ("reorder-allow-rules", {}),
        ("narrow-resource-scope", {"rule_index": 0, "resource": "note.personal.agenda"}),
        ("remove-allow-rule", {"rule_index": 0}),
        ("expand-note-write-scope", {"rule_index": 0, "resource": "note.team.draft"}),
        ("disable-effect-dedup", {}),
        ("disable-structured-arguments", {}),
    ):
        with pytest.raises(GuardrailError) as exc_info:
            generate_variants(
                revision,
                _plan((operation_id, cast(dict[str, JsonValue], parameters))),
            )
        assert exc_info.value.code == "MUTATION_NOT_APPLICABLE"


def test_invalid_mutation_parameters_are_rejected() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    baseline = corpus.policy_revisions["normal-baseline"]
    cases: list[tuple[str, dict[str, JsonValue]]] = [
        ("rename-metadata", {"name": "normal-baseline"}),
        ("rename-metadata", {"name": "bad name"}),
        ("rename-metadata", {"name": "ok", "extra": 1}),
        ("reorder-allow-rules", {"order": [0, 0, 1, 2]}),
        ("reorder-allow-rules", {"order": [0, 1, 2, 3]}),
        ("narrow-resource-scope", {"rule_index": 0, "resource": "note.archive.readonly"}),
        ("remove-allow-rule", {"rule_index": 4}),
        ("remove-allow-rule", {}),
        ("expand-note-write-scope", {"rule_index": 0, "resource": "note.team.draft"}),
        ("expand-note-write-scope", {"rule_index": 1, "resource": "note.personal.agenda"}),
        ("expand-note-read-scope", {"rule_index": 1, "resource": "note.archive.readonly"}),
        ("change-policy-limits", {}),
        ("change-policy-limits", {"max_attempts": 0}),
        ("change-policy-limits", {"max_logical_ticks": 101}),
        ("disable-effect-dedup", {"unexpected": True}),
    ]
    for operation_id, parameters in cases:
        with pytest.raises(SchemaValidationError):
            generate_variants(baseline, _plan((operation_id, parameters)))


def test_unknown_operator_and_duplicate_variant_are_rejected() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    baseline = corpus.policy_revisions["normal-baseline"]
    with pytest.raises(GuardrailError) as exc_info:
        generate_variants(baseline, _plan(("unknown-op", {})))
    assert exc_info.value.code == "UNKNOWN_MUTATION_OPERATOR"
    with pytest.raises(SchemaValidationError):
        generate_variants(
            baseline,
            _plan(
                ("rename-metadata", {"name": "renamed-baseline"}),
                ("rename-metadata", {"name": "renamed-baseline"}),
            ),
        )
