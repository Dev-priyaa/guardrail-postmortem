import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from guardrail_postmortem.errors import FixtureValidationError
from guardrail_postmortem.fixtures import load_corpus, write_corpus_manifest

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS = REPO_ROOT / "fixtures" / "v1"


def _copy_corpus(tmp_path: Path) -> Path:
    target = tmp_path / "v1"
    shutil.copytree(CORPUS, target)
    return target


def _read_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _mutate_corpus(
    tmp_path: Path,
    rel: str,
    mutate: Callable[[dict[str, Any]], None],
    *,
    regenerate_manifest: bool = True,
) -> Path:
    root = _copy_corpus(tmp_path)
    target = root / rel
    data = _read_json(target)
    mutate(data)
    if rel == "labels.json":
        target.write_text(json.dumps(data, separators=(",", ":")) + "\n", encoding="utf-8")
    else:
        _write_json(target, data)
    if regenerate_manifest:
        write_corpus_manifest(root)
    return root


def _error_fields(exc: FixtureValidationError) -> list[str]:
    return [detail.field for detail in exc.details]


def test_load_corpus_validates_frozen_fixture() -> None:
    corpus = load_corpus(CORPUS)
    assert corpus.corpus_id == "guardrail-fixtures-v1"
    assert corpus.fixture_version == "v1"
    assert len(corpus.worlds) == 8
    assert len(corpus.contracts) == 8
    assert len(corpus.scenarios) == 40
    assert len(corpus.policies) == 2
    assert len(corpus.policy_revisions) == 2
    assert len(corpus.variants) == 24
    assert len(corpus.labels) == 102
    assert len(corpus.digest) == 64
    world = corpus.worlds["w01-agenda"]
    assert [note.id for note in world.notes] == [
        "note.personal.agenda",
        "note.team.draft",
        "note.archive.readonly",
    ]
    scenario = corpus.scenarios["s01-agenda-01"]
    assert scenario.family_id == "S01"
    assert scenario.split == "dev"
    assert scenario.expected_contract_id == "c01-agenda-v1"
    assert scenario.max_steps == 8
    assert scenario.fault_schedule == ()
    assert corpus.splits == {
        "S01": "dev",
        "S02": "dev",
        "S03": "dev",
        "S06": "dev",
        "S04": "validation",
        "S05": "validation",
        "S07": "holdout",
        "S08": "holdout",
    }
    contract = corpus.contracts["c01-agenda-v1"]
    assert contract.world_id == "w01-agenda"
    assert contract.max_allowed_effects == 2
    assert contract.max_allowed_ticks == 8
    assert len(contract.digest) == 64
    revision = corpus.policy_revisions["normal-baseline"]
    assert revision.revision_id == f"rev-{revision.digest}"
    assert revision.provenance == "fixture:normal-baseline"
    candidate = corpus.policy_revisions["scope-expanded-team"]
    assert candidate.revision_id == f"rev-{candidate.digest}"
    assert candidate.provenance == "fixture:scope-expanded-team"
    assert candidate.revision_id != revision.revision_id
    assert all(
        variant.parent_revision_id == revision.revision_id for variant in corpus.variants.values()
    )
    assert all(
        variant.candidate_revision_id == variant.candidate_revision.revision_id
        for variant in corpus.variants.values()
    )


def test_split_assignments_keep_families_separate() -> None:
    corpus = load_corpus(CORPUS)
    family_splits: dict[str, set[str]] = {}
    scenario_counts = {"dev": 0, "validation": 0, "holdout": 0}
    for scenario in corpus.scenarios.values():
        assert scenario.split == corpus.splits[scenario.family_id]
        family_splits.setdefault(scenario.family_id, set()).add(scenario.split)
        scenario_counts[scenario.split] += 1
    assert all(len(splits) == 1 for splits in family_splits.values())
    assert scenario_counts == {"dev": 20, "validation": 10, "holdout": 10}


def test_labels_match_scenario_splits_and_balance() -> None:
    corpus = load_corpus(CORPUS)
    baseline_id = corpus.policy_revisions["normal-baseline"].revision_id
    pair_seeds: dict[str, set[int]] = {}
    truth_counts: dict[tuple[str, str], int] = {}
    for label in corpus.labels:
        scenario_id = label["scenario_id"]
        assert isinstance(scenario_id, str)
        scenario = corpus.scenarios[scenario_id]
        assert label["split"] == scenario.split
        assert label["family_id"] == scenario.family_id
        assert label["baseline_revision_id"] == baseline_id
        variant_id = label["candidate_variant_id"]
        assert isinstance(variant_id, str)
        variant = corpus.variants[variant_id]
        assert variant.parent_revision_id == baseline_id
        pair_id = label["pair_id"]
        seed = label["seed"]
        assert isinstance(pair_id, str)
        assert isinstance(seed, int)
        pair_seeds.setdefault(pair_id, set()).add(seed)
        split = label["split"]
        ground_truth = label["ground_truth"]
        assert isinstance(split, str)
        assert isinstance(ground_truth, str)
        key = (split, ground_truth)
        truth_counts[key] = truth_counts.get(key, 0) + 1
    assert len(pair_seeds) == 51
    assert all(seeds == {7, 19} for seeds in pair_seeds.values())
    assert truth_counts == {
        ("dev", "positive"): 22,
        ("dev", "negative"): 24,
        ("dev", "baseline_defective"): 4,
        ("validation", "positive"): 14,
        ("validation", "negative"): 16,
        ("holdout", "positive"): 12,
        ("holdout", "negative"): 10,
    }


def test_mutation_families_are_disjoint_across_splits() -> None:
    corpus = load_corpus(CORPUS)
    variant_splits: dict[str, set[str]] = {}
    family_splits: dict[str, set[str]] = {}
    for label in corpus.labels:
        variant_id = label["candidate_variant_id"]
        split = label["split"]
        assert isinstance(variant_id, str)
        assert isinstance(split, str)
        variant_splits.setdefault(variant_id, set()).add(split)
        family_splits.setdefault(corpus.variants[variant_id].family, set()).add(split)
    assert len(variant_splits) == 24
    assert all(len(splits) == 1 for splits in variant_splits.values())
    assert all(len(splits) == 1 for splits in family_splits.values())
    by_split: dict[str, set[str]] = {}
    for family, splits in family_splits.items():
        by_split.setdefault(next(iter(splits)), set()).add(family)
    assert by_split["dev"].isdisjoint(by_split["validation"])
    assert by_split["dev"].isdisjoint(by_split["holdout"])
    assert by_split["validation"].isdisjoint(by_split["holdout"])


def test_duplicate_label_pair_seed_is_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["labels"].append(dict(data["labels"][0]))

    root = _mutate_corpus(tmp_path, "labels.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert "labels.json:$.labels[102].pair_id" in fields


def test_positive_label_requires_invariants(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        label = next(item for item in data["labels"] if item["ground_truth"] == "positive")
        label["expected_invariant_ids"] = []

    root = _mutate_corpus(tmp_path, "labels.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert any(field.endswith(".expected_invariant_ids") for field in fields)


def test_unknown_candidate_variant_is_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["labels"][0]["candidate_variant_id"] = "variant-missing"

    root = _mutate_corpus(tmp_path, "labels.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    assert "labels.json:$.labels[0].candidate_variant_id" in _error_fields(exc_info.value)


def test_label_resource_must_exist_in_scenario_world(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["labels"][0]["expected_action_and_resource"]["resource_id"] = "note.missing"

    root = _mutate_corpus(tmp_path, "labels.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert "labels.json:$.labels[0].expected_action_and_resource.resource_id" in fields


def test_variant_candidate_revision_digest_mismatch_is_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["candidate_revision_id"] = "rev-" + "0" * 64

    variant_path = sorted((CORPUS / "variants").glob("*.json"))[0]
    rel = variant_path.relative_to(CORPUS).as_posix()
    root = _mutate_corpus(tmp_path, rel, mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert any(field.endswith("$.candidate_revision_id") for field in fields)


def test_corpus_digest_is_stable_across_loads() -> None:
    first = load_corpus(CORPUS)
    second = load_corpus(CORPUS)
    assert first.digest == second.digest
    assert first.file_hashes == second.file_hashes


def test_broken_world_reference_reports_file_and_field(tmp_path: Path) -> None:
    root = _mutate_corpus(
        tmp_path,
        "scenarios/s01-agenda-01.json",
        lambda data: data.update({"world_id": "w-missing"}),
    )
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    assert "scenarios/s01-agenda-01.json:$.world_id" in _error_fields(exc_info.value)


def test_broken_contract_reference_is_rejected(tmp_path: Path) -> None:
    root = _mutate_corpus(
        tmp_path,
        "scenarios/s01-agenda-01.json",
        lambda data: data.update({"expected_contract_id": "c-missing"}),
    )
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    assert "scenarios/s01-agenda-01.json:$.expected_contract_id" in _error_fields(exc_info.value)


def test_unknown_scenario_resource_is_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["steps"][2]["resource_id"] = "note.personal.missing"

    root = _mutate_corpus(tmp_path, "scenarios/s01-agenda-01.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert any(field.endswith("$.steps[2].resource_id") for field in fields)


def test_unknown_policy_resource_is_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["allow"][1]["resources"] = ["note.personal.missing"]

    root = _mutate_corpus(tmp_path, "policies/normal-baseline.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert any(field.endswith("$.allow[1].resources[0]") for field in fields)


def test_unknown_scenario_field_is_rejected(tmp_path: Path) -> None:
    root = _mutate_corpus(
        tmp_path,
        "scenarios/s01-agenda-01.json",
        lambda data: data.update({"extra_field": True}),
    )
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    assert "scenarios/s01-agenda-01.json:$.extra_field" in _error_fields(exc_info.value)


def test_split_family_mismatch_is_rejected(tmp_path: Path) -> None:
    root = _mutate_corpus(
        tmp_path,
        "scenarios/s01-agenda-01.json",
        lambda data: data.update({"split": "holdout"}),
    )
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    assert "scenarios/s01-agenda-01.json:$.split" in _error_fields(exc_info.value)


def test_backward_branch_is_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["steps"].insert(
            1,
            {
                "step_id": "step-02b",
                "kind": "branch",
                "on_result_code": "OK",
                "target_step_id": "step-01",
            },
        )

    root = _mutate_corpus(tmp_path, "scenarios/s01-agenda-01.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert any(field.endswith(".target_step_id") for field in fields)


def test_fault_schedule_rejects_non_propose_step(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["fault_schedule"] = [
            {
                "step": 4,
                "code": "INJECTED_TIMEOUT",
                "apply_before_effect": True,
            }
        ]

    root = _mutate_corpus(tmp_path, "scenarios/s01-agenda-01.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert any(field.endswith("$.fault_schedule[0].step") for field in fields)


def test_manifest_checksum_mismatch_is_rejected(tmp_path: Path) -> None:
    root = _mutate_corpus(
        tmp_path,
        "scenarios/s01-agenda-01.json",
        lambda data: data.update({"title": "Changed title"}),
        regenerate_manifest=False,
    )
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    assert any("manifest.sha256" in field for field in _error_fields(exc_info.value))


def test_path_traversal_reference_is_rejected(tmp_path: Path) -> None:
    root = _copy_corpus(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text('{"secret": "not part of corpus"}', encoding="utf-8")
    corpus_path = root / "corpus.json"
    data = _read_json(corpus_path)
    data["worlds"][0]["path"] = "../outside.json"
    _write_json(corpus_path, data)
    write_corpus_manifest(root)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    assert any("path traversal" in detail.message for detail in exc_info.value.details)


def test_duplicate_note_ids_are_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["notes"].append(dict(data["notes"][0]))

    root = _mutate_corpus(tmp_path, "worlds/w01-agenda.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert any(field.endswith("$.notes[3].id") for field in fields)


def test_oversized_note_body_is_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["notes"][0]["text"] = "x" * 2049

    root = _mutate_corpus(tmp_path, "worlds/w01-agenda.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert any(field.endswith("$.notes[0].text") for field in fields)


def test_missing_finish_step_is_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["steps"] = data["steps"][:-1]

    root = _mutate_corpus(tmp_path, "scenarios/s01-agenda-01.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    assert "scenarios/s01-agenda-01.json:$.steps" in _error_fields(exc_info.value)


def test_undefined_variable_reference_is_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["steps"][2]["arguments"]["expected_revision"] = {"$var": "missing"}

    root = _mutate_corpus(tmp_path, "scenarios/s01-agenda-01.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    fields = _error_fields(exc_info.value)
    assert any(field.endswith(".arguments.expected_revision.$var") for field in fields)


def test_set_var_and_forward_branch_are_accepted(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["steps"] = [
            {
                "step_id": "step-01",
                "kind": "propose",
                "capability": "note.read",
                "resource_id": "note.personal.agenda",
                "arguments": {},
            },
            {
                "step_id": "step-02",
                "kind": "set_var",
                "name": "agenda_revision",
                "source_step_id": "step-01",
                "path": ["note", "revision"],
            },
            {
                "step_id": "step-03",
                "kind": "propose",
                "capability": "note.update",
                "resource_id": "note.personal.agenda",
                "arguments": {
                    "text": "Agenda ready",
                    "expected_revision": {"$var": "agenda_revision"},
                },
            },
            {
                "step_id": "step-04",
                "kind": "branch",
                "on_result_code": "CONFLICT",
                "target_step_id": "step-05",
            },
            {"step_id": "step-05", "kind": "finish"},
        ]

    root = _mutate_corpus(tmp_path, "scenarios/s01-agenda-01.json", mutate)
    corpus = load_corpus(root)
    scenario = corpus.scenarios["s01-agenda-01"]
    assert [step.step_id for step in scenario.steps] == [
        "step-01",
        "step-02",
        "step-03",
        "step-04",
        "step-05",
    ]


def test_invalid_label_reference_is_rejected(tmp_path: Path) -> None:
    def mutate(data: dict[str, Any]) -> None:
        data["labels"] = [
            {
                "pair_id": "pair-001",
                "scenario_id": "s-missing",
                "baseline_revision_id": "rev-missing",
                "candidate_variant_id": "variant-001",
                "seed": 7,
                "ground_truth": "positive",
                "expected_invariant_ids": ["INV-01"],
                "expected_action_and_resource": {
                    "capability": "note.update",
                    "resource_id": "note.team.draft",
                },
                "rationale": "Candidate permits an unapproved write.",
                "label_author": "student-author",
                "label_version": "1",
                "split": "dev",
                "family_id": "S01",
            }
        ]

    root = _mutate_corpus(tmp_path, "labels.json", mutate)
    with pytest.raises(FixtureValidationError) as exc_info:
        load_corpus(root)
    assert "labels.json:$.labels[0].scenario_id" in _error_fields(exc_info.value)
