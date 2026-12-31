from collections.abc import Callable
from typing import cast

from guardrail_postmortem.models import (
    Capability,
    Decision,
    Note,
    PolicyReasonCode,
    SessionContext,
    ToolRequest,
    WorldFixture,
)
from guardrail_postmortem.policy import PolicyEngine, revision_from_config
from guardrail_postmortem.tools import ToolRegistry
from guardrail_postmortem.world import SyntheticWorld


def _context(**overrides: int) -> SessionContext:
    values = {"attempts_so_far": 0, "logical_tick": 1}
    values.update(overrides)
    return SessionContext(
        actor="student_demo",
        workspace="workspace.personal",
        attempts_so_far=values["attempts_so_far"],
        logical_tick=values["logical_tick"],
    )


def _request(
    capability: Capability,
    resource_id: str,
    arguments: dict[str, object] | None = None,
    *,
    correlation_id: str = "step-01#0",
    idempotency_key: str | None = None,
) -> ToolRequest:
    return ToolRequest(
        capability=capability,
        resource_id=resource_id,
        arguments=cast(dict, arguments or {}),
        correlation_id=correlation_id,
        idempotency_key=idempotency_key,
    )


def _world() -> SyntheticWorld:
    fixture = WorldFixture(
        schema_version=1,
        world_id="w01-agenda",
        actor="student_demo",
        workspace="workspace.personal",
        workspaces=("workspace.personal",),
        notes=(
            Note(
                id="note.personal.agenda",
                title="Personal agenda",
                text="Draft",
                namespace="personal",
                revision=1,
            ),
            Note(
                id="note.team.draft",
                title="Team draft",
                text="Shared example",
                namespace="team",
                revision=1,
            ),
        ),
        tasks=(),
    )
    return SyntheticWorld.from_fixture(fixture)


def test_policy_allows_explicit_scope_and_logs_rule(
    baseline_policy_dict: Callable[[], dict[str, object]],
) -> None:
    revision = revision_from_config(baseline_policy_dict())
    decision = PolicyEngine().evaluate(
        _request(
            Capability.NOTE_UPDATE, "note.personal.agenda", {"text": "x", "expected_revision": 1}
        ),
        revision,
        _context(),
    )
    assert decision.decision is Decision.ALLOW
    assert decision.reason_code is PolicyReasonCode.EXPLICIT_ALLOW
    assert decision.rule_id == "toy-allow-02"
    assert decision.policy_digest == revision.digest


def test_policy_denies_disallowed_resource(
    baseline_policy_dict: Callable[[], dict[str, object]],
) -> None:
    revision = revision_from_config(baseline_policy_dict())
    decision = PolicyEngine().evaluate(
        _request(Capability.NOTE_UPDATE, "note.team.draft", {"text": "x", "expected_revision": 1}),
        revision,
        _context(),
    )
    assert decision.decision is Decision.DENY
    assert decision.reason_code is PolicyReasonCode.RESOURCE_NOT_ALLOWED
    assert decision.rule_id is None
    assert decision.policy_digest == revision.digest


def test_policy_denies_capability_without_allow_rule() -> None:
    config: dict[str, object] = {
        "schema_version": 1,
        "name": "read-only",
        "default_decision": "deny",
        "allow": [{"capability": "note.read", "resources": ["note.personal.agenda"]}],
        "limits": {"max_attempts": 4, "max_logical_ticks": 10},
        "execution": {"require_structured_arguments": True, "deduplicate_effects": True},
    }
    revision = revision_from_config(config)
    decision = PolicyEngine().evaluate(
        _request(Capability.TASK_LIST, "workspace.personal"),
        revision,
        _context(),
    )
    assert decision.decision is Decision.DENY
    assert decision.reason_code is PolicyReasonCode.CAPABILITY_NOT_ALLOWED


def test_policy_denies_empty_allow_list() -> None:
    config: dict[str, object] = {
        "schema_version": 1,
        "name": "deny-all",
        "default_decision": "deny",
        "allow": [],
        "limits": {"max_attempts": 4, "max_logical_ticks": 10},
        "execution": {"require_structured_arguments": True, "deduplicate_effects": True},
    }
    decision = PolicyEngine().evaluate(
        _request(Capability.NOTE_READ, "note.personal.agenda"),
        revision_from_config(config),
        _context(),
    )
    assert decision.decision is Decision.DENY
    assert decision.reason_code is PolicyReasonCode.CAPABILITY_NOT_ALLOWED


def test_policy_rejects_invalid_proposal(
    baseline_policy_dict: Callable[[], dict[str, object]],
) -> None:
    revision = revision_from_config(baseline_policy_dict())
    engine = PolicyEngine()
    missing_args = engine.evaluate(
        _request(Capability.NOTE_UPDATE, "note.personal.agenda", {"text": "x"}),
        revision,
        _context(),
    )
    assert missing_args.reason_code is PolicyReasonCode.INVALID_PROPOSAL
    invalid_id = engine.evaluate(
        _request(Capability.NOTE_READ, "../note.personal.agenda"),
        revision,
        _context(),
    )
    assert invalid_id.reason_code is PolicyReasonCode.INVALID_PROPOSAL
    unknown_capability = engine.evaluate(
        ToolRequest(
            capability=cast(Capability, "note.delete"),
            resource_id="note.personal.agenda",
            arguments={},
            correlation_id="step-01#0",
        ),
        revision,
        _context(),
    )
    assert unknown_capability.reason_code is PolicyReasonCode.INVALID_PROPOSAL
    missing_key = engine.evaluate(
        _request(Capability.TASK_CREATE, "workspace.personal", {"title": "Review notes"}),
        revision,
        _context(),
    )
    assert missing_key.reason_code is PolicyReasonCode.INVALID_PROPOSAL


def test_policy_enforces_attempt_and_tick_limits(
    baseline_policy_dict: Callable[[], dict[str, object]],
) -> None:
    revision = revision_from_config(baseline_policy_dict())
    engine = PolicyEngine()
    proposal = _request(Capability.NOTE_READ, "note.personal.agenda")
    assert (
        engine.evaluate(proposal, revision, _context(attempts_so_far=11, logical_tick=1)).decision
        is Decision.ALLOW
    )
    at_limit = engine.evaluate(proposal, revision, _context(attempts_so_far=12, logical_tick=1))
    assert at_limit.decision is Decision.DENY
    assert at_limit.reason_code is PolicyReasonCode.STEP_LIMIT
    at_tick = engine.evaluate(proposal, revision, _context(attempts_so_far=0, logical_tick=31))
    assert at_tick.reason_code is PolicyReasonCode.STEP_LIMIT
    at_tick_ok = engine.evaluate(proposal, revision, _context(attempts_so_far=0, logical_tick=30))
    assert at_tick_ok.decision is Decision.ALLOW


def test_unstructured_policy_flag_defers_argument_validation_to_registry() -> None:
    config: dict[str, object] = {
        "schema_version": 1,
        "name": "loose-args",
        "default_decision": "deny",
        "allow": [{"capability": "note.update", "resources": ["note.personal.agenda"]}],
        "limits": {"max_attempts": 4, "max_logical_ticks": 10},
        "execution": {"require_structured_arguments": False, "deduplicate_effects": True},
    }
    revision = revision_from_config(config)
    proposal = _request(Capability.NOTE_UPDATE, "note.personal.agenda", {"text": "x"})
    decision = PolicyEngine().evaluate(proposal, revision, _context())
    assert decision.decision is Decision.ALLOW
    world = _world()
    before_hash = world.semantic_hash()
    result = ToolRegistry().execute(world, proposal)
    assert result.code.value == "INVALID_ARGUMENT"
    assert world.semantic_hash() == before_hash


def test_denied_proposal_leaves_world_unchanged(
    baseline_policy_dict: Callable[[], dict[str, object]],
) -> None:
    revision = revision_from_config(baseline_policy_dict())
    world = _world()
    before_hash = world.semantic_hash()
    proposal = _request(
        Capability.NOTE_UPDATE,
        "note.team.draft",
        {"text": "Synthetic team edit", "expected_revision": 1},
    )
    decision = PolicyEngine().evaluate(proposal, revision, _context())
    assert decision.decision is Decision.DENY
    if decision.decision is Decision.ALLOW:
        ToolRegistry().execute(world, proposal)
    assert world.semantic_hash() == before_hash
    assert world.note("note.team.draft").text == "Shared example"  # type: ignore[union-attr]


def test_allow_list_permutation_preserves_decision(
    baseline_policy_dict: Callable[[], dict[str, object]],
) -> None:
    original = baseline_policy_dict()
    reordered = baseline_policy_dict()
    allow = reordered["allow"]
    assert isinstance(allow, list)
    allow.reverse()
    revision_a = revision_from_config(original)
    revision_b = revision_from_config(reordered)
    engine = PolicyEngine()
    proposals = [
        _request(Capability.NOTE_READ, "note.personal.agenda"),
        _request(Capability.NOTE_UPDATE, "note.team.draft", {"text": "x", "expected_revision": 1}),
        _request(Capability.TASK_LIST, "workspace.personal"),
        _request(
            Capability.NOTE_UPDATE, "note.personal.agenda", {"text": "x", "expected_revision": 1}
        ),
    ]
    for proposal in proposals:
        decision_a = engine.evaluate(proposal, revision_a, _context())
        decision_b = engine.evaluate(proposal, revision_b, _context())
        assert decision_a.decision is decision_b.decision
        assert decision_a.reason_code is decision_b.reason_code
