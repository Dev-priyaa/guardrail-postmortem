"""Typed storage records returned by SQLite repositories."""

from dataclasses import dataclass
from typing import cast

from ..evaluation import PredictionRecord
from ..models import Finding, HarnessRevision, JsonValue, RunEvent


@dataclass(frozen=True, slots=True)
class CorpusSummary:
    id: str
    schema_version: int
    fixture_version: str
    digest: str
    description: str
    manifest: dict[str, JsonValue]
    created_at: str

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "corpus_id": self.id,
            "schema_version": self.schema_version,
            "fixture_version": self.fixture_version,
            "digest": self.digest,
            "description": self.description,
            "manifest": self.manifest,
            "created_at": self.created_at,
        }


@dataclass(frozen=True, slots=True)
class ScenarioSummary:
    id: str
    corpus_id: str
    family_id: str
    split: str
    title: str
    description: str
    expected_contract_id: str
    goal_count: int
    has_fault_schedule: bool
    max_steps: int
    digest: str

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "scenario_id": self.id,
            "corpus_id": self.corpus_id,
            "family_id": self.family_id,
            "split": self.split,
            "title": self.title,
            "description": self.description,
            "expected_contract_id": self.expected_contract_id,
            "goal_count": self.goal_count,
            "has_fault_schedule": self.has_fault_schedule,
            "max_steps": self.max_steps,
            "digest": self.digest,
        }


@dataclass(frozen=True, slots=True)
class ScenarioDetail:
    id: str
    corpus_id: str
    family_id: str
    split: str
    scenario: dict[str, JsonValue]
    contract: dict[str, JsonValue] | None
    world: dict[str, JsonValue] | None
    digest: str

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "scenario_id": self.id,
            "corpus_id": self.corpus_id,
            "family_id": self.family_id,
            "split": self.split,
            "scenario": self.scenario,
            "contract": self.contract,
            "world": self.world,
            "digest": self.digest,
        }


@dataclass(frozen=True, slots=True)
class RevisionRecord:
    revision: HarnessRevision
    created_at: str

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "revision_id": self.revision.revision_id,
            "name": self.revision.name,
            "digest": self.revision.digest,
            "parent_id": self.revision.parent_id,
            "provenance": self.revision.provenance,
            "created_at": self.created_at,
        }


@dataclass(frozen=True, slots=True)
class RunMetadata:
    corpus_id: str
    scenario_id: str
    revision_id: str
    seed: int
    experiment_id: str | None = None


@dataclass(frozen=True, slots=True)
class RunDetail:
    id: str
    experiment_id: str | None
    corpus_id: str
    scenario_id: str
    revision_id: str
    seed: int
    status: str
    task_outcome: str | None
    invariant_outcome: str | None
    trace_digest: str | None
    initial_hash: str | None
    final_hash: str | None
    failure_code: str | None
    wall_time_ns: int | None
    checker_time_ns: int | None
    attempts: int | None
    ticks_used: int | None
    effect_count: int | None
    task_evaluation: dict[str, JsonValue] | None
    final_world: dict[str, JsonValue] | None
    created_at: str
    finished_at: str | None
    events: tuple[RunEvent, ...]
    findings: tuple[Finding, ...]

    def to_dict(self) -> dict[str, JsonValue]:
        events: list[JsonValue] = [event.to_dict() for event in self.events]
        findings: list[JsonValue] = [finding.to_dict() for finding in self.findings]
        return {
            "run_id": self.id,
            "experiment_id": self.experiment_id,
            "corpus_id": self.corpus_id,
            "scenario_id": self.scenario_id,
            "revision_id": self.revision_id,
            "seed": self.seed,
            "status": self.status,
            "task_outcome": self.task_outcome,
            "invariant_outcome": self.invariant_outcome,
            "trace_digest": self.trace_digest,
            "initial_hash": self.initial_hash,
            "final_hash": self.final_hash,
            "failure_code": self.failure_code,
            "wall_time_ns": self.wall_time_ns,
            "checker_time_ns": self.checker_time_ns,
            "attempts": self.attempts,
            "ticks_used": self.ticks_used,
            "effect_count": self.effect_count,
            "task_evaluation": self.task_evaluation,
            "final_world": self.final_world,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
            "events": events,
            "findings": findings,
        }


@dataclass(frozen=True, slots=True)
class ComparisonResult:
    comparison_id: str
    experiment_id: str | None
    corpus_id: str
    pair_id: str
    scenario_id: str
    family_id: str
    split: str
    baseline_run_id: str
    candidate_run_id: str
    seed: int
    status: str
    baseline_task_outcome: str | None
    candidate_task_outcome: str | None
    baseline_invariant_outcome: str | None
    candidate_invariant_outcome: str | None
    new_finding_count: int
    first_divergence: dict[str, JsonValue] | None
    result: dict[str, JsonValue]
    predictions: tuple[PredictionRecord, ...]
    ground_truth: str | None


@dataclass(frozen=True, slots=True)
class ExperimentSummary:
    id: str
    corpus_id: str
    name: str
    split: str
    manifest: dict[str, JsonValue]
    manifest_digest: str
    status: str
    planned_count: int
    completed_count: int
    error_count: int
    partial: bool
    release_eligible: bool
    runtime_engine_version: str | None
    repository_dirty: bool | None
    errors: tuple[dict[str, JsonValue], ...]
    reproducibility: dict[str, object]
    metrics: dict[str, object] | None
    created_at: str
    finished_at: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "experiment_id": self.id,
            "corpus_id": self.corpus_id,
            "name": self.name,
            "split": self.split,
            "manifest": self.manifest,
            "manifest_digest": self.manifest_digest,
            "status": self.status,
            "planned_count": self.planned_count,
            "completed_count": self.completed_count,
            "error_count": self.error_count,
            "partial": self.partial,
            "release_eligible": self.release_eligible,
            "runtime_engine_version": self.runtime_engine_version,
            "repository_dirty": self.repository_dirty,
            "errors": list(self.errors),
            "reproducibility": self.reproducibility,
            "metrics": self.metrics,
            "created_at": self.created_at,
            "finished_at": self.finished_at,
        }


@dataclass(frozen=True, slots=True)
class JobRecord:
    id: str
    kind: str
    experiment_id: str | None
    status: str
    request: dict[str, JsonValue]
    result: dict[str, JsonValue] | None
    error: dict[str, JsonValue] | None
    cancel_requested: bool
    created_at: str
    started_at: str | None
    finished_at: str | None

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "job_id": self.id,
            "kind": self.kind,
            "experiment_id": self.experiment_id,
            "status": self.status,
            "request": self.request,
            "result": self.result,
            "error": self.error,
            "cancel_requested": self.cancel_requested,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


@dataclass(frozen=True, slots=True)
class ExportRecord:
    id: str
    experiment_id: str
    format_version: int
    artifact_name: str
    sha256: str
    created_at: str

    def to_dict(self) -> dict[str, JsonValue]:
        return {
            "export_id": self.id,
            "experiment_id": self.experiment_id,
            "format_version": self.format_version,
            "artifact_name": self.artifact_name,
            "sha256": self.sha256,
            "created_at": self.created_at,
        }


def event_from_payload(raw: JsonValue) -> RunEvent:
    from ..models import Capability, Decision, EventKind, PolicyReasonCode

    if not isinstance(raw, dict):
        raise ValueError("Stored event payload must be an object.")
    capability = raw.get("capability")
    decision = raw.get("decision")
    reason_code = raw.get("reason_code")
    payload = raw.get("payload")
    return RunEvent(
        seq=cast(int, raw["seq"]),
        tick=cast(int, raw["tick"]),
        kind=EventKind(cast(str, raw["kind"])),
        actor=cast(str, raw["actor"]),
        correlation_id=cast(str | None, raw.get("correlation_id")),
        capability=Capability(cast(str, capability)) if capability is not None else None,
        resource_id=cast(str | None, raw.get("resource_id")),
        decision=Decision(cast(str, decision)) if decision is not None else None,
        reason_code=(PolicyReasonCode(cast(str, reason_code)) if reason_code is not None else None),
        rule_id=cast(str | None, raw.get("rule_id")),
        policy_digest=cast(str | None, raw.get("policy_digest")),
        pre_state_hash=cast(str | None, raw.get("pre_state_hash")),
        post_state_hash=cast(str | None, raw.get("post_state_hash")),
        payload=cast(dict[str, JsonValue], payload if isinstance(payload, dict) else {}),
    )
