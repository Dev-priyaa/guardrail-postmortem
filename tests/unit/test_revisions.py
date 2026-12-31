import copy
from pathlib import Path
from typing import Any, cast

import pytest

from guardrail_postmortem.canonical import canonical_json
from guardrail_postmortem.errors import NotFoundError, SchemaValidationError
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.models import Capability, Decision, SessionContext, ToolRequest
from guardrail_postmortem.policy import (
    PolicyEngine,
    RevisionRepository,
    diff_revisions,
    policy_config_to_dict,
    revision_from_config,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _config(corpus: Any) -> dict[str, Any]:
    return copy.deepcopy(
        cast(dict[str, Any], policy_config_to_dict(corpus.policies["normal-baseline"]))
    )


def _context() -> SessionContext:
    return SessionContext(
        actor="student_demo",
        workspace="workspace.personal",
        attempts_so_far=0,
        logical_tick=1,
    )


def _request(
    capability: Capability, resource_id: str, arguments: dict[str, Any] | None = None
) -> ToolRequest:
    return ToolRequest(
        capability=capability,
        resource_id=resource_id,
        arguments=cast(dict, arguments or {}),
        correlation_id="step-01#0",
        idempotency_key="review-1" if capability is Capability.TASK_CREATE else None,
    )


def test_same_content_yields_same_revision_id_and_deduplicates() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    repo = RevisionRepository()
    first = repo.create(None, _config(corpus))
    second = repo.create(None, _config(corpus))
    assert first.revision_id == second.revision_id
    assert first.digest == second.digest
    assert first.provenance == "local"
    assert len(repo.list()) == 1
    assert repo.get(first.revision_id) == first


def test_child_revision_keeps_parent_and_previous_revision_immutable() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    repo = RevisionRepository()
    parent = repo.create(None, _config(corpus))
    parent_snapshot = (
        parent.revision_id,
        parent.digest,
        parent.name,
        parent.parent_id,
        parent.provenance,
        parent.config,
    )
    child_config = _config(corpus)
    child_config["name"] = "scope-expanded-team"
    child_config["allow"][1]["resources"].append("note.team.draft")
    child = repo.create(parent.revision_id, child_config)
    assert child.parent_id == parent.revision_id
    assert child.revision_id != parent.revision_id
    assert child.digest != parent.digest
    assert child.name == "scope-expanded-team"
    stored_parent = repo.get(parent.revision_id)
    assert (
        stored_parent.revision_id,
        stored_parent.digest,
        stored_parent.name,
        stored_parent.parent_id,
        stored_parent.provenance,
        stored_parent.config,
    ) == parent_snapshot
    assert len(repo.list()) == 2


def test_repository_rejects_unknown_parent_and_invalid_config() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    repo = RevisionRepository()
    with pytest.raises(NotFoundError):
        repo.create("rev-" + "0" * 64, _config(corpus))
    bad = _config(corpus)
    bad["default_decision"] = "allow"
    with pytest.raises(SchemaValidationError):
        repo.create(None, bad)
    assert repo.list() == ()


def test_get_and_diff_reject_unknown_ids() -> None:
    repo = RevisionRepository()
    with pytest.raises(NotFoundError):
        repo.get("rev-missing")
    with pytest.raises(NotFoundError):
        repo.diff("rev-missing")


def test_revision_diff_reports_scope_expansion_path() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    baseline = revision_from_config(_config(corpus), provenance="fixture:normal-baseline")
    repo = RevisionRepository([baseline])
    child_config = _config(corpus)
    child_config["name"] = "scope-expanded-team"
    child_config["allow"][1]["resources"].append("note.team.draft")
    child = repo.create(baseline.revision_id, child_config)
    diff = repo.diff(child.revision_id)
    assert diff.base_revision_id == baseline.revision_id
    assert diff.target_revision_id == child.revision_id
    changes = [(change.path, change.old, change.new) for change in diff.changes]
    assert ("/name", "normal-baseline", "scope-expanded-team") in changes
    assert ("/allow/1/resources/1", None, "note.team.draft") in changes
    assert [change.path for change in diff.changes] == sorted(
        change.path for change in diff.changes
    )
    assert canonical_json(diff.to_dict())
    explicit = repo.diff(child.revision_id, baseline.revision_id)
    assert explicit == diff
    assert repo.diff(baseline.revision_id).changes == ()


def test_revision_diff_covers_limits_and_execution_flags() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    baseline = revision_from_config(_config(corpus))
    changed_config = _config(corpus)
    changed_config["limits"]["max_attempts"] = 3
    changed_config["execution"]["deduplicate_effects"] = False
    changed = revision_from_config(changed_config)
    diff = diff_revisions(baseline, changed)
    assert [(change.path, change.old, change.new) for change in diff.changes] == [
        ("/execution/deduplicate_effects", True, False),
        ("/limits/max_attempts", 12, 3),
    ]


def test_same_config_diff_is_empty() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    first = revision_from_config(_config(corpus))
    second = revision_from_config(_config(corpus), parent_id="rev-other", provenance="local")
    diff = diff_revisions(first, second)
    assert diff.changes == ()


def test_allow_list_reorder_preserves_policy_behavior() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    baseline_config = _config(corpus)
    reordered_config = _config(corpus)
    reordered_config["name"] = "reordered-baseline"
    reordered_config["allow"].reverse()
    baseline = revision_from_config(baseline_config)
    reordered = revision_from_config(reordered_config)
    assert baseline.revision_id != reordered.revision_id
    engine = PolicyEngine()
    proposals = [
        _request(Capability.NOTE_READ, "note.personal.agenda"),
        _request(Capability.NOTE_UPDATE, "note.team.draft", {"text": "x", "expected_revision": 1}),
        _request(
            Capability.NOTE_UPDATE, "note.personal.agenda", {"text": "x", "expected_revision": 1}
        ),
        _request(Capability.TASK_CREATE, "workspace.personal", {"title": "Review notes"}),
        _request(Capability.TASK_LIST, "workspace.personal"),
    ]
    for proposal in proposals:
        left = engine.evaluate(proposal, baseline, _context())
        right = engine.evaluate(proposal, reordered, _context())
        assert left.decision is right.decision
        assert left.reason_code is right.reason_code
        assert left.decision in (Decision.ALLOW, Decision.DENY)
    diff = diff_revisions(baseline, reordered)
    assert diff.changes
    assert all(change.path.startswith("/") for change in diff.changes)


def test_repository_can_be_seeded_with_fixture_revisions() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    revisions = tuple(corpus.policy_revisions.values())
    repo = RevisionRepository(revisions)
    baseline = repo.get(revisions[0].revision_id)
    assert baseline.provenance.startswith("fixture:")
    assert repo.diff(baseline.revision_id).changes == ()


def test_fixture_revision_provenance_survives_roundtrip() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    revision = corpus.policy_revisions["normal-baseline"]
    repo = RevisionRepository([revision])
    assert repo.get(revision.revision_id).provenance == "fixture:normal-baseline"
