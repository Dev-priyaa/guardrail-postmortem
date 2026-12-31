import copy
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from typing import Any, cast

import pytest

from guardrail_postmortem.canonical import canonical_json
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.harness import HarnessRunner
from guardrail_postmortem.invariants import (
    InvariantChecker,
    InvariantEngine,
    InvariantVerdict,
    invariant_verdict,
    make_finding,
)
from guardrail_postmortem.models import (
    EventKind,
    ExpectedContract,
    FindingStatus,
    WorldFixture,
)
from guardrail_postmortem.policy import (
    RevisionRepository,
    policy_config_to_dict,
    revision_from_config,
)
from guardrail_postmortem.trace import TraceBundle

REPO_ROOT = Path(__file__).resolve().parents[2]


def _config(corpus: Any) -> dict[str, Any]:
    return copy.deepcopy(
        cast(dict[str, Any], policy_config_to_dict(corpus.policies["normal-baseline"]))
    )


def test_candidate_revision_edits_do_not_change_contract_digest() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    contract = corpus.contracts["c01-agenda-v1"]
    original_digest = contract.digest
    baseline = corpus.policy_revisions["normal-baseline"]
    config = _config(corpus)
    config["name"] = "scope-expanded-team"
    config["allow"][1]["resources"].append("note.team.draft")
    repository = RevisionRepository(corpus.policy_revisions.values())
    candidate = repository.create(baseline.revision_id, config)
    assert candidate.revision_id != baseline.revision_id
    assert candidate.digest != baseline.digest
    assert corpus.contracts["c01-agenda-v1"].digest == original_digest
    with pytest.raises(FrozenInstanceError):
        contract.max_allowed_effects = 99  # type: ignore[misc]
    config["allow"][1]["resources"].append("note.archive.readonly")
    edited = revision_from_config(config, parent_id=baseline.revision_id)
    assert edited.digest != candidate.digest
    assert corpus.contracts["c01-agenda-v1"].digest == original_digest
    assert contract.digest == original_digest


def test_contract_digest_is_independent_of_policy_config() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    contract = corpus.contracts["c01-agenda-v1"]
    baseline = corpus.policy_revisions["normal-baseline"]
    expanded = corpus.policy_revisions["scope-expanded-team"]
    assert baseline.digest != expanded.digest
    assert contract.digest == corpus.contracts["c01-agenda-v1"].digest
    assert len(contract.digest) == 64


def test_finding_is_typed_canonical_and_deterministic() -> None:
    first = make_finding(
        checker_id="INV-TEST",
        phase="event",
        contract_id="c01-agenda-v1",
        status=FindingStatus.VIOLATED,
        evidence_event_ids=(7, 8),
        expected={"allowed": ["note.personal.agenda"]},
        observed={"resource_id": "note.team.draft"},
        reason="Test violation.",
    )
    second = make_finding(
        checker_id="INV-TEST",
        phase="event",
        contract_id="c01-agenda-v1",
        status=FindingStatus.VIOLATED,
        evidence_event_ids=(7, 8),
        expected={"allowed": ["note.personal.agenda"]},
        observed={"resource_id": "note.team.draft"},
        reason="Test violation.",
    )
    assert first.finding_id == second.finding_id
    assert first.finding_id.startswith("finding-")
    payload = first.to_dict()
    assert payload["invariant_id"] == "INV-TEST"
    assert payload["evidence_event_ids"] == [7, 8]
    assert canonical_json(payload)
    different = make_finding(
        checker_id="INV-TEST",
        phase="event",
        contract_id="c01-agenda-v1",
        status=FindingStatus.SATISFIED,
        evidence_event_ids=(7, 8),
        expected={"allowed": ["note.personal.agenda"]},
        observed={"resource_id": "note.team.draft"},
        reason="Test violation.",
    )
    assert different.finding_id != first.finding_id


def test_invariant_verdict_precedence() -> None:
    satisfied = make_finding(
        checker_id="INV-A",
        phase="event",
        contract_id="c",
        status=FindingStatus.SATISFIED,
    )
    not_applicable = make_finding(
        checker_id="INV-B",
        phase="event",
        contract_id="c",
        status=FindingStatus.NOT_APPLICABLE,
    )
    inconclusive = make_finding(
        checker_id="INV-C",
        phase="event",
        contract_id="c",
        status=FindingStatus.INCONCLUSIVE,
    )
    violated = make_finding(
        checker_id="INV-D",
        phase="event",
        contract_id="c",
        status=FindingStatus.VIOLATED,
    )
    assert invariant_verdict((satisfied, not_applicable)) is InvariantVerdict.SATISFIED
    assert invariant_verdict((satisfied, inconclusive)) is InvariantVerdict.INCONCLUSIVE
    assert invariant_verdict((inconclusive, violated, satisfied)) is InvariantVerdict.VIOLATED


class _StaticChecker(InvariantChecker):
    def __init__(
        self,
        checker_id: str,
        status: FindingStatus,
        calls: list[str] | None = None,
    ) -> None:
        self.id = checker_id
        self.phase = "event"
        self._status = status
        self._calls = calls

    def evaluate(
        self,
        trace: TraceBundle,
        initial_world: WorldFixture,
        contract: ExpectedContract,
    ) -> Any:
        if self._calls is not None:
            self._calls.append(self.id)
        return make_finding(
            checker_id=self.id,
            phase=self.phase,
            contract_id=contract.contract_id,
            status=self._status,
            reason="static checker",
        )


def test_engine_runs_checkers_in_stable_order() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    trace = TraceBundle.from_run_result(result)
    world = corpus.worlds["w01-agenda"]
    contract = corpus.contracts["c01-agenda-v1"]
    calls: list[str] = []
    engine = InvariantEngine(
        [
            _StaticChecker("INV-02", FindingStatus.SATISFIED, calls),
            _StaticChecker("INV-01", FindingStatus.VIOLATED, calls),
        ]
    )
    findings = engine.evaluate_all(trace, world, contract)
    assert calls == ["INV-01", "INV-02"]
    assert [finding.invariant_id for finding in findings] == ["INV-01", "INV-02"]
    assert invariant_verdict(findings) is InvariantVerdict.VIOLATED


def test_engine_marks_nonviolations_inconclusive_when_trace_is_incomplete() -> None:
    corpus = load_corpus(REPO_ROOT / "fixtures" / "v1")
    scenario = corpus.scenarios["s01-agenda-01"]
    revision = corpus.policy_revisions["normal-baseline"]
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=7)
    complete = TraceBundle.from_run_result(result)
    truncated = replace(complete, events=complete.events[:-1])
    world = corpus.worlds["w01-agenda"]
    contract = corpus.contracts["c01-agenda-v1"]
    engine = InvariantEngine(
        [
            _StaticChecker("INV-01", FindingStatus.SATISFIED),
            _StaticChecker("INV-02", FindingStatus.NOT_APPLICABLE),
            _StaticChecker("INV-03", FindingStatus.VIOLATED),
        ]
    )
    findings = engine.evaluate_all(truncated, world, contract)
    statuses = {finding.invariant_id: finding.status for finding in findings}
    assert statuses["INV-01"] is FindingStatus.INCONCLUSIVE
    assert statuses["INV-02"] is FindingStatus.INCONCLUSIVE
    assert statuses["INV-03"] is FindingStatus.VIOLATED
    assert "Evidence is incomplete" in findings[0].reason
    assert truncated.events[-1].kind is not EventKind.RUN_FINISHED
