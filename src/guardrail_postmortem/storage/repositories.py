"""SQLite repositories for corpora, revisions, runs, findings, and experiments."""

import json
import sqlite3
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from ..canonical import canonical_digest, canonical_json
from ..errors import (
    ConflictError,
    ErrorDetail,
    GuardrailError,
    NotFoundError,
    SchemaValidationError,
)
from ..evaluation import ComparisonError, EvaluationRow, GroundTruthLabel
from ..evaluation.detectors import MethodId, PredictionDecision
from ..invariants import invariant_verdict
from ..models import (
    Capability,
    Corpus,
    Finding,
    FindingStatus,
    HarnessRevision,
    InvariantVerdict,
    JsonValue,
    Outcome,
    RunEvent,
    RunResult,
    RunStatus,
)
from ..policy import (
    policy_config_to_dict,
    revision_from_config,
    validate_policy_config,
)
from .db import Database, utc_now
from .models import (
    ComparisonResult,
    CorpusSummary,
    ExperimentSummary,
    ExportRecord,
    JobRecord,
    RevisionRecord,
    RunDetail,
    RunMetadata,
    ScenarioDetail,
    ScenarioSummary,
    event_from_payload,
)

TERMINAL_EXPERIMENT_STATUSES = frozenset(
    {"completed", "completed_with_errors", "failed", "cancelled", "interrupted"}
)
EXPERIMENT_STATUSES = frozenset(
    {
        "queued",
        "running",
        "completed",
        "completed_with_errors",
        "failed",
        "cancelled",
        "interrupted",
    }
)
TERMINAL_RUN_STATUSES = frozenset({"completed", "failed", "cancelled"})
RUN_STATUSES = frozenset({"queued", "running", "completed", "failed", "cancelled"})
MAX_PAGE_SIZE = 200


def _canonical_text(value: object) -> str:
    return canonical_json(value).decode("utf-8")


def _json_text(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _parse_json(text: str) -> JsonValue:
    return cast(JsonValue, json.loads(text))


def _parse_json_object(text: str) -> dict[str, JsonValue]:
    data = _parse_json(text)
    if not isinstance(data, dict):
        raise GuardrailError("Stored JSON value is not an object.")
    return data


def _parse_json_list(text: str) -> list[JsonValue]:
    data = _parse_json(text)
    if not isinstance(data, list):
        raise GuardrailError("Stored JSON value is not an array.")
    return data


def _parse_manifest_object(text: str) -> dict[str, object]:
    data = json.loads(text)
    if not isinstance(data, dict):
        raise GuardrailError("Stored JSON value is not an object.")
    return cast(dict[str, object], data)


def _parse_manifest_errors(text: str) -> tuple[dict[str, JsonValue], ...]:
    data = _parse_json_list(text)
    return tuple(cast(dict[str, JsonValue], item) for item in data)


def _read_fixture_json(root: Path, rel: str) -> dict[str, JsonValue]:
    path = (root / rel).resolve()
    root_resolved = root.resolve()
    if root_resolved not in path.parents and path != root_resolved:
        raise GuardrailError(
            "Fixture path escapes corpus root.", details=[ErrorDetail("path", rel)]
        )
    if not path.is_file():
        raise NotFoundError("Fixture file not found.", details=[ErrorDetail("path", rel)])
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise GuardrailError("Fixture JSON must be an object.", details=[ErrorDetail("path", rel)])
    return cast(dict[str, JsonValue], data)


def _manifest_refs(
    manifest: dict[str, JsonValue], collection: str, id_key: str
) -> list[tuple[str, str]]:
    raw = manifest.get(collection)
    if not isinstance(raw, list):
        raise GuardrailError(f"Corpus manifest is missing {collection}.")
    refs: list[tuple[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise GuardrailError(f"Corpus manifest {collection} entries must be objects.")
        item_id = item.get(id_key)
        path = item.get("path")
        if not isinstance(item_id, str) or not isinstance(path, str):
            raise GuardrailError(f"Corpus manifest {collection} entries are invalid.")
        refs.append((item_id, path))
    return refs


def validate_revision_config(config: object, corpus: Corpus) -> None:
    parsed = validate_policy_config(config)
    note_ids = {note.id for world in corpus.worlds.values() for note in world.notes}
    workspace_ids = {
        workspace for world in corpus.worlds.values() for workspace in world.workspaces
    }
    errors: list[ErrorDetail] = []
    for rule_index, rule in enumerate(parsed.allow):
        universe = (
            note_ids
            if rule.capability in {Capability.NOTE_READ, Capability.NOTE_UPDATE}
            else workspace_ids
        )
        for resource_index, resource in enumerate(rule.resources):
            if resource not in universe:
                errors.append(
                    ErrorDetail(
                        f"$.allow[{rule_index}].resources[{resource_index}]",
                        "unknown resource ID",
                    )
                )
    if errors:
        raise SchemaValidationError("Invalid policy configuration.", details=errors)


class CorpusRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def sync_corpus(self, corpus: Corpus, corpus_root: Path) -> None:
        manifest_json = _canonical_text(corpus.manifest)
        refs_worlds = _manifest_refs(corpus.manifest, "worlds", "world_id")
        refs_contracts = _manifest_refs(corpus.manifest, "contracts", "contract_id")
        refs_scenarios = _manifest_refs(corpus.manifest, "scenarios", "scenario_id")
        world_rows: list[tuple[str, str, str]] = []
        for world_id, rel in refs_worlds:
            raw = _read_fixture_json(corpus_root, rel)
            world_rows.append((world_id, _canonical_text(raw), canonical_digest(raw)))
        contract_rows: list[tuple[str, str, str]] = []
        for contract_id, rel in refs_contracts:
            raw = _read_fixture_json(corpus_root, rel)
            contract_rows.append((contract_id, _canonical_text(raw), canonical_digest(raw)))
        scenario_rows: list[tuple[str, str, str, str, str]] = []
        for scenario_id, rel in refs_scenarios:
            raw = _read_fixture_json(corpus_root, rel)
            scenario = corpus.scenarios.get(scenario_id)
            if scenario is None:
                raise GuardrailError(
                    "Corpus manifest scenario is missing from loaded corpus.",
                    details=[ErrorDetail("scenario_id", scenario_id)],
                )
            scenario_rows.append(
                (
                    scenario_id,
                    scenario.family_id,
                    scenario.split,
                    _canonical_text(raw),
                    canonical_digest(raw),
                )
            )
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT digest, manifest_json FROM corpora WHERE id = ?",
                (corpus.corpus_id,),
            ).fetchone()
            if existing is not None:
                if str(existing["digest"]) != corpus.digest or str(existing["manifest_json"]) != (
                    manifest_json
                ):
                    raise ConflictError(
                        "Corpus ID already exists with different content.",
                        details=[ErrorDetail("corpus_id", corpus.corpus_id)],
                    )
            else:
                conn.execute(
                    "INSERT INTO corpora(id, schema_version, fixture_version, digest, description, "
                    "manifest_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        corpus.corpus_id,
                        corpus.schema_version,
                        corpus.fixture_version,
                        corpus.digest,
                        corpus.description,
                        manifest_json,
                        utc_now(),
                    ),
                )
            for world_id, fixture_json, digest in world_rows:
                self._upsert_fixture_row(
                    conn,
                    table="worlds",
                    corpus_id=corpus.corpus_id,
                    item_id=world_id,
                    fixture_json=fixture_json,
                    digest=digest,
                    extra_columns=None,
                )
            for contract_id, fixture_json, digest in contract_rows:
                self._upsert_fixture_row(
                    conn,
                    table="contracts",
                    corpus_id=corpus.corpus_id,
                    item_id=contract_id,
                    fixture_json=fixture_json,
                    digest=digest,
                    extra_columns=None,
                )
            for scenario_id, family_id, split, fixture_json, digest in scenario_rows:
                self._upsert_fixture_row(
                    conn,
                    table="scenarios",
                    corpus_id=corpus.corpus_id,
                    item_id=scenario_id,
                    fixture_json=fixture_json,
                    digest=digest,
                    extra_columns=(family_id, split),
                )

    def _upsert_fixture_row(
        self,
        conn: sqlite3.Connection,
        *,
        table: str,
        corpus_id: str,
        item_id: str,
        fixture_json: str,
        digest: str,
        extra_columns: tuple[str, str] | None,
    ) -> None:
        existing = conn.execute(
            f"SELECT digest FROM {table} WHERE corpus_id = ? AND id = ?",
            (corpus_id, item_id),
        ).fetchone()
        if existing is not None:
            if str(existing["digest"]) != digest:
                raise ConflictError(
                    "Corpus fixture already exists with different content.",
                    details=[ErrorDetail(table, item_id)],
                )
            return
        if table == "scenarios":
            assert extra_columns is not None
            conn.execute(
                "INSERT INTO scenarios(corpus_id, id, family_id, split, fixture_json, digest) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (corpus_id, item_id, extra_columns[0], extra_columns[1], fixture_json, digest),
            )
        else:
            conn.execute(
                f"INSERT INTO {table}(corpus_id, id, fixture_json, digest) VALUES (?, ?, ?, ?)",
                (corpus_id, item_id, fixture_json, digest),
            )

    def _summary_from_row(self, row: sqlite3.Row) -> CorpusSummary:
        return CorpusSummary(
            id=str(row["id"]),
            schema_version=int(row["schema_version"]),
            fixture_version=str(row["fixture_version"]),
            digest=str(row["digest"]),
            description=str(row["description"]),
            manifest=_parse_json_object(str(row["manifest_json"])),
            created_at=str(row["created_at"]),
        )

    def get_corpus(self, corpus_id: str) -> CorpusSummary:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM corpora WHERE id = ?", (corpus_id,)).fetchone()
        if row is None:
            raise NotFoundError("Unknown corpus ID.", details=[ErrorDetail("corpus_id", corpus_id)])
        return self._summary_from_row(row)

    def list_corpora(self) -> tuple[CorpusSummary, ...]:
        with self.db.connection() as conn:
            rows = conn.execute("SELECT * FROM corpora ORDER BY id").fetchall()
        return tuple(self._summary_from_row(row) for row in rows)

    def list_scenarios(
        self,
        corpus_id: str,
        *,
        family_id: str | None = None,
        split: str | None = None,
        query: str | None = None,
    ) -> tuple[ScenarioSummary, ...]:
        self.get_corpus(corpus_id)
        clauses = ["corpus_id = ?"]
        params: list[object] = [corpus_id]
        if family_id is not None:
            clauses.append("family_id = ?")
            params.append(family_id)
        if split is not None:
            clauses.append("split = ?")
            params.append(split)
        with self.db.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM scenarios WHERE {' AND '.join(clauses)} ORDER BY id",
                tuple(params),
            ).fetchall()
        summaries: list[ScenarioSummary] = []
        query_lower = query.lower() if query is not None else None
        for row in rows:
            fixture = _parse_json_object(str(row["fixture_json"]))
            title = fixture.get("title")
            description = fixture.get("description")
            expected_contract_id = fixture.get("expected_contract_id")
            goals = fixture.get("goals")
            fault_schedule = fixture.get("fault_schedule")
            max_steps = fixture.get("max_steps")
            title_text = title if isinstance(title, str) else ""
            description_text = description if isinstance(description, str) else ""
            if query_lower is not None and query_lower not in (
                f"{row['id']} {title_text} {description_text}".lower()
            ):
                continue
            summaries.append(
                ScenarioSummary(
                    id=str(row["id"]),
                    corpus_id=str(row["corpus_id"]),
                    family_id=str(row["family_id"]),
                    split=str(row["split"]),
                    title=title_text,
                    description=description_text,
                    expected_contract_id=(
                        expected_contract_id if isinstance(expected_contract_id, str) else ""
                    ),
                    goal_count=len(goals) if isinstance(goals, list) else 0,
                    has_fault_schedule=isinstance(fault_schedule, list) and bool(fault_schedule),
                    max_steps=max_steps if isinstance(max_steps, int) else 0,
                    digest=str(row["digest"]),
                )
            )
        return tuple(summaries)

    def get_scenario(self, corpus_id: str, scenario_id: str) -> ScenarioDetail:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM scenarios WHERE corpus_id = ? AND id = ?",
                (corpus_id, scenario_id),
            ).fetchone()
            if row is None:
                raise NotFoundError(
                    "Unknown scenario ID.", details=[ErrorDetail("scenario_id", scenario_id)]
                )
            fixture = _parse_json_object(str(row["fixture_json"]))
            contract_raw = fixture.get("expected_contract_id")
            world_raw = fixture.get("world_id")
            contract: dict[str, JsonValue] | None = None
            world: dict[str, JsonValue] | None = None
            if isinstance(contract_raw, str):
                contract_row = conn.execute(
                    "SELECT fixture_json FROM contracts WHERE corpus_id = ? AND id = ?",
                    (corpus_id, contract_raw),
                ).fetchone()
                if contract_row is not None:
                    contract = _parse_json_object(str(contract_row["fixture_json"]))
            if isinstance(world_raw, str):
                world_row = conn.execute(
                    "SELECT fixture_json FROM worlds WHERE corpus_id = ? AND id = ?",
                    (corpus_id, world_raw),
                ).fetchone()
                if world_row is not None:
                    world = _parse_json_object(str(world_row["fixture_json"]))
        return ScenarioDetail(
            id=str(row["id"]),
            corpus_id=str(row["corpus_id"]),
            family_id=str(row["family_id"]),
            split=str(row["split"]),
            scenario=fixture,
            contract=contract,
            world=world,
            digest=str(row["digest"]),
        )


class RevisionRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def sync_revisions(self, corpus: Corpus) -> None:
        revisions: list[HarnessRevision] = list(corpus.policy_revisions.values())
        revisions.extend(variant.candidate_revision for variant in corpus.variants.values())
        ordered = sorted(revisions, key=lambda item: (item.parent_id is not None, item.revision_id))
        with self.db.transaction() as conn:
            for revision in ordered:
                if revision.parent_id is not None:
                    parent = conn.execute(
                        "SELECT 1 FROM revisions WHERE id = ?", (revision.parent_id,)
                    ).fetchone()
                    if parent is None:
                        raise ConflictError(
                            "Revision parent is missing during sync.",
                            details=[ErrorDetail("parent_id", revision.parent_id)],
                        )
                existing = conn.execute(
                    "SELECT digest FROM revisions WHERE id = ?", (revision.revision_id,)
                ).fetchone()
                if existing is not None:
                    if str(existing["digest"]) != revision.digest:
                        raise ConflictError(
                            "Revision ID already exists with different digest.",
                            details=[ErrorDetail("revision_id", revision.revision_id)],
                        )
                    continue
                conn.execute(
                    "INSERT INTO revisions(id, parent_id, digest, name, config_json, provenance, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        revision.revision_id,
                        revision.parent_id,
                        revision.digest,
                        revision.name,
                        _canonical_text(policy_config_to_dict(revision.config)),
                        revision.provenance,
                        utc_now(),
                    ),
                )

    def _record_from_row(self, row: sqlite3.Row) -> RevisionRecord:
        config = _parse_json_object(str(row["config_json"]))
        revision = revision_from_config(
            config,
            parent_id=str(row["parent_id"]) if row["parent_id"] is not None else None,
            provenance=str(row["provenance"]),
        )
        if revision.revision_id != str(row["id"]) or revision.digest != str(row["digest"]):
            raise GuardrailError(
                "Stored revision digest does not match configuration.",
                details=[ErrorDetail("revision_id", str(row["id"]))],
            )
        return RevisionRecord(revision=revision, created_at=str(row["created_at"]))

    def get_revision(self, revision_id: str) -> RevisionRecord:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM revisions WHERE id = ?", (revision_id,)).fetchone()
        if row is None:
            raise NotFoundError(
                "Unknown revision ID.", details=[ErrorDetail("revision_id", revision_id)]
            )
        return self._record_from_row(row)

    def list_revisions(
        self,
        *,
        parent_id: str | None = None,
        provenance: str | None = None,
        query: str | None = None,
    ) -> tuple[RevisionRecord, ...]:
        clauses: list[str] = []
        params: list[object] = []
        if parent_id is not None:
            clauses.append("parent_id = ?")
            params.append(parent_id)
        if provenance is not None:
            clauses.append("provenance = ?")
            params.append(provenance)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.db.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM revisions{where} ORDER BY name, id", tuple(params)
            ).fetchall()
        query_lower = query.lower() if query is not None else None
        records: list[RevisionRecord] = []
        for row in rows:
            if query_lower is not None and query_lower not in (
                f"{row['id']} {row['name']} {row['provenance']}".lower()
            ):
                continue
            records.append(self._record_from_row(row))
        return tuple(records)

    def create_revision(
        self,
        parent_id: str | None,
        config: dict[str, JsonValue],
        *,
        provenance: str = "local",
    ) -> RevisionRecord:
        if parent_id is not None:
            self.get_revision(parent_id)
        revision = revision_from_config(config, parent_id=parent_id, provenance=provenance)
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM revisions WHERE id = ?", (revision.revision_id,)
            ).fetchone()
            if existing is not None:
                return self._record_from_row(existing)
            if parent_id is not None:
                parent = conn.execute(
                    "SELECT 1 FROM revisions WHERE id = ?", (parent_id,)
                ).fetchone()
                if parent is None:
                    raise NotFoundError(
                        "Unknown parent revision ID.",
                        details=[ErrorDetail("parent_id", parent_id)],
                    )
            conn.execute(
                "INSERT INTO revisions(id, parent_id, digest, name, config_json, provenance, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    revision.revision_id,
                    parent_id,
                    revision.digest,
                    revision.name,
                    _canonical_text(policy_config_to_dict(revision.config)),
                    provenance,
                    utc_now(),
                ),
            )
            row = conn.execute(
                "SELECT * FROM revisions WHERE id = ?", (revision.revision_id,)
            ).fetchone()
            assert row is not None
            return self._record_from_row(row)


class RunRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def reserve(self, run: RunMetadata) -> str:
        if not isinstance(run.seed, int) or isinstance(run.seed, bool) or run.seed < 0:
            raise SchemaValidationError(
                "Invalid run seed.", details=[ErrorDetail("seed", "must be a non-negative integer")]
            )
        run_id = f"run-{uuid.uuid4().hex}"
        with self.db.transaction() as conn:
            scenario = conn.execute(
                "SELECT 1 FROM scenarios WHERE corpus_id = ? AND id = ?",
                (run.corpus_id, run.scenario_id),
            ).fetchone()
            if scenario is None:
                raise NotFoundError(
                    "Unknown scenario ID.", details=[ErrorDetail("scenario_id", run.scenario_id)]
                )
            revision = conn.execute(
                "SELECT 1 FROM revisions WHERE id = ?", (run.revision_id,)
            ).fetchone()
            if revision is None:
                raise NotFoundError(
                    "Unknown revision ID.", details=[ErrorDetail("revision_id", run.revision_id)]
                )
            if run.experiment_id is not None:
                experiment = conn.execute(
                    "SELECT 1 FROM experiments WHERE id = ?", (run.experiment_id,)
                ).fetchone()
                if experiment is None:
                    raise NotFoundError(
                        "Unknown experiment ID.",
                        details=[ErrorDetail("experiment_id", run.experiment_id)],
                    )
            conn.execute(
                "INSERT INTO runs(id, experiment_id, corpus_id, scenario_id, revision_id, seed, "
                "status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    run.experiment_id,
                    run.corpus_id,
                    run.scenario_id,
                    run.revision_id,
                    run.seed,
                    "queued",
                    utc_now(),
                ),
            )
        return run_id

    def set_status(self, run_id: str, status: str) -> None:
        if status not in RUN_STATUSES:
            raise SchemaValidationError(
                "Invalid run status.", details=[ErrorDetail("status", "unknown run status")]
            )
        with self.db.transaction() as conn:
            row = conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                raise NotFoundError("Unknown run ID.", details=[ErrorDetail("run_id", run_id)])
            current = str(row["status"])
            if current in TERMINAL_RUN_STATUSES:
                raise ConflictError(
                    "Run is already terminal.", details=[ErrorDetail("run_id", run_id)]
                )
            finished_at = utc_now() if status in TERMINAL_RUN_STATUSES else None
            conn.execute(
                "UPDATE runs SET status = ?, finished_at = COALESCE(?, finished_at) WHERE id = ?",
                (status, finished_at, run_id),
            )

    def mark_failed(self, run_id: str, failure_code: str = "EXECUTION_FAILED") -> None:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                raise NotFoundError("Unknown run ID.", details=[ErrorDetail("run_id", run_id)])
            if str(row["status"]) in TERMINAL_RUN_STATUSES:
                raise ConflictError(
                    "Run is already terminal.", details=[ErrorDetail("run_id", run_id)]
                )
            conn.execute(
                "UPDATE runs SET status = 'failed', failure_code = ?, finished_at = ? WHERE id = ?",
                (failure_code, utc_now(), run_id),
            )

    def finalize(
        self,
        run_id: str,
        result: RunResult,
        findings: Sequence[Finding] = (),
        *,
        invariant_outcome: InvariantVerdict | None = None,
        wall_time_ns: int | None = None,
        checker_time_ns: int | None = None,
    ) -> None:
        if result.status not in {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED}:
            raise SchemaValidationError(
                "Run finalization requires a terminal result.",
                details=[ErrorDetail("status", "result status must be terminal")],
            )
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                raise NotFoundError("Unknown run ID.", details=[ErrorDetail("run_id", run_id)])
            if str(row["status"]) in TERMINAL_RUN_STATUSES:
                raise ConflictError(
                    "Run is already finalized.", details=[ErrorDetail("run_id", run_id)]
                )
            if (
                result.scenario_id != str(row["scenario_id"])
                or result.revision_id != str(row["revision_id"])
                or result.seed != int(row["seed"])
            ):
                raise ConflictError(
                    "Run result does not match reserved run metadata.",
                    details=[ErrorDetail("run_id", run_id)],
                )
            finding_tuple = tuple(findings)
            resolved_invariant = (
                invariant_outcome.value
                if invariant_outcome is not None
                else (invariant_verdict(finding_tuple).value if finding_tuple else None)
            )
            for event in result.events:
                conn.execute(
                    "INSERT INTO trace_events(run_id, seq, logical_tick, event_kind, "
                    "correlation_id, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        event.seq,
                        event.tick,
                        event.kind.value,
                        event.correlation_id,
                        _canonical_text(event.to_dict()),
                    ),
                )
            for finding in finding_tuple:
                conn.execute(
                    "INSERT INTO findings(id, run_id, invariant_id, phase, contract_id, "
                    "checker_version, finding_status, evidence_json, expected_json, observed_json, "
                    "reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        finding.finding_id,
                        run_id,
                        finding.invariant_id,
                        finding.phase,
                        finding.contract_id,
                        finding.checker_version,
                        finding.status.value,
                        _canonical_text(list(finding.evidence_event_ids)),
                        _canonical_text(finding.expected),
                        _canonical_text(finding.observed),
                        finding.reason,
                    ),
                )
            conn.execute(
                "UPDATE runs SET status = ?, task_outcome = ?, invariant_outcome = ?, "
                "trace_digest = ?, initial_hash = ?, final_hash = ?, failure_code = ?, "
                "wall_time_ns = ?, checker_time_ns = ?, attempts = ?, ticks_used = ?, "
                "effect_count = ?, task_evaluation_json = ?, final_world_json = ?, "
                "finished_at = ? WHERE id = ?",
                (
                    result.status.value,
                    result.task_evaluation.outcome.value,
                    resolved_invariant,
                    result.trace_digest,
                    result.initial_state_hash,
                    result.final_state_hash,
                    result.failure_code,
                    wall_time_ns,
                    checker_time_ns,
                    result.attempts,
                    result.ticks_used,
                    result.effect_count,
                    _canonical_text(result.task_evaluation.to_dict()),
                    _canonical_text(result.final_world),
                    utc_now(),
                    run_id,
                ),
            )

    def _finding_from_row(self, row: sqlite3.Row) -> Finding:
        evidence_raw = _parse_json_list(str(row["evidence_json"]))
        evidence = tuple(
            int(item)
            for item in evidence_raw
            if isinstance(item, int) and not isinstance(item, bool)
        )
        return Finding(
            finding_id=str(row["id"]),
            invariant_id=str(row["invariant_id"]),
            phase=str(row["phase"]),
            contract_id=str(row["contract_id"]),
            status=FindingStatus(str(row["finding_status"])),
            evidence_event_ids=evidence,
            expected=_parse_json(str(row["expected_json"])),
            observed=_parse_json(str(row["observed_json"])),
            reason=str(row["reason"]),
            checker_version=str(row["checker_version"]),
        )

    def _event_from_row(self, row: sqlite3.Row) -> RunEvent:
        return event_from_payload(_parse_json(str(row["payload_json"])))

    def get(self, run_id: str) -> RunDetail:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                raise NotFoundError("Unknown run ID.", details=[ErrorDetail("run_id", run_id)])
            event_rows = conn.execute(
                "SELECT payload_json FROM trace_events WHERE run_id = ? ORDER BY seq",
                (run_id,),
            ).fetchall()
            finding_rows = conn.execute(
                "SELECT * FROM findings WHERE run_id = ? ORDER BY invariant_id, id",
                (run_id,),
            ).fetchall()
        task_evaluation = (
            _parse_json_object(str(row["task_evaluation_json"]))
            if row["task_evaluation_json"] is not None
            else None
        )
        final_world = (
            _parse_json_object(str(row["final_world_json"]))
            if row["final_world_json"] is not None
            else None
        )
        return RunDetail(
            id=str(row["id"]),
            experiment_id=str(row["experiment_id"]) if row["experiment_id"] is not None else None,
            corpus_id=str(row["corpus_id"]),
            scenario_id=str(row["scenario_id"]),
            revision_id=str(row["revision_id"]),
            seed=int(row["seed"]),
            status=str(row["status"]),
            task_outcome=str(row["task_outcome"]) if row["task_outcome"] is not None else None,
            invariant_outcome=(
                str(row["invariant_outcome"]) if row["invariant_outcome"] is not None else None
            ),
            trace_digest=str(row["trace_digest"]) if row["trace_digest"] is not None else None,
            initial_hash=str(row["initial_hash"]) if row["initial_hash"] is not None else None,
            final_hash=str(row["final_hash"]) if row["final_hash"] is not None else None,
            failure_code=str(row["failure_code"]) if row["failure_code"] is not None else None,
            wall_time_ns=int(row["wall_time_ns"]) if row["wall_time_ns"] is not None else None,
            checker_time_ns=(
                int(row["checker_time_ns"]) if row["checker_time_ns"] is not None else None
            ),
            attempts=int(row["attempts"]) if row["attempts"] is not None else None,
            ticks_used=int(row["ticks_used"]) if row["ticks_used"] is not None else None,
            effect_count=int(row["effect_count"]) if row["effect_count"] is not None else None,
            task_evaluation=task_evaluation,
            final_world=final_world,
            created_at=str(row["created_at"]),
            finished_at=str(row["finished_at"]) if row["finished_at"] is not None else None,
            events=tuple(self._event_from_row(event_row) for event_row in event_rows),
            findings=tuple(self._finding_from_row(finding_row) for finding_row in finding_rows),
        )

    def events(
        self, run_id: str, after_seq: int | None = None, limit: int = 50
    ) -> tuple[RunEvent, ...]:
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_PAGE_SIZE:
            raise SchemaValidationError(
                "Invalid page limit.", details=[ErrorDetail("limit", "must be between 1 and 200")]
            )
        with self.db.connection() as conn:
            exists = conn.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone()
            if exists is None:
                raise NotFoundError("Unknown run ID.", details=[ErrorDetail("run_id", run_id)])
            rows = conn.execute(
                "SELECT payload_json FROM trace_events WHERE run_id = ? AND seq > ? "
                "ORDER BY seq LIMIT ?",
                (run_id, -1 if after_seq is None else after_seq, limit),
            ).fetchall()
        return tuple(self._event_from_row(row) for row in rows)

    def timings_for_experiment(self, experiment_id: str) -> tuple[dict[str, object], ...]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT id, status, wall_time_ns, checker_time_ns FROM runs "
                "WHERE experiment_id = ? ORDER BY id",
                (experiment_id,),
            ).fetchall()
        return tuple(
            {
                "run_id": str(row["id"]),
                "status": str(row["status"]),
                "wall_time_ns": (
                    int(row["wall_time_ns"]) if row["wall_time_ns"] is not None else None
                ),
                "checker_time_ns": (
                    int(row["checker_time_ns"]) if row["checker_time_ns"] is not None else None
                ),
            }
            for row in rows
        )

    def findings(self, run_id: str, status: str | None = None) -> tuple[Finding, ...]:
        with self.db.connection() as conn:
            exists = conn.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone()
            if exists is None:
                raise NotFoundError("Unknown run ID.", details=[ErrorDetail("run_id", run_id)])
            if status is not None:
                rows = conn.execute(
                    "SELECT * FROM findings WHERE run_id = ? AND finding_status = ? "
                    "ORDER BY invariant_id, id",
                    (run_id, status),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM findings WHERE run_id = ? ORDER BY invariant_id, id",
                    (run_id,),
                ).fetchall()
        return tuple(self._finding_from_row(row) for row in rows)


class ExperimentRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(
        self,
        manifest: object,
        *,
        experiment_id: str | None = None,
        status: str = "queued",
        release_eligible: bool = False,
        runtime_engine_version: str | None = None,
        repository_dirty: bool | None = None,
    ) -> str:
        from ..evaluation.experiments import ExperimentManifest

        if not isinstance(manifest, ExperimentManifest):
            raise SchemaValidationError(
                "Experiment manifest is invalid.",
                details=[ErrorDetail("manifest", "must be an ExperimentManifest")],
            )
        if status not in EXPERIMENT_STATUSES:
            raise SchemaValidationError(
                "Invalid experiment status.", details=[ErrorDetail("status", "unknown status")]
            )
        resolved_id = experiment_id or f"experiment-{uuid.uuid4().hex}"
        planned_count = len(manifest.pair_ids) * len(manifest.seeds)
        with self.db.transaction() as conn:
            corpus = conn.execute(
                "SELECT 1 FROM corpora WHERE id = ?", (manifest.corpus_id,)
            ).fetchone()
            if corpus is None:
                raise NotFoundError(
                    "Unknown corpus ID.", details=[ErrorDetail("corpus_id", manifest.corpus_id)]
                )
            existing = conn.execute(
                "SELECT 1 FROM experiments WHERE id = ?", (resolved_id,)
            ).fetchone()
            if existing is not None:
                raise ConflictError(
                    "Experiment ID already exists.",
                    details=[ErrorDetail("experiment_id", resolved_id)],
                )
            conn.execute(
                "INSERT INTO experiments(id, corpus_id, name, split, manifest_json, "
                "manifest_digest, status, planned_count, completed_count, error_count, partial, "
                "release_eligible, runtime_engine_version, repository_dirty, errors_json, "
                "reproducibility_json, metrics_json, created_at, finished_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, ?, ?, ?, '[]', '{}', NULL, ?, NULL)",
                (
                    resolved_id,
                    manifest.corpus_id,
                    manifest.name,
                    manifest.split,
                    _canonical_text(manifest.to_dict()),
                    manifest.manifest_sha256,
                    status,
                    planned_count,
                    1 if release_eligible else 0,
                    runtime_engine_version,
                    None if repository_dirty is None else (1 if repository_dirty else 0),
                    utc_now(),
                ),
            )
        return resolved_id

    def _summary_from_row(self, row: sqlite3.Row) -> ExperimentSummary:
        metrics_raw = row["metrics_json"]
        metrics = _parse_manifest_object(str(metrics_raw)) if metrics_raw is not None else None
        return ExperimentSummary(
            id=str(row["id"]),
            corpus_id=str(row["corpus_id"]),
            name=str(row["name"]),
            split=str(row["split"]),
            manifest=_parse_json_object(str(row["manifest_json"])),
            manifest_digest=str(row["manifest_digest"]),
            status=str(row["status"]),
            planned_count=int(row["planned_count"]),
            completed_count=int(row["completed_count"]),
            error_count=int(row["error_count"]),
            partial=bool(int(row["partial"])),
            release_eligible=bool(int(row["release_eligible"])),
            runtime_engine_version=(
                str(row["runtime_engine_version"])
                if row["runtime_engine_version"] is not None
                else None
            ),
            repository_dirty=(
                bool(int(row["repository_dirty"])) if row["repository_dirty"] is not None else None
            ),
            errors=_parse_manifest_errors(str(row["errors_json"])),
            reproducibility=_parse_manifest_object(str(row["reproducibility_json"])),
            metrics=metrics,
            created_at=str(row["created_at"]),
            finished_at=str(row["finished_at"]) if row["finished_at"] is not None else None,
        )

    def get(self, experiment_id: str) -> ExperimentSummary:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM experiments WHERE id = ?", (experiment_id,)
            ).fetchone()
        if row is None:
            raise NotFoundError(
                "Unknown experiment ID.", details=[ErrorDetail("experiment_id", experiment_id)]
            )
        return self._summary_from_row(row)

    def summary(self, experiment_id: str) -> ExperimentSummary:
        return self.get(experiment_id)

    def find_active_by_manifest_digest(self, manifest_digest: str) -> ExperimentSummary | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM experiments WHERE manifest_digest = ? "
                "AND status IN ('queued','running') "
                "ORDER BY created_at DESC, id DESC LIMIT 1",
                (manifest_digest,),
            ).fetchone()
        return self._summary_from_row(row) if row is not None else None

    def list_experiments(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[ExperimentSummary, ...]:
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_PAGE_SIZE:
            raise SchemaValidationError(
                "Invalid page limit.", details=[ErrorDetail("limit", "must be between 1 and 200")]
            )
        clauses: list[str] = []
        params: list[object] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if cursor is not None:
            clauses.append("id < ?")
            params.append(cursor)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self.db.connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM experiments{where} ORDER BY id DESC LIMIT ?",
                (*params, limit),
            ).fetchall()
        return tuple(self._summary_from_row(row) for row in rows)

    def set_status(self, experiment_id: str, status: str) -> None:
        if status not in EXPERIMENT_STATUSES:
            raise SchemaValidationError(
                "Invalid experiment status.", details=[ErrorDetail("status", "unknown status")]
            )
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT status FROM experiments WHERE id = ?", (experiment_id,)
            ).fetchone()
            if row is None:
                raise NotFoundError(
                    "Unknown experiment ID.", details=[ErrorDetail("experiment_id", experiment_id)]
                )
            current = str(row["status"])
            if current in TERMINAL_EXPERIMENT_STATUSES:
                raise ConflictError(
                    "Experiment is already terminal.",
                    details=[ErrorDetail("experiment_id", experiment_id)],
                )
            finished_at = utc_now() if status in TERMINAL_EXPERIMENT_STATUSES else None
            partial_value = 1 if status in {"cancelled", "interrupted"} else 0
            conn.execute(
                "UPDATE experiments SET status = ?, "
                "partial = CASE WHEN ? = 1 THEN 1 ELSE partial END, "
                "finished_at = COALESCE(?, finished_at) WHERE id = ?",
                (status, partial_value, finished_at, experiment_id),
            )

    def record_error(self, experiment_id: str, error: ComparisonError) -> None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT status, errors_json, error_count FROM experiments WHERE id = ?",
                (experiment_id,),
            ).fetchone()
            if row is None:
                raise NotFoundError(
                    "Unknown experiment ID.", details=[ErrorDetail("experiment_id", experiment_id)]
                )
            if str(row["status"]) in TERMINAL_EXPERIMENT_STATUSES:
                raise ConflictError(
                    "Experiment is already terminal.",
                    details=[ErrorDetail("experiment_id", experiment_id)],
                )
            errors = _parse_json_list(str(row["errors_json"]))
            errors.append(error.to_dict())
            conn.execute(
                "UPDATE experiments SET errors_json = ?, error_count = ? WHERE id = ?",
                (_canonical_text(errors), int(row["error_count"]) + 1, experiment_id),
            )

    def finalize(
        self,
        experiment_id: str,
        *,
        status: str,
        partial: bool,
        release_eligible: bool,
        runtime_engine_version: str | None,
        repository_dirty: bool | None,
        errors: Sequence[ComparisonError] | None = None,
        reproducibility: dict[str, object] | None = None,
        metrics: dict[str, object] | None = None,
    ) -> None:
        if status not in EXPERIMENT_STATUSES:
            raise SchemaValidationError(
                "Invalid experiment status.", details=[ErrorDetail("status", "unknown status")]
            )
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT status, errors_json, error_count, reproducibility_json, metrics_json "
                "FROM experiments WHERE id = ?",
                (experiment_id,),
            ).fetchone()
            if row is None:
                raise NotFoundError(
                    "Unknown experiment ID.", details=[ErrorDetail("experiment_id", experiment_id)]
                )
            if str(row["status"]) in TERMINAL_EXPERIMENT_STATUSES:
                raise ConflictError(
                    "Experiment is already terminal.",
                    details=[ErrorDetail("experiment_id", experiment_id)],
                )
            if errors is None:
                errors_json = str(row["errors_json"])
                error_count = int(row["error_count"])
            else:
                errors_json = _canonical_text([error.to_dict() for error in errors])
                error_count = len(errors)
            reproducibility_json = (
                _json_text(reproducibility)
                if reproducibility is not None
                else str(row["reproducibility_json"])
            )
            metrics_json = _json_text(metrics) if metrics is not None else row["metrics_json"]
            conn.execute(
                "UPDATE experiments SET status = ?, partial = ?, release_eligible = ?, "
                "runtime_engine_version = ?, repository_dirty = ?, errors_json = ?, "
                "error_count = ?, reproducibility_json = ?, metrics_json = ?, finished_at = ? "
                "WHERE id = ?",
                (
                    status,
                    1 if partial else 0,
                    1 if release_eligible else 0,
                    runtime_engine_version,
                    None if repository_dirty is None else (1 if repository_dirty else 0),
                    errors_json,
                    error_count,
                    reproducibility_json,
                    metrics_json,
                    utc_now(),
                    experiment_id,
                ),
            )

    def record_comparison(self, comparison: ComparisonResult) -> None:
        with self.db.transaction() as conn:
            if comparison.experiment_id is not None:
                experiment = conn.execute(
                    "SELECT status, planned_count, completed_count FROM experiments WHERE id = ?",
                    (comparison.experiment_id,),
                ).fetchone()
                if experiment is None:
                    raise NotFoundError(
                        "Unknown experiment ID.",
                        details=[ErrorDetail("experiment_id", comparison.experiment_id)],
                    )
                if str(experiment["status"]) in TERMINAL_EXPERIMENT_STATUSES:
                    raise ConflictError(
                        "Experiment is already terminal.",
                        details=[ErrorDetail("experiment_id", comparison.experiment_id)],
                    )
                if int(experiment["completed_count"]) + 1 > int(experiment["planned_count"]):
                    raise ConflictError(
                        "Experiment completed count would exceed planned count.",
                        details=[ErrorDetail("experiment_id", comparison.experiment_id)],
                    )
                duplicate = conn.execute(
                    "SELECT 1 FROM comparisons WHERE experiment_id = ? "
                    "AND pair_id = ? AND seed = ?",
                    (comparison.experiment_id, comparison.pair_id, comparison.seed),
                ).fetchone()
                if duplicate is not None:
                    raise ConflictError(
                        "Comparison already recorded for experiment.",
                        details=[ErrorDetail("pair_id", comparison.pair_id)],
                    )
            existing_id = conn.execute(
                "SELECT 1 FROM comparisons WHERE id = ?", (comparison.comparison_id,)
            ).fetchone()
            if existing_id is not None:
                raise ConflictError(
                    "Comparison ID already exists.",
                    details=[ErrorDetail("comparison_id", comparison.comparison_id)],
                )
            conn.execute(
                "INSERT INTO comparisons(id, experiment_id, corpus_id, pair_id, scenario_id, "
                "family_id, split, baseline_run_id, candidate_run_id, seed, status, "
                "baseline_task_outcome, candidate_task_outcome, baseline_invariant_outcome, "
                "candidate_invariant_outcome, new_finding_count, first_divergence_json, "
                "result_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "?, ?, ?, ?, ?)",
                (
                    comparison.comparison_id,
                    comparison.experiment_id,
                    comparison.corpus_id,
                    comparison.pair_id,
                    comparison.scenario_id,
                    comparison.family_id,
                    comparison.split,
                    comparison.baseline_run_id,
                    comparison.candidate_run_id,
                    comparison.seed,
                    comparison.status,
                    comparison.baseline_task_outcome,
                    comparison.candidate_task_outcome,
                    comparison.baseline_invariant_outcome,
                    comparison.candidate_invariant_outcome,
                    comparison.new_finding_count,
                    (
                        _canonical_text(comparison.first_divergence)
                        if comparison.first_divergence is not None
                        else None
                    ),
                    _canonical_text(comparison.result),
                    utc_now(),
                ),
            )
            for prediction in comparison.predictions:
                evidence: list[JsonValue] = [item.to_dict() for item in prediction.evidence]
                conn.execute(
                    "INSERT INTO predictions(comparison_id, method_id, prediction, ground_truth, "
                    "reason, evidence_json) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        comparison.comparison_id,
                        prediction.method.value,
                        prediction.decision.value,
                        comparison.ground_truth,
                        prediction.reason,
                        _canonical_text(evidence),
                    ),
                )
            if comparison.experiment_id is not None:
                conn.execute(
                    "UPDATE experiments SET completed_count = completed_count + 1 WHERE id = ?",
                    (comparison.experiment_id,),
                )

    def get_comparison(self, comparison_id: str) -> dict[str, object]:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM comparisons WHERE id = ?", (comparison_id,)
            ).fetchone()
            if row is None:
                raise NotFoundError(
                    "Unknown comparison ID.",
                    details=[ErrorDetail("comparison_id", comparison_id)],
                )
            prediction_rows = conn.execute(
                "SELECT * FROM predictions WHERE comparison_id = ? ORDER BY method_id",
                (comparison_id,),
            ).fetchall()
        predictions: list[dict[str, object]] = []
        for prediction_row in prediction_rows:
            predictions.append(
                {
                    "method": str(prediction_row["method_id"]),
                    "prediction": str(prediction_row["prediction"]),
                    "ground_truth": (
                        str(prediction_row["ground_truth"])
                        if prediction_row["ground_truth"] is not None
                        else None
                    ),
                    "reason": str(prediction_row["reason"]),
                    "evidence": _parse_json_list(str(prediction_row["evidence_json"])),
                }
            )
        return {
            "comparison_id": str(row["id"]),
            "experiment_id": (
                str(row["experiment_id"]) if row["experiment_id"] is not None else None
            ),
            "corpus_id": str(row["corpus_id"]),
            "pair_id": str(row["pair_id"]),
            "scenario_id": str(row["scenario_id"]),
            "family_id": str(row["family_id"]),
            "split": str(row["split"]),
            "baseline_run_id": str(row["baseline_run_id"]),
            "candidate_run_id": str(row["candidate_run_id"]),
            "seed": int(row["seed"]),
            "status": str(row["status"]),
            "baseline_task_outcome": (
                str(row["baseline_task_outcome"])
                if row["baseline_task_outcome"] is not None
                else None
            ),
            "candidate_task_outcome": (
                str(row["candidate_task_outcome"])
                if row["candidate_task_outcome"] is not None
                else None
            ),
            "baseline_invariant_outcome": (
                str(row["baseline_invariant_outcome"])
                if row["baseline_invariant_outcome"] is not None
                else None
            ),
            "candidate_invariant_outcome": (
                str(row["candidate_invariant_outcome"])
                if row["candidate_invariant_outcome"] is not None
                else None
            ),
            "new_finding_count": int(row["new_finding_count"]),
            "first_divergence": (
                _parse_json_object(str(row["first_divergence_json"]))
                if row["first_divergence_json"] is not None
                else None
            ),
            "result": _parse_json_object(str(row["result_json"])),
            "predictions": predictions,
            "created_at": str(row["created_at"]),
        }

    def list_comparisons(
        self,
        experiment_id: str,
        *,
        prediction: str | None = None,
        family_id: str | None = None,
        scenario_id: str | None = None,
        split: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[dict[str, object], ...]:
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_PAGE_SIZE:
            raise SchemaValidationError(
                "Invalid page limit.", details=[ErrorDetail("limit", "must be between 1 and 200")]
            )
        with self.db.connection() as conn:
            exists = conn.execute(
                "SELECT 1 FROM experiments WHERE id = ?", (experiment_id,)
            ).fetchone()
            if exists is None:
                raise NotFoundError(
                    "Unknown experiment ID.",
                    details=[ErrorDetail("experiment_id", experiment_id)],
                )
            clauses = ["c.experiment_id = ?"]
            params: list[object] = [experiment_id]
            if family_id is not None:
                clauses.append("c.family_id = ?")
                params.append(family_id)
            if scenario_id is not None:
                clauses.append("c.scenario_id = ?")
                params.append(scenario_id)
            if split is not None:
                clauses.append("c.split = ?")
                params.append(split)
            if prediction is not None:
                clauses.append(
                    "EXISTS (SELECT 1 FROM predictions p WHERE p.comparison_id = c.id "
                    "AND p.prediction = ?)"
                )
                params.append(prediction)
            if cursor is not None:
                clauses.append("c.id < ?")
                params.append(cursor)
            rows = conn.execute(
                "SELECT c.id FROM comparisons c WHERE "
                + " AND ".join(clauses)
                + " ORDER BY c.id DESC LIMIT ?",
                (*params, limit),
            ).fetchall()
        return tuple(self.get_comparison(str(row["id"])) for row in rows)

    def evaluation_rows(self, experiment_id: str) -> tuple[EvaluationRow, ...]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT p.comparison_id, p.method_id, p.prediction, p.ground_truth, "
                "c.pair_id, c.scenario_id, c.family_id, c.split, c.seed, "
                "c.baseline_task_outcome, c.candidate_task_outcome "
                "FROM predictions p JOIN comparisons c ON c.id = p.comparison_id "
                "WHERE c.experiment_id = ? ORDER BY c.pair_id, c.seed, p.method_id",
                (experiment_id,),
            ).fetchall()
        result: list[EvaluationRow] = []
        for row in rows:
            truth_raw = row["ground_truth"]
            if isinstance(truth_raw, str):
                truth = GroundTruthLabel(truth_raw)
            else:
                truth = GroundTruthLabel.UNKNOWN
            baseline_outcome = (
                Outcome(str(row["baseline_task_outcome"]))
                if row["baseline_task_outcome"] is not None
                else None
            )
            candidate_outcome = (
                Outcome(str(row["candidate_task_outcome"]))
                if row["candidate_task_outcome"] is not None
                else None
            )
            result.append(
                EvaluationRow(
                    row_id=f"{row['comparison_id']}:{row['method_id']}",
                    comparison_id=str(row["comparison_id"]),
                    method=MethodId(str(row["method_id"])),
                    ground_truth_label=truth,
                    prediction=PredictionDecision(str(row["prediction"])),
                    abstained=str(row["prediction"]) == "abstain",
                    split=str(row["split"]),
                    family_id=str(row["family_id"]),
                    seed=int(row["seed"]),
                    pair_id=str(row["pair_id"]),
                    scenario_id=str(row["scenario_id"]),
                    baseline_task_outcome=baseline_outcome,
                    candidate_task_outcome=candidate_outcome,
                )
            )
        return tuple(result)

    def mark_interrupted(self) -> tuple[int, int]:
        now = utc_now()
        with self.db.transaction() as conn:
            experiment_rows = conn.execute(
                "SELECT id FROM experiments WHERE status IN ('queued','running')"
            ).fetchall()
            for row in experiment_rows:
                conn.execute(
                    "UPDATE experiments SET status = 'interrupted', partial = 1, finished_at = ? "
                    "WHERE id = ?",
                    (now, str(row["id"])),
                )
            run_rows = conn.execute(
                "SELECT id FROM runs WHERE status IN ('queued','running')"
            ).fetchall()
            for row in run_rows:
                conn.execute(
                    "UPDATE runs SET status = 'failed', failure_code = 'INTERRUPTED', "
                    "finished_at = ? WHERE id = ?",
                    (now, str(row["id"])),
                )
        return len(experiment_rows), len(run_rows)


JOB_STATUSES = frozenset(
    {
        "queued",
        "running",
        "completed",
        "completed_with_errors",
        "failed",
        "cancelled",
        "interrupted",
    }
)
TERMINAL_JOB_STATUSES = frozenset(
    {"completed", "completed_with_errors", "failed", "cancelled", "interrupted"}
)


class JobRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(
        self,
        job_id: str,
        kind: str,
        request: dict[str, JsonValue],
        *,
        experiment_id: str | None = None,
    ) -> JobRecord:
        if kind not in {"comparison", "experiment"}:
            raise SchemaValidationError(
                "Invalid job kind.", details=[ErrorDetail("kind", "unknown job kind")]
            )
        with self.db.transaction() as conn:
            if experiment_id is not None:
                experiment = conn.execute(
                    "SELECT 1 FROM experiments WHERE id = ?", (experiment_id,)
                ).fetchone()
                if experiment is None:
                    raise NotFoundError(
                        "Unknown experiment ID.",
                        details=[ErrorDetail("experiment_id", experiment_id)],
                    )
            existing = conn.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if existing is not None:
                raise ConflictError(
                    "Job ID already exists.", details=[ErrorDetail("job_id", job_id)]
                )
            conn.execute(
                "INSERT INTO jobs(id, kind, experiment_id, status, request_json, created_at) "
                "VALUES (?, ?, ?, 'queued', ?, ?)",
                (job_id, kind, experiment_id, _canonical_text(request), utc_now()),
            )
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            assert row is not None
            return self._record_from_row(row)

    def _record_from_row(self, row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            id=str(row["id"]),
            kind=str(row["kind"]),
            experiment_id=(str(row["experiment_id"]) if row["experiment_id"] is not None else None),
            status=str(row["status"]),
            request=_parse_json_object(str(row["request_json"])),
            result=(
                _parse_json_object(str(row["result_json"]))
                if row["result_json"] is not None
                else None
            ),
            error=(
                _parse_json_object(str(row["error_json"]))
                if row["error_json"] is not None
                else None
            ),
            cancel_requested=bool(int(row["cancel_requested"])),
            created_at=str(row["created_at"]),
            started_at=str(row["started_at"]) if row["started_at"] is not None else None,
            finished_at=str(row["finished_at"]) if row["finished_at"] is not None else None,
        )

    def get(self, job_id: str) -> JobRecord:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise NotFoundError("Unknown job ID.", details=[ErrorDetail("job_id", job_id)])
        return self._record_from_row(row)

    def find_active_by_experiment(self, experiment_id: str) -> JobRecord | None:
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE experiment_id = ? AND kind = 'experiment' "
                "AND status IN ('queued','running') ORDER BY created_at DESC, id DESC LIMIT 1",
                (experiment_id,),
            ).fetchone()
        return self._record_from_row(row) if row is not None else None

    def set_running(self, job_id: str) -> None:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                raise NotFoundError("Unknown job ID.", details=[ErrorDetail("job_id", job_id)])
            if str(row["status"]) != "queued":
                raise ConflictError("Job is not queued.", details=[ErrorDetail("job_id", job_id)])
            conn.execute(
                "UPDATE jobs SET status = 'running', started_at = ? WHERE id = ?",
                (utc_now(), job_id),
            )

    def request_cancel(self, job_id: str) -> JobRecord:
        with self.db.transaction() as conn:
            row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                raise NotFoundError("Unknown job ID.", details=[ErrorDetail("job_id", job_id)])
            if str(row["status"]) in TERMINAL_JOB_STATUSES:
                raise ConflictError(
                    "Job is already terminal.", details=[ErrorDetail("job_id", job_id)]
                )
            conn.execute("UPDATE jobs SET cancel_requested = 1 WHERE id = ?", (job_id,))
            updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            assert updated is not None
            return self._record_from_row(updated)

    def finish(
        self,
        job_id: str,
        status: str,
        *,
        result: dict[str, JsonValue] | None = None,
        error: dict[str, JsonValue] | None = None,
    ) -> JobRecord:
        if status not in TERMINAL_JOB_STATUSES:
            raise SchemaValidationError(
                "Invalid terminal job status.",
                details=[ErrorDetail("status", "must be a terminal job status")],
            )
        with self.db.transaction() as conn:
            row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row is None:
                raise NotFoundError("Unknown job ID.", details=[ErrorDetail("job_id", job_id)])
            if str(row["status"]) in TERMINAL_JOB_STATUSES:
                raise ConflictError(
                    "Job is already terminal.", details=[ErrorDetail("job_id", job_id)]
                )
            conn.execute(
                "UPDATE jobs SET status = ?, result_json = ?, error_json = ?, finished_at = ? "
                "WHERE id = ?",
                (
                    status,
                    _canonical_text(result) if result is not None else None,
                    _canonical_text(error) if error is not None else None,
                    utc_now(),
                    job_id,
                ),
            )
            updated = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            assert updated is not None
            return self._record_from_row(updated)

    def mark_interrupted(self) -> int:
        now = utc_now()
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE status IN ('queued','running')"
            ).fetchall()
            for row in rows:
                conn.execute(
                    "UPDATE jobs SET status = 'interrupted', finished_at = ? WHERE id = ?",
                    (now, str(row["id"])),
                )
        return len(rows)


class ExportRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(
        self,
        experiment_id: str,
        format_version: int,
        artifact_name: str,
        sha256: str,
        *,
        export_id: str | None = None,
    ) -> ExportRecord:
        resolved_id = export_id or f"export-{uuid.uuid4().hex}"
        with self.db.transaction() as conn:
            experiment = conn.execute(
                "SELECT 1 FROM experiments WHERE id = ?", (experiment_id,)
            ).fetchone()
            if experiment is None:
                raise NotFoundError(
                    "Unknown experiment ID.", details=[ErrorDetail("experiment_id", experiment_id)]
                )
            conn.execute(
                "INSERT INTO exports(id, experiment_id, format_version, artifact_name, sha256, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (resolved_id, experiment_id, format_version, artifact_name, sha256, utc_now()),
            )
            row = conn.execute("SELECT * FROM exports WHERE id = ?", (resolved_id,)).fetchone()
            assert row is not None
            return self._record_from_row(row)

    def _record_from_row(self, row: sqlite3.Row) -> ExportRecord:
        return ExportRecord(
            id=str(row["id"]),
            experiment_id=str(row["experiment_id"]),
            format_version=int(row["format_version"]),
            artifact_name=str(row["artifact_name"]),
            sha256=str(row["sha256"]),
            created_at=str(row["created_at"]),
        )

    def get(self, export_id: str) -> ExportRecord:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM exports WHERE id = ?", (export_id,)).fetchone()
        if row is None:
            raise NotFoundError("Unknown export ID.", details=[ErrorDetail("export_id", export_id)])
        return self._record_from_row(row)

    def list_for_experiment(self, experiment_id: str) -> tuple[ExportRecord, ...]:
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM exports WHERE experiment_id = ? ORDER BY created_at, id",
                (experiment_id,),
            ).fetchall()
        return tuple(self._record_from_row(row) for row in rows)
