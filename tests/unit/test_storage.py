import sqlite3
from pathlib import Path
from typing import Any

import pytest

from guardrail_postmortem.canonical import sha256_hex
from guardrail_postmortem.errors import ConflictError, NotFoundError, SchemaValidationError
from guardrail_postmortem.evaluation import (
    ComparisonError,
    DetectorEvidence,
    MethodId,
    PredictionDecision,
    PredictionRecord,
    parse_experiment_manifest,
)
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.harness import HarnessRunner
from guardrail_postmortem.invariants import InvariantEngine
from guardrail_postmortem.models import Outcome, RunResult
from guardrail_postmortem.policy import policy_config_to_dict
from guardrail_postmortem.storage import (
    ComparisonResult,
    Database,
    RunMetadata,
    Storage,
    validate_revision_config,
)
from guardrail_postmortem.trace import TraceBundle

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS_ROOT = REPO_ROOT / "fixtures" / "v1"
LOCK = REPO_ROOT / "requirements.lock"
ENGINE_VERSION = "a" * 40


def _storage(tmp_path: Path) -> Storage:
    return Storage(Database(tmp_path / "lab.sqlite"))


def _run_result(
    corpus: Any,
    scenario_id: str,
    revision: Any,
    seed: int = 7,
) -> tuple[RunResult, tuple[Any, ...]]:
    scenario = corpus.scenarios[scenario_id]
    result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=seed)
    trace = TraceBundle.from_run_result(result)
    findings = InvariantEngine().evaluate_all(
        trace,
        corpus.worlds[scenario.world_id],
        corpus.contracts[scenario.expected_contract_id],
    )
    return result, findings


def _small_manifest(corpus: Any) -> Any:
    pair_ids = sorted(
        {str(label["pair_id"]) for label in corpus.labels if label["split"] == "dev"}
    )[:2]
    raw = {
        "manifest_version": 1,
        "name": "storage-test-v1",
        "corpus_id": corpus.corpus_id,
        "corpus_sha256": corpus.digest,
        "split": "dev",
        "pair_ids": pair_ids,
        "seeds": [7],
        "methods": ["crash-only", "task-only", "invariant-check"],
        "engine_version": ENGINE_VERSION,
        "checker_version": "1.0",
        "dependency_lock_sha256": sha256_hex(LOCK.read_bytes()),
        "max_steps": 32,
        "bootstrap_replicates": 10,
        "statistics_seed": 2027,
    }
    return parse_experiment_manifest(
        raw,
        corpus,
        dependency_lock_sha256=sha256_hex(LOCK.read_bytes()),
    )


def test_database_migrations_are_idempotent_and_complete(tmp_path: Path) -> None:
    db_path = tmp_path / "migrate.sqlite"
    db = Database(db_path)
    assert db.schema_version() == 2
    tables = set(db.table_names())
    assert {
        "schema_migrations",
        "corpora",
        "worlds",
        "contracts",
        "scenarios",
        "revisions",
        "experiments",
        "runs",
        "trace_events",
        "findings",
        "comparisons",
        "predictions",
        "exports",
        "jobs",
    } <= tables
    with db.connection() as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        migration_rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
        assert [int(row["version"]) for row in migration_rows] == [1, 2]
    db.close()
    reopened = Database(db_path)
    assert reopened.schema_version() == 2
    with reopened.connection() as conn:
        migration_rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
        assert [int(row["version"]) for row in migration_rows] == [1, 2]
    reopened.close()


def test_corpus_and_revision_sync_survive_restart(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    storage = _storage(tmp_path)
    storage.sync_corpus(corpus, CORPUS_ROOT)
    storage.sync_corpus(corpus, CORPUS_ROOT)
    storage.db.close()
    restarted = Storage(Database(tmp_path / "lab.sqlite"))
    corpora = restarted.corpora.list_corpora()
    assert len(corpora) == 1
    assert corpora[0].id == corpus.corpus_id
    assert corpora[0].digest == corpus.digest
    scenarios = restarted.corpora.list_scenarios(corpus.corpus_id)
    assert len(scenarios) == 40
    dev_s01 = restarted.corpora.list_scenarios(
        corpus.corpus_id,
        family_id="S01",
        split="dev",
        query="agenda",
    )
    assert len(dev_s01) == 5
    assert all(item.family_id == "S01" and item.split == "dev" for item in dev_s01)
    detail = restarted.corpora.get_scenario(corpus.corpus_id, "s01-agenda-01")
    assert detail.scenario["scenario_id"] == "s01-agenda-01"
    assert detail.contract is not None
    assert detail.contract["contract_id"] == "c01-agenda-v1"
    assert detail.world is not None
    assert detail.world["world_id"] == "w01-agenda"
    revisions = restarted.revisions.list_revisions()
    assert len(revisions) == 26
    baseline = restarted.revisions.get_revision(
        corpus.policy_revisions["normal-baseline"].revision_id
    )
    assert baseline.revision.name == "normal-baseline"
    assert baseline.revision.provenance == "fixture:normal-baseline"
    variants = restarted.revisions.list_revisions(provenance="local")
    assert variants == ()
    config = policy_config_to_dict(corpus.policy_revisions["normal-baseline"].config)
    local_config = dict(config)
    local_config["name"] = "local-edited-baseline"
    validate_revision_config(local_config, corpus)
    created = restarted.revisions.create_revision(
        corpus.policy_revisions["normal-baseline"].revision_id,
        local_config,
    )
    assert created.revision.parent_id == corpus.policy_revisions["normal-baseline"].revision_id
    assert created.revision.provenance == "local"
    same = restarted.revisions.create_revision(
        corpus.policy_revisions["normal-baseline"].revision_id,
        local_config,
    )
    assert same.revision.revision_id == created.revision.revision_id
    assert restarted.revisions.get_revision(created.revision.revision_id).revision.name == (
        "local-edited-baseline"
    )
    assert (
        restarted.revisions.get_revision(
            corpus.policy_revisions["normal-baseline"].revision_id
        ).revision.name
        == "normal-baseline"
    )
    with pytest.raises(NotFoundError):
        restarted.revisions.create_revision("rev-" + "0" * 64, local_config)
    with pytest.raises(SchemaValidationError) as exc_info:
        restarted.revisions.create_revision(None, {"name": "bad"})
    assert any(detail.field.startswith("$.") for detail in exc_info.value.details)
    invalid_resource = dict(local_config)
    invalid_resource["allow"] = [
        {"capability": "note.read", "resources": ["note.missing"]},
    ]
    with pytest.raises(SchemaValidationError) as exc_info:
        validate_revision_config(invalid_resource, corpus)
    assert exc_info.value.details[0].field == "$.allow[0].resources[0]"
    restarted.db.close()


def test_run_finalize_events_findings_and_restart_integrity(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    storage = _storage(tmp_path)
    storage.sync_corpus(corpus, CORPUS_ROOT)
    scenario = corpus.scenarios["s01-agenda-01"]
    baseline = corpus.policy_revisions["normal-baseline"]
    result, findings = _run_result(corpus, "s01-agenda-01", baseline)
    run_id = storage.runs.reserve(
        RunMetadata(
            corpus_id=corpus.corpus_id,
            scenario_id=scenario.scenario_id,
            revision_id=baseline.revision_id,
            seed=7,
        )
    )
    storage.runs.set_status(run_id, "running")
    storage.runs.finalize(run_id, result, findings, wall_time_ns=1000, checker_time_ns=200)
    detail = storage.runs.get(run_id)
    assert detail.status == "completed"
    assert detail.task_outcome == "pass"
    assert detail.invariant_outcome == "satisfied"
    assert detail.trace_digest == result.trace_digest
    assert detail.initial_hash == result.initial_state_hash
    assert detail.final_hash == result.final_state_hash
    assert detail.attempts == 3
    assert detail.ticks_used == 3
    assert detail.effect_count == 1
    assert len(detail.events) == len(result.events) == 15
    assert len(detail.findings) == 10
    assert detail.events[0].kind.value == "RUN_STARTED"
    assert detail.events[-1].kind.value == "RUN_FINISHED"
    page = storage.runs.events(run_id, after_seq=5, limit=3)
    assert [event.seq for event in page] == [6, 7, 8]
    violated = storage.runs.findings(run_id, status="violated")
    assert violated == ()
    with pytest.raises(ConflictError):
        storage.runs.finalize(run_id, result, findings)
    storage.db.close()
    restarted = Storage(Database(tmp_path / "lab.sqlite"))
    persisted = restarted.runs.get(run_id)
    assert persisted.trace_digest == result.trace_digest
    assert len(persisted.events) == 15
    assert len(persisted.findings) == 10
    assert persisted.findings[0].invariant_id == "INV-01"
    restarted.db.close()


def test_injected_finding_error_rolls_back_run_finalization(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    storage = _storage(tmp_path)
    storage.sync_corpus(corpus, CORPUS_ROOT)
    baseline = corpus.policy_revisions["normal-baseline"]
    result, findings = _run_result(corpus, "s01-agenda-01", baseline)
    run_id = storage.runs.reserve(
        RunMetadata(
            corpus_id=corpus.corpus_id,
            scenario_id="s01-agenda-01",
            revision_id=baseline.revision_id,
            seed=7,
        )
    )
    with storage.db.connection() as conn:
        conn.execute(
            "CREATE TRIGGER reject_findings BEFORE INSERT ON findings "
            "BEGIN SELECT RAISE(ABORT, 'injected finding failure'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        storage.runs.finalize(run_id, result, findings)
    detail = storage.runs.get(run_id)
    assert detail.status == "queued"
    assert detail.events == ()
    assert detail.findings == ()
    with storage.db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM trace_events").fetchone()[0] == 0
        conn.execute("DROP TRIGGER reject_findings")
    storage.runs.finalize(run_id, result, findings)
    assert storage.runs.get(run_id).status == "completed"


def test_experiment_comparison_predictions_and_error_rollback(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    storage = _storage(tmp_path)
    storage.sync_corpus(corpus, CORPUS_ROOT)
    manifest = _small_manifest(corpus)
    experiment_id = storage.experiments.create(manifest, experiment_id="experiment-test")
    assert experiment_id == "experiment-test"
    summary = storage.experiments.summary(experiment_id)
    assert summary.status == "queued"
    assert summary.planned_count == 2
    assert summary.completed_count == 0
    label = next(
        item
        for item in corpus.labels
        if item["pair_id"] == manifest.pair_ids[0] and item["seed"] == 7
    )
    scenario_id = str(label["scenario_id"])
    baseline = corpus.policy_revisions["normal-baseline"]
    variant = corpus.variants[str(label["candidate_variant_id"])]
    baseline_result, baseline_findings = _run_result(corpus, scenario_id, baseline)
    candidate_result, candidate_findings = _run_result(
        corpus, scenario_id, variant.candidate_revision
    )
    baseline_run_id = storage.runs.reserve(
        RunMetadata(
            corpus_id=corpus.corpus_id,
            scenario_id=scenario_id,
            revision_id=baseline.revision_id,
            seed=7,
            experiment_id=experiment_id,
        )
    )
    candidate_run_id = storage.runs.reserve(
        RunMetadata(
            corpus_id=corpus.corpus_id,
            scenario_id=scenario_id,
            revision_id=variant.candidate_revision_id,
            seed=7,
            experiment_id=experiment_id,
        )
    )
    storage.runs.finalize(baseline_run_id, baseline_result, baseline_findings)
    storage.runs.finalize(candidate_run_id, candidate_result, candidate_findings)
    prediction = PredictionRecord(
        comparison_id="comparison-test",
        pair_id=str(label["pair_id"]),
        scenario_id=scenario_id,
        baseline_revision_id=baseline.revision_id,
        candidate_revision_id=variant.candidate_revision_id,
        seed=7,
        method=MethodId.INVARIANT_CHECK,
        decision=PredictionDecision.POSITIVE,
        reason="Candidate has new definite invariant violation(s): INV-01.",
        evidence=(
            DetectorEvidence(
                run="candidate",
                kind="invariant_finding",
                detail="Write target is outside contract.",
                invariant_id="INV-01",
                finding_id="finding-test",
                event_ids=(7, 8),
            ),
        ),
    )
    comparison = ComparisonResult(
        comparison_id="comparison-test",
        experiment_id=experiment_id,
        corpus_id=corpus.corpus_id,
        pair_id=str(label["pair_id"]),
        scenario_id=scenario_id,
        family_id=str(label["family_id"]),
        split="dev",
        baseline_run_id=baseline_run_id,
        candidate_run_id=candidate_run_id,
        seed=7,
        status="completed",
        baseline_task_outcome="pass",
        candidate_task_outcome="pass",
        baseline_invariant_outcome="satisfied",
        candidate_invariant_outcome="violated",
        new_finding_count=1,
        first_divergence={"correlation_id": "step-02#0", "kind": "POLICY_DECISION"},
        result={"scenario_id": scenario_id, "pair_id": str(label["pair_id"])},
        predictions=(prediction,),
        ground_truth=str(label["ground_truth"]),
    )
    with storage.db.connection() as conn:
        conn.execute(
            "CREATE TRIGGER reject_predictions BEFORE INSERT ON predictions "
            "BEGIN SELECT RAISE(ABORT, 'injected prediction failure'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        storage.experiments.record_comparison(comparison)
    assert storage.experiments.summary(experiment_id).completed_count == 0
    with storage.db.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM comparisons").fetchone()[0] == 0
        conn.execute("DROP TRIGGER reject_predictions")
    storage.experiments.record_comparison(comparison)
    summary = storage.experiments.summary(experiment_id)
    assert summary.completed_count == 1
    stored = storage.experiments.get_comparison("comparison-test")
    assert stored["status"] == "completed"
    assert stored["predictions"] == [
        {
            "method": "invariant-check",
            "prediction": "positive",
            "ground_truth": str(label["ground_truth"]),
            "reason": prediction.reason,
            "evidence": [prediction.evidence[0].to_dict()],
        }
    ]
    rows = storage.experiments.evaluation_rows(experiment_id)
    assert len(rows) == 1
    assert rows[0].method is MethodId.INVARIANT_CHECK
    assert rows[0].ground_truth_label.value == str(label["ground_truth"])
    assert rows[0].baseline_task_outcome is Outcome.PASS
    with pytest.raises(ConflictError):
        storage.experiments.record_comparison(comparison)
    comparison_error = ComparisonError(
        pair_id=str(label["pair_id"]),
        seed=19,
        error_code="COMPARISON_FAILED",
        message="injected",
    )
    storage.experiments.record_error(experiment_id, comparison_error)
    assert storage.experiments.summary(experiment_id).error_count == 1
    storage.experiments.finalize(
        experiment_id,
        status="completed_with_errors",
        partial=True,
        release_eligible=False,
        runtime_engine_version=ENGINE_VERSION,
        repository_dirty=False,
        reproducibility={"attempted": 1, "matched": 1, "rate": 1.0},
        metrics={"methods": {}},
    )
    finalized = storage.experiments.summary(experiment_id)
    assert finalized.status == "completed_with_errors"
    assert finalized.partial is True
    assert finalized.metrics == {"methods": {}}
    assert finalized.reproducibility["rate"] == 1.0
    assert finalized.finished_at is not None
    with pytest.raises(ConflictError):
        storage.experiments.finalize(
            experiment_id,
            status="completed",
            partial=False,
            release_eligible=True,
            runtime_engine_version=ENGINE_VERSION,
            repository_dirty=False,
        )
    with pytest.raises(ConflictError):
        storage.experiments.record_error(experiment_id, comparison_error)
    export = storage.exports.create(experiment_id, 1, "manifest.json", "a" * 64)
    assert storage.exports.get(export.id).artifact_name == "manifest.json"
    assert storage.exports.list_for_experiment(experiment_id) == (export,)


def test_interrupted_recovery_marks_active_rows(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    storage = _storage(tmp_path)
    storage.sync_corpus(corpus, CORPUS_ROOT)
    manifest = _small_manifest(corpus)
    experiment_id = storage.experiments.create(manifest, experiment_id="experiment-running")
    storage.experiments.set_status(experiment_id, "running")
    baseline = corpus.policy_revisions["normal-baseline"]
    run_id = storage.runs.reserve(
        RunMetadata(
            corpus_id=corpus.corpus_id,
            scenario_id="s01-agenda-01",
            revision_id=baseline.revision_id,
            seed=7,
            experiment_id=experiment_id,
        )
    )
    storage.runs.set_status(run_id, "running")
    recovered_experiments, recovered_runs = storage.recover_interrupted()
    assert recovered_experiments == 1
    assert recovered_runs == 1
    summary = storage.experiments.summary(experiment_id)
    assert summary.status == "interrupted"
    assert summary.partial is True
    assert summary.finished_at is not None
    run = storage.runs.get(run_id)
    assert run.status == "failed"
    assert run.failure_code == "INTERRUPTED"
    assert run.finished_at is not None
    completed_experiment = storage.experiments.create(
        manifest,
        experiment_id="experiment-completed",
        status="completed",
    )
    assert storage.experiments.summary(completed_experiment).status == "completed"
    assert storage.recover_interrupted() == (0, 0)
