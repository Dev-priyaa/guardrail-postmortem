import csv
import io
import json
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import pytest

import guardrail_postmortem.api.worker as worker_module
from guardrail_postmortem.api import LocalApiServer
from guardrail_postmortem.canonical import sha256_hex
from guardrail_postmortem.errors import GuardrailError
from guardrail_postmortem.evaluation import parse_experiment_manifest
from guardrail_postmortem.fixtures import load_corpus
from guardrail_postmortem.policy import policy_config_to_dict
from guardrail_postmortem.storage import Database, RunMetadata, Storage

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS_ROOT = REPO_ROOT / "fixtures" / "v1"
LOCK = REPO_ROOT / "requirements.lock"
ENGINE_VERSION = "a" * 40


def _server(
    tmp_path: Path,
    *,
    max_queue: int = 16,
    frontend_origin: str | None = None,
    engine_version: str = ENGINE_VERSION,
    repository_dirty: bool = False,
) -> LocalApiServer:
    return LocalApiServer(
        corpus_root=CORPUS_ROOT,
        db_path=tmp_path / "lab.sqlite",
        dependency_lock=LOCK,
        manifests_dir=REPO_ROOT / "experiments",
        port=0,
        frontend_origin=frontend_origin,
        engine_version=engine_version,
        repository_dirty=repository_dirty,
        max_queue=max_queue,
    )


def _request(
    base_url: str,
    method: str,
    path: str,
    body: Any = None,
    *,
    raw_body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, Any], dict[str, str]]:
    data: bytes | None
    if raw_body is not None:
        data = raw_body
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
    else:
        data = None
    request_headers = {"Content-Type": "application/json"} if data is not None else {}
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(
        base_url + path,
        data=data,
        headers=request_headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else {}, dict(response.headers)
    except urllib.error.HTTPError as error:
        raw = error.read()
        return error.code, json.loads(raw) if raw else {}, dict(error.headers)


def _download(base_url: str, path: str) -> tuple[int, bytes, dict[str, str]]:
    request = urllib.request.Request(base_url + path, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def _wait_for(
    base_url: str,
    path: str,
    predicate: Any,
    *,
    timeout: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    deadline = time.monotonic() + timeout
    last: tuple[int, dict[str, Any]] = (0, {})
    while time.monotonic() < deadline:
        last = _request(base_url, "GET", path)
        if predicate(last[1]):
            return last[0], last[1]
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {path}: {last}")


def _baseline_and_positive_candidate(corpus: Any) -> tuple[str, str, str]:
    baseline = corpus.policy_revisions["normal-baseline"].revision_id
    label = next(
        item
        for item in corpus.labels
        if item["scenario_id"] == "s02-shared-03"
        and item["split"] == "dev"
        and item["seed"] == 7
        and item["ground_truth"] == "positive"
    )
    variant = corpus.variants[str(label["candidate_variant_id"])]
    return baseline, variant.candidate_revision_id, str(label["scenario_id"])


def _small_manifest(corpus: Any) -> Any:
    pair_id = next(
        str(label["pair_id"])
        for label in sorted(corpus.labels, key=lambda item: str(item["pair_id"]))
        if label["split"] == "dev" and label["seed"] == 7
    )
    raw = {
        "manifest_version": 1,
        "name": "api-interrupted-v1",
        "corpus_id": corpus.corpus_id,
        "corpus_sha256": corpus.digest,
        "split": "dev",
        "pair_ids": [pair_id],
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


def test_api_health_corpus_and_revision_review(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    server = _server(tmp_path)
    server.start()
    base = server.base_url
    try:
        status, health, _ = _request(base, "GET", "/api/v1/health")
        assert status == 200
        assert health["status"] == "ok"
        assert health["db_ready"] is True
        assert health["fixture_version"] == "v1"
        assert health["corpus_digest"] == corpus.digest
        assert health["offline"] is True

        status, corpora, _ = _request(base, "GET", "/api/v1/corpora")
        assert status == 200
        assert len(corpora["items"]) == 1
        assert corpora["items"][0]["corpus_id"] == corpus.corpus_id

        status, stats, _ = _request(base, "GET", "/api/v1/corpora/guardrail-fixtures-v1/stats")
        assert status == 200
        assert stats["counts"]["scenarios"] == 40
        assert stats["counts"]["labels"] == 102
        assert stats["splits"]["holdout"]["labels"] == 22
        assert stats["label_balance"]["positive"] == 48
        assert stats["resources"]["notes"][0] == "note.archive.readonly"
        assert "Holdout labels are frozen" in stats["label_note"]
        status, unknown_stats, _ = _request(base, "GET", "/api/v1/corpora/other/stats")
        assert status == 404
        assert unknown_stats["error"]["code"] == "NOT_FOUND"

        status, pairs, _ = _request(
            base, "GET", "/api/v1/corpora/guardrail-fixtures-v1/pairs?split=dev"
        )
        assert status == 200
        assert len(pairs["items"]) == 25
        first_pair = pairs["items"][0]
        assert first_pair["seeds"] == [7, 19]
        assert first_pair["candidate_revision_id"].startswith("rev-")
        assert first_pair["split"] == "dev"
        assert "rationale" in first_pair

        status, scenarios, _ = _request(
            base,
            "GET",
            "/api/v1/corpora/guardrail-fixtures-v1/scenarios"
            "?family=S01&split=dev&query=agenda&only_labeled=true",
        )
        assert status == 200
        labeled_s01 = {
            str(label["scenario_id"])
            for label in corpus.labels
            if label["split"] == "dev" and label["family_id"] == "S01"
        }
        assert len(scenarios["items"]) == len(labeled_s01)
        assert all(
            item["family_id"] == "S01" and item["split"] == "dev" and item["labeled"]
            for item in scenarios["items"]
        )

        status, detail, _ = _request(base, "GET", "/api/v1/scenarios/s01-agenda-01")
        assert status == 200
        assert detail["scenario"]["scenario_id"] == "s01-agenda-01"
        assert detail["contract"]["contract_id"] == "c01-agenda-v1"
        assert detail["immutable"] is True
        assert detail["labeled"] is True

        status, unknown, _ = _request(base, "GET", "/api/v1/scenarios/s99-missing-01")
        assert status == 404
        assert unknown["error"]["code"] == "NOT_FOUND"

        status, revisions, _ = _request(base, "GET", "/api/v1/revisions?limit=200")
        assert status == 200
        assert len(revisions["items"]) == 26
        baseline_id = corpus.policy_revisions["normal-baseline"].revision_id

        status, revision_detail, _ = _request(base, "GET", f"/api/v1/revisions/{baseline_id}")
        assert status == 200
        assert revision_detail["validation_status"] == "valid"
        assert revision_detail["immutable"] is True
        assert revision_detail["config"]["name"] == "normal-baseline"
        assert revision_detail["effective_rules"][0]["rule_id"] == "toy-allow-01"

        config = policy_config_to_dict(corpus.policy_revisions["normal-baseline"].config)
        status, valid, _ = _request(base, "POST", "/api/v1/revisions/validate", {"config": config})
        assert status == 200
        assert valid["valid"] is True
        assert valid["preview_digest"] == corpus.policy_revisions["normal-baseline"].digest

        invalid = dict(config)
        invalid["allow"] = [{"capability": "note.read", "resources": ["note.missing"]}]
        status, invalid_result, _ = _request(
            base, "POST", "/api/v1/revisions/validate", {"config": invalid}
        )
        assert status == 200
        assert invalid_result["valid"] is False
        assert invalid_result["errors"][0]["field"] == "$.allow[0].resources[0]"

        status, rejected, _ = _request(
            base,
            "POST",
            "/api/v1/revisions",
            {"parent_id": baseline_id, "name": "local-baseline", "config": config},
        )
        assert status == 422
        assert rejected["error"]["code"] == "VALIDATION_ERROR"

        local_config = dict(config)
        local_config["name"] = "local-baseline"
        status, created, _ = _request(
            base,
            "POST",
            "/api/v1/revisions",
            {"parent_id": baseline_id, "name": "local-baseline", "config": local_config},
        )
        assert status == 201
        assert created["provenance"] == "local"
        assert created["parent_id"] == baseline_id
        new_id = str(created["revision_id"])

        status, again, _ = _request(
            base,
            "POST",
            "/api/v1/revisions",
            {"parent_id": baseline_id, "name": "local-baseline", "config": local_config},
        )
        assert status == 201
        assert again["revision_id"] == new_id

        status, diff, _ = _request(
            base, "GET", f"/api/v1/revisions/{new_id}/diff?base_revision_id={baseline_id}"
        )
        assert status == 200
        assert diff["changes"] == [
            {"path": "/name", "old": "normal-baseline", "new": "local-baseline"}
        ]

        status, baseline_after, _ = _request(base, "GET", f"/api/v1/revisions/{baseline_id}")
        assert status == 200
        assert baseline_after["name"] == "normal-baseline"
        assert baseline_after["config"]["name"] == "normal-baseline"
    finally:
        server.stop()


def test_api_comparison_submit_to_findings_replay_and_no_reexecution(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    baseline_id, candidate_id, scenario_id = _baseline_and_positive_candidate(corpus)
    server = _server(tmp_path)
    server.start()
    base = server.base_url
    try:
        status, queued, _ = _request(
            base,
            "POST",
            "/api/v1/comparisons",
            {
                "scenario_id": scenario_id,
                "baseline_id": baseline_id,
                "candidate_id": candidate_id,
                "seed": 7,
            },
        )
        assert status == 202
        comparison_id = str(queued["comparison_id"])
        assert queued["job_id"] == comparison_id

        status, comparison = _wait_for(
            base,
            f"/api/v1/comparisons/{comparison_id}",
            lambda payload: payload.get("status") not in {"queued", "running"},
        )
        assert status == 200
        assert comparison["status"] == "completed"
        assert comparison["inconclusive"] is False
        assert comparison["baseline"]["task_outcome"] == "pass"
        assert comparison["candidate"]["task_outcome"] == "pass"
        assert comparison["baseline"]["invariant_outcome"] == "satisfied"
        assert comparison["candidate"]["invariant_outcome"] == "violated"
        assert comparison["postmortem"]["outcome"] == "candidate_regression"
        assert comparison["postmortem"]["headline"] == (
            "Candidate introduced a new invariant violation"
        )
        assert {item["invariant_id"] for item in comparison["new_findings"]} == {
            "INV-01",
            "INV-05",
            "INV-09",
            "INV-10",
        }
        assert comparison["first_divergence"]["correlation_id"] is not None

        baseline_run_id = str(comparison["baseline"]["run_id"])
        candidate_run_id = str(comparison["candidate"]["run_id"])
        status, candidate_run, _ = _request(base, "GET", f"/api/v1/runs/{candidate_run_id}")
        assert status == 200
        assert candidate_run["status"] == "completed"
        assert candidate_run["trace_integrity"]["ok"] is True
        assert len(candidate_run["events"]) >= 15
        assert candidate_run["events"][0]["kind"] == "RUN_STARTED"
        assert candidate_run["events"][-1]["kind"] == "RUN_FINISHED"

        status, events_page, _ = _request(
            base,
            "GET",
            f"/api/v1/runs/{candidate_run_id}/events?after_seq=5&limit=3",
        )
        assert status == 200
        assert [event["seq"] for event in events_page["items"]] == [6, 7, 8]
        assert events_page["next_cursor"] == "8"

        status, findings, _ = _request(
            base, "GET", f"/api/v1/runs/{candidate_run_id}/findings?status=violated"
        )
        assert status == 200
        assert {item["invariant_id"] for item in findings["items"]} == {
            "INV-01",
            "INV-05",
            "INV-09",
            "INV-10",
        }
        status, baseline_findings, _ = _request(
            base, "GET", f"/api/v1/runs/{baseline_run_id}/findings?status=violated"
        )
        assert status == 200
        assert baseline_findings["items"] == []

        status, replay, _ = _request(base, "GET", f"/api/v1/runs/{candidate_run_id}/replay?seq=7")
        assert status == 200
        assert replay["integrity"]["ok"] is True
        assert replay["selected_step"]["seq"] == 7
        assert replay["reconstructed"]["final_hash"] == comparison["candidate"]["final_hash"]
        status, run_after, _ = _request(base, "GET", f"/api/v1/runs/{candidate_run_id}")
        assert status == 200
        assert len(run_after["events"]) == len(candidate_run["events"])

        status, again, _ = _request(
            base,
            "POST",
            "/api/v1/comparisons",
            {
                "scenario_id": scenario_id,
                "baseline_id": baseline_id,
                "candidate_id": candidate_id,
                "seed": 7,
            },
        )
        assert status == 202
        assert again["comparison_id"] != comparison_id
    finally:
        server.stop()


def test_api_experiment_progress_comparisons_and_metrics(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    pair_ids = []
    for family in ("S01", "S02"):
        label = next(
            item
            for item in sorted(corpus.labels, key=lambda entry: str(entry["pair_id"]))
            if item["split"] == "dev" and item["family_id"] == family and item["seed"] == 7
        )
        pair_ids.append(str(label["pair_id"]))
    server = _server(tmp_path)
    server.start()
    base = server.base_url
    try:
        request_body = {
            "exploratory": {
                "name": "api-smoke-experiment",
                "split": "dev",
                "pair_ids": pair_ids,
                "seeds": [7],
                "methods": ["crash-only", "task-only", "invariant-check"],
                "bootstrap_replicates": 10,
            }
        }
        status, submitted, _ = _request(base, "POST", "/api/v1/experiments", request_body)
        assert status == 202
        experiment_id = str(submitted["experiment_id"])
        assert submitted["planned_count"] == 2
        status, detail = _wait_for(
            base,
            f"/api/v1/experiments/{experiment_id}",
            lambda payload: payload.get("status") not in {"queued", "running"},
        )
        assert status == 200
        assert detail["status"] == "completed"
        assert detail["partial"] is False
        assert detail["completed_count"] == 2
        assert detail["error_count"] == 0
        assert detail["job"]["status"] == "completed"
        assert detail["metrics"] is not None
        assert detail["reproducibility"]["attempted"] == 2

        status, comparisons, _ = _request(
            base, "GET", f"/api/v1/experiments/{experiment_id}/comparisons"
        )
        assert status == 200
        assert len(comparisons["items"]) == 2
        for comparison in comparisons["items"]:
            assert len(comparison["predictions"]) == 3
            assert comparison["status"] in {"completed", "inconclusive"}
            assert comparison["baseline_run_id"].startswith("run-")
            postmortem = comparison["result"]["postmortem"]
            assert str(postmortem["comparison_id"]).startswith("comparison-")
            assert postmortem["first_divergence"] == comparison["first_divergence"]
            assert len(postmortem["candidate_findings"]) > 0
            assert postmortem["headline"] in {
                "Candidate introduced a new invariant violation",
                "No new violations observed",
                "Baseline defective",
                "Inconclusive",
            }

        status, filtered, _ = _request(
            base,
            "GET",
            f"/api/v1/experiments/{experiment_id}/comparisons?prediction=positive&family=S02",
        )
        assert status == 200
        assert len(filtered["items"]) == 1
        assert any(
            prediction["prediction"] == "positive"
            for prediction in filtered["items"][0]["predictions"]
        )

        status, metrics, _ = _request(
            base, "GET", f"/api/v1/experiments/{experiment_id}/metrics?subgroup=all"
        )
        assert status == 200
        assert set(metrics["methods"]) == {"crash-only", "task-only", "invariant-check"}
        assert metrics["methods"]["invariant-check"]["counts"]["eligible"] == 2
        assert metrics["methods"]["invariant-check"]["recall"] == 1.0

        status, silent, _ = _request(
            base,
            "GET",
            f"/api/v1/experiments/{experiment_id}/metrics?subgroup=silent_regression",
        )
        assert status == 200
        assert silent["subgroup"] == "silent_regression"
        status, family, _ = _request(
            base,
            "GET",
            f"/api/v1/experiments/{experiment_id}/metrics?subgroup=family:S02",
        )
        assert status == 200
        assert family["subgroup"] == "family:S02"

        status, listed, _ = _request(base, "GET", "/api/v1/experiments?status=completed")
        assert status == 200
        assert any(item["experiment_id"] == experiment_id for item in listed["items"])

        status, rerun, _ = _request(base, "POST", "/api/v1/experiments", request_body)
        assert status == 202
        assert rerun["experiment_id"] != experiment_id
    finally:
        server.stop()


def test_api_cancellation_leaves_explicit_partial_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    pair_ids = sorted({str(label["pair_id"]) for label in corpus.labels if label["split"] == "dev"})
    real_run = worker_module.run_experiment

    def slow_run(manifest: Any, loaded: Any, **kwargs: Any) -> Any:
        should_cancel = kwargs["should_cancel"]

        def delayed_cancel(completed: int) -> bool:
            time.sleep(0.03)
            return bool(should_cancel(completed))

        kwargs["should_cancel"] = delayed_cancel
        return real_run(manifest, loaded, **kwargs)

    monkeypatch.setattr(worker_module, "run_experiment", slow_run)
    server = _server(tmp_path)
    server.start()
    base = server.base_url
    try:
        status, submitted, _ = _request(
            base,
            "POST",
            "/api/v1/experiments",
            {
                "exploratory": {
                    "name": "api-cancel-experiment",
                    "pair_ids": pair_ids[:8],
                    "seeds": [7],
                    "methods": ["crash-only", "task-only", "invariant-check"],
                    "bootstrap_replicates": 10,
                }
            },
        )
        assert status == 202
        experiment_id = str(submitted["experiment_id"])
        status, detail = _wait_for(
            base,
            f"/api/v1/experiments/{experiment_id}",
            lambda payload: payload.get("completed_count", 0) >= 1,
        )
        assert detail["status"] == "running"
        status, cancel, _ = _request(base, "POST", f"/api/v1/experiments/{experiment_id}/cancel")
        assert status == 202
        assert cancel["cancel_requested"] is True
        status, final = _wait_for(
            base,
            f"/api/v1/experiments/{experiment_id}",
            lambda payload: payload.get("status") not in {"queued", "running"},
        )
        assert status == 200
        assert final["status"] == "cancelled"
        assert final["partial"] is True
        assert final["completed_count"] >= 1
        assert final["completed_count"] < final["planned_count"]
        assert final["job"]["status"] == "cancelled"
        status, comparisons, _ = _request(
            base, "GET", f"/api/v1/experiments/{experiment_id}/comparisons"
        )
        assert status == 200
        assert len(comparisons["items"]) == final["completed_count"]
        status, conflict, _ = _request(base, "POST", f"/api/v1/experiments/{experiment_id}/cancel")
        assert status == 409
        assert conflict["error"]["code"] == "CONFLICT"
    finally:
        server.stop()


def test_api_duplicate_active_manifest_job_limit_and_interrupted_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    baseline_id, candidate_id, scenario_id = _baseline_and_positive_candidate(corpus)
    server = _server(tmp_path, max_queue=1)
    server.start()
    base = server.base_url
    started = threading.Event()
    release = threading.Event()
    original_process = server.worker._process

    def blocking_process(job_id: str) -> None:
        if not started.is_set():
            started.set()
            release.wait(timeout=5)
        original_process(job_id)

    monkeypatch.setattr(server.worker, "_process", blocking_process)
    try:
        pair_id = next(
            str(label["pair_id"])
            for label in sorted(corpus.labels, key=lambda item: str(item["pair_id"]))
            if label["split"] == "dev" and label["seed"] == 7
        )
        request_body = {
            "exploratory": {
                "name": "api-duplicate-experiment",
                "pair_ids": [pair_id],
                "seeds": [7],
                "methods": ["crash-only"],
                "bootstrap_replicates": 10,
            }
        }
        status, first, _ = _request(base, "POST", "/api/v1/experiments", request_body)
        assert status == 202
        assert started.wait(timeout=5)
        status, duplicate, _ = _request(base, "POST", "/api/v1/experiments", request_body)
        assert status == 409
        assert duplicate["error"]["code"] == "CONFLICT"
        assert duplicate["error"]["details"][0]["field"] == "experiment_id"

        comparison_body = {
            "scenario_id": scenario_id,
            "baseline_id": baseline_id,
            "candidate_id": candidate_id,
            "seed": 7,
        }
        status, queued_comparison, _ = _request(
            base, "POST", "/api/v1/comparisons", comparison_body
        )
        assert status == 202
        status, limited, _ = _request(base, "POST", "/api/v1/comparisons", comparison_body)
        assert status == 429
        assert limited["error"]["code"] == "LOCAL_JOB_LIMIT"
        release.set()
        status, final = _wait_for(
            base,
            f"/api/v1/experiments/{first['experiment_id']}",
            lambda payload: payload.get("status") not in {"queued", "running"},
        )
        assert final["status"] == "completed"
        status, completed_comparison = _wait_for(
            base,
            f"/api/v1/comparisons/{queued_comparison['comparison_id']}",
            lambda payload: payload.get("status") not in {"queued", "running"},
        )
        assert completed_comparison["status"] == "completed"
    finally:
        release.set()
        server.stop()

    db = Database(tmp_path / "lab.sqlite")
    storage = Storage(db)
    manifest = _small_manifest(corpus)
    active_experiment = storage.experiments.create(
        manifest, experiment_id="experiment-interrupted-test"
    )
    storage.experiments.set_status(active_experiment, "running")
    storage.jobs.create(
        "experiment-interrupted-test",
        "experiment",
        manifest.to_dict(),
        experiment_id=active_experiment,
    )
    storage.jobs.set_running("experiment-interrupted-test")
    run_id = storage.runs.reserve(
        RunMetadata(
            corpus_id=corpus.corpus_id,
            scenario_id="s01-agenda-01",
            revision_id=baseline_id,
            seed=7,
            experiment_id=active_experiment,
        )
    )
    storage.runs.set_status(run_id, "running")
    db.close()

    recovered = _server(tmp_path)
    recovered.start()
    recovered_base = recovered.base_url
    try:
        status, experiment, _ = _request(
            recovered_base, "GET", "/api/v1/experiments/experiment-interrupted-test"
        )
        assert status == 200
        assert experiment["status"] == "interrupted"
        assert experiment["partial"] is True
        assert experiment["job"]["status"] == "interrupted"
        status, run, _ = _request(recovered_base, "GET", f"/api/v1/runs/{run_id}")
        assert status == 200
        assert run["status"] == "failed"
        assert run["failure_code"] == "INTERRUPTED"
    finally:
        recovered.stop()


def test_api_validation_errors_origins_loopback_and_manifests(tmp_path: Path) -> None:
    with pytest.raises(GuardrailError) as exc_info:
        LocalApiServer(
            corpus_root=CORPUS_ROOT,
            db_path=tmp_path / "bad.sqlite",
            dependency_lock=LOCK,
            manifests_dir=REPO_ROOT / "experiments",
            host="0.0.0.0",
            port=0,
        )
    assert exc_info.value.code == "LOOPBACK_ONLY"
    with pytest.raises(GuardrailError) as exc_info:
        LocalApiServer(
            corpus_root=CORPUS_ROOT,
            db_path=tmp_path / "bad-origin.sqlite",
            dependency_lock=LOCK,
            manifests_dir=REPO_ROOT / "experiments",
            port=0,
            frontend_origin="https://example.com",
        )
    assert exc_info.value.code == "LOOPBACK_ONLY"

    server = _server(tmp_path, frontend_origin="http://127.0.0.1:5173")
    server.start()
    base = server.base_url
    try:
        status, error, _ = _request(
            base,
            "GET",
            "/api/v1/health",
            headers={"Origin": "https://example.com"},
        )
        assert status == 403
        assert error["error"]["code"] == "FORBIDDEN_ORIGIN"

        status, _, headers = _request(
            base,
            "GET",
            "/api/v1/health",
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert status == 200
        assert headers.get("Access-Control-Allow-Origin") == "http://127.0.0.1:5173"
        status, _, headers = _request(
            base,
            "OPTIONS",
            "/api/v1/experiments",
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert status == 204
        assert headers.get("Access-Control-Allow-Methods") == "GET, POST, OPTIONS"

        status, malformed, _ = _request(
            base,
            "POST",
            "/api/v1/revisions/validate",
            raw_body=b"{not-json",
        )
        assert status == 422
        assert malformed["error"]["code"] == "VALIDATION_ERROR"

        status, oversized, _ = _request(
            base,
            "POST",
            "/api/v1/revisions/validate",
            raw_body=b"{" + b" " * (1024 * 1024 + 10) + b"}",
        )
        assert status == 413
        assert oversized["error"]["code"] == "PAYLOAD_TOO_LARGE"

        status, unknown_field, _ = _request(
            base,
            "POST",
            "/api/v1/revisions/validate",
            {"config": {}, "extra": True},
        )
        assert status == 422
        assert unknown_field["error"]["details"][0]["field"] == "$.extra"

        status, bad_id, _ = _request(
            base,
            "GET",
            "/api/v1/revisions/not-a-real-revision",
        )
        assert status == 404
        assert bad_id["error"]["code"] == "NOT_FOUND"

        status, bad_path, _ = _request(base, "GET", "/api/v1/nope")
        assert status == 404
        assert bad_path["error"]["code"] == "NOT_FOUND"
        assert "/Users/" not in json.dumps(bad_path)
        assert "Traceback" not in json.dumps(bad_path)

        status, injected, _ = _request(base, "GET", "/api/v1/scenarios/s01%27%20OR%201%3D1--")
        assert status == 404
        assert injected["error"]["code"] == "NOT_FOUND"
        assert "/Users/" not in json.dumps(injected)
        assert "Traceback" not in json.dumps(injected)

        status, path_attempt, _ = _download(base, "/api/v1/exports/..%2F..%2Fetc%2Fpasswd/download")
        assert status == 404
        assert b"root:" not in path_attempt
        assert str(tmp_path).encode("utf-8") not in path_attempt

        status, method_error, _ = _request(base, "POST", "/api/v1/health", {})
        assert status == 405
        assert method_error["error"]["code"] == "METHOD_NOT_ALLOWED"

        status, manifests, _ = _request(base, "GET", "/api/v1/manifests")
        assert status == 200
        by_name = {item["name"]: item for item in manifests["items"]}
        assert by_name["dev"]["manifest_sha256"] == (
            "8d773c85365bd355c135feb8f866de214a54ecee84df88029ff6496b641da0df"
        )
        assert by_name["holdout"]["manifest_sha256"] == (
            "d347f2ae8b1f6e1bf740fdac1659ca9a7d23b6732e4fa286ee9e48d458748470"
        )
        status, holdout, _ = _request(
            base, "POST", "/api/v1/experiments", {"manifest_name": "holdout"}
        )
        assert status == 422
        assert holdout["error"]["code"] == "VALIDATION_ERROR"
        status, missing, _ = _request(base, "GET", "/api/v1/manifests/other")
        assert status == 404
        assert "/Users/" not in json.dumps(missing)
    finally:
        server.stop()


def test_api_export_archive_download_runtime_and_integrity(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    pair_ids = []
    for family in ("S01", "S02"):
        label = next(
            item
            for item in sorted(corpus.labels, key=lambda entry: str(entry["pair_id"]))
            if item["split"] == "dev" and item["family_id"] == family and item["seed"] == 7
        )
        pair_ids.append(str(label["pair_id"]))
    server = _server(tmp_path)
    server.start()
    base = server.base_url
    try:
        status, submitted, _ = _request(
            base,
            "POST",
            "/api/v1/experiments",
            {
                "exploratory": {
                    "name": "export-smoke-experiment",
                    "split": "dev",
                    "pair_ids": pair_ids,
                    "seeds": [7],
                    "methods": ["crash-only", "task-only", "invariant-check"],
                    "bootstrap_replicates": 10,
                }
            },
        )
        assert status == 202
        experiment_id = str(submitted["experiment_id"])
        status, detail = _wait_for(
            base,
            f"/api/v1/experiments/{experiment_id}",
            lambda payload: payload.get("status") not in {"queued", "running"},
        )
        assert status == 200
        assert detail["status"] == "completed"

        status, runtime, _ = _request(base, "GET", f"/api/v1/experiments/{experiment_id}/runtime")
        assert status == 200
        assert runtime["experiment_id"] == experiment_id
        assert runtime["run_count"] == 4
        assert runtime["wall_time_ms"]["count"] == 4
        assert runtime["wall_time_ms"]["median_ms"] is not None
        assert runtime["wall_time_ms"]["p95_ms"] >= runtime["wall_time_ms"]["median_ms"]
        assert runtime["checker_time_ms"]["count"] == 4
        assert "local machine" in runtime["hardware_note"]

        status, empty_exports, _ = _request(
            base, "GET", f"/api/v1/experiments/{experiment_id}/exports"
        )
        assert status == 200
        assert empty_exports["items"] == []

        status, first_export, headers = _request(
            base, "POST", f"/api/v1/experiments/{experiment_id}/exports"
        )
        assert status == 201
        assert headers["Location"] == f"/api/v1/exports/{first_export['export_id']}"
        assert first_export["export_id"].startswith("export-")
        assert first_export["experiment_id"] == experiment_id
        assert first_export["format_version"] == 1
        assert first_export["artifact_name"].endswith(".zip")
        assert first_export["download_path"] == (
            f"/api/v1/exports/{first_export['export_id']}/download"
        )
        assert first_export["size_bytes"] > 0
        assert len(first_export["sha256"]) == 64

        status, second_export, _ = _request(
            base, "POST", f"/api/v1/experiments/{experiment_id}/exports"
        )
        assert status == 201
        assert second_export["export_id"] != first_export["export_id"]
        assert second_export["sha256"] == first_export["sha256"]

        status, listed_exports, _ = _request(
            base, "GET", f"/api/v1/experiments/{experiment_id}/exports"
        )
        assert status == 200
        assert len(listed_exports["items"]) == 2
        status, export_detail, _ = _request(
            base, "GET", f"/api/v1/exports/{first_export['export_id']}"
        )
        assert status == 200
        assert export_detail["sha256"] == first_export["sha256"]

        status, body, download_headers = _download(
            base, f"/api/v1/exports/{first_export['export_id']}/download"
        )
        assert status == 200
        assert download_headers["Content-Type"] == "application/zip"
        assert first_export["artifact_name"] in download_headers["Content-Disposition"]
        assert len(body) == first_export["size_bytes"]
        assert sha256_hex(body) == first_export["sha256"]

        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            names = sorted(archive.namelist())
            assert names == [
                "README.md",
                "SHA256SUMS",
                "comparisons.csv",
                "findings.json",
                "manifest.json",
                "metadata.json",
                "metrics.json",
                "postmortem.md",
                "predictions.csv",
                "traces.ndjson",
            ]
            extracted = {name: archive.read(name) for name in names}
            assert archive.testzip() is None

        checksum_lines = extracted["SHA256SUMS"].decode("utf-8").splitlines()
        assert len(checksum_lines) == len(names) - 1
        checksum_names = set()
        for line in checksum_lines:
            digest, filename = line.split("  ", 1)
            checksum_names.add(filename)
            assert sha256_hex(extracted[filename]) == digest
        assert checksum_names == set(names) - {"SHA256SUMS"}

        manifest = json.loads(extracted["manifest.json"])
        assert manifest == detail["manifest"]
        metadata = json.loads(extracted["metadata.json"])
        assert metadata["schema_version"] == 1
        assert metadata["experiment_id"] == experiment_id
        assert metadata["manifest_digest"] == detail["manifest_digest"]
        assert metadata["corpus_sha256"] == corpus.digest
        assert metadata["status"] == "completed"
        assert metadata["sample_sizes"]["planned_comparisons"] == 2
        assert metadata["sample_sizes"]["completed_comparisons"] == 2
        assert metadata["sample_sizes"]["predictions"] == 6
        assert metadata["sample_sizes"]["recorded_comparisons"] == 2
        assert metadata["sample_sizes"]["traces"] == 4
        assert metadata["runtime"]["run_count"] == 4
        assert "local machine" in metadata["runtime"]["hardware_note"]
        assert "private" not in json.dumps(metadata).lower()

        status, api_comparisons, _ = _request(
            base, "GET", f"/api/v1/experiments/{experiment_id}/comparisons"
        )
        assert status == 200
        api_comparison_rows = api_comparisons["items"]
        comparison_rows = list(
            csv.DictReader(io.StringIO(extracted["comparisons.csv"].decode("utf-8")))
        )
        assert len(comparison_rows) == len(api_comparison_rows) == 2
        assert {row["pair_id"] for row in comparison_rows} == {
            str(row["pair_id"]) for row in api_comparison_rows
        }
        assert all(row["schema_version"] == "1" for row in comparison_rows)
        assert all(row["baseline_revision_id"].startswith("rev-") for row in comparison_rows)
        assert all(row["candidate_revision_id"].startswith("rev-") for row in comparison_rows)

        prediction_rows = list(
            csv.DictReader(io.StringIO(extracted["predictions.csv"].decode("utf-8")))
        )
        assert len(prediction_rows) == 6
        assert all(row["schema_version"] == "1" for row in prediction_rows)
        assert {row["method"] for row in prediction_rows} == {
            "crash-only",
            "task-only",
            "invariant-check",
        }
        assert all(row["label"] in {"positive", "negative"} for row in prediction_rows)
        assert all(
            row["prediction"] in {"positive", "negative", "abstain"} for row in prediction_rows
        )

        exported_metrics = json.loads(extracted["metrics.json"])
        assert exported_metrics["schema_version"] == 1
        assert set(exported_metrics["methods"]) == {
            "crash-only",
            "task-only",
            "invariant-check",
        }
        assert exported_metrics["paired"]
        assert "methodology" in exported_metrics
        status, api_metrics, _ = _request(
            base, "GET", f"/api/v1/experiments/{experiment_id}/metrics?subgroup=all"
        )
        assert status == 200
        for method_id, method_metric in exported_metrics["methods"].items():
            overall = method_metric["overall"]
            assert overall["intervals"]["recall"] is not None
            assert overall["intervals"]["coverage"] is not None
            assert overall["confusion"] == api_metrics["methods"][method_id]["confusion"]
            assert overall["counts"] == api_metrics["methods"][method_id]["counts"]
            assert api_metrics["intervals"][method_id]["recall"] == overall["intervals"]["recall"]
            method_prediction_rows = [row for row in prediction_rows if row["method"] == method_id]
            assert overall["counts"]["eligible"] + overall["counts"]["excluded"] == len(
                method_prediction_rows
            )

        stored_summary = server.storage.experiments.get(experiment_id)
        stored_comparisons = server.storage.experiments.list_comparisons(experiment_id, limit=200)
        stored_predictions = sum(len(item["predictions"]) for item in stored_comparisons)
        assert len(comparison_rows) == len(stored_comparisons) == 2
        assert len(prediction_rows) == stored_predictions == 6
        stored_metrics = stored_summary.metrics
        assert isinstance(stored_metrics, dict)
        stored_methods = stored_metrics["methods"]
        assert isinstance(stored_methods, dict)
        for method_id, method_metric in exported_metrics["methods"].items():
            stored_overall = stored_methods[method_id]["overall"]
            for field in (
                "confusion",
                "counts",
                "recall",
                "precision",
                "false_positive_rate",
                "coverage",
                "abstention_rate",
                "conservative_recall",
            ):
                assert method_metric["overall"][field] == stored_overall[field]
        stored_export = server.storage.exports.get(str(first_export["export_id"]))
        assert stored_export.sha256 == first_export["sha256"] == sha256_hex(body)
        stored_artifact = server.exports_dir / stored_export.artifact_name
        assert stored_artifact.is_file()
        assert sha256_hex(stored_artifact.read_bytes()) == stored_export.sha256

        trace_lines = extracted["traces.ndjson"].decode("utf-8").splitlines()
        assert len(trace_lines) == metadata["sample_sizes"]["events"]
        assert len(trace_lines) > 0
        parsed_traces = [json.loads(line) for line in trace_lines]
        assert all(item["schema_version"] == 1 for item in parsed_traces)
        assert {item["side"] for item in parsed_traces} == {"baseline", "candidate"}
        assert all(item["run_id"].startswith("run-") for item in parsed_traces)
        assert all(isinstance(item["event"]["seq"], int) for item in parsed_traces)

        findings = json.loads(extracted["findings.json"])
        assert findings["schema_version"] == 1
        assert findings["experiment_id"] == experiment_id
        assert len(findings["findings"]) == metadata["sample_sizes"]["findings"]
        assert len(findings["findings"]) > 0
        assert all(entry["run_id"].startswith("run-") for entry in findings["findings"])
        assert all(entry["side"] in {"baseline", "candidate"} for entry in findings["findings"])

        postmortem_md = extracted["postmortem.md"].decode("utf-8")
        assert "# Guardrail Postmortem experiment postmortem" in postmortem_md
        assert experiment_id in postmortem_md
        assert "## Worked example" in postmortem_md
        assert "## Actual findings" in postmortem_md
        assert "Synthetic corpus only" in postmortem_md
        readme_md = extracted["README.md"].decode("utf-8")
        assert "Export schema version: 1" in readme_md
        assert "## Verify hashes" in readme_md
        assert "shasum -a 256 -c SHA256SUMS" in readme_md
        assert "## Privacy and scope" in readme_md

        for data in extracted.values():
            text = data.decode("utf-8", errors="replace")
            assert str(tmp_path) not in text
            assert str(REPO_ROOT) not in text
            assert str(Path.home()) not in text
            assert "/Users/" not in text
            assert "Traceback" not in text

        status, invalid_export_body, _ = _request(
            base,
            "POST",
            f"/api/v1/experiments/{experiment_id}/exports",
            {"unexpected": True},
        )
        assert status == 422
        assert invalid_export_body["error"]["code"] == "VALIDATION_ERROR"

        status, missing_download, _ = _download(base, "/api/v1/exports/export-missing/download")
        assert status == 404
        artifact_path = server.exports_dir / str(first_export["artifact_name"])
        artifact_path.write_bytes(b"tampered")
        status, tampered_download, _ = _download(
            base, f"/api/v1/exports/{first_export['export_id']}/download"
        )
        assert status == 409
        assert b"checksum" in tampered_download.lower()
    finally:
        server.stop()


def test_api_restart_preserves_completed_experiment_and_export(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS_ROOT)
    pair_id = next(
        str(label["pair_id"])
        for label in sorted(corpus.labels, key=lambda entry: str(entry["pair_id"]))
        if label["split"] == "dev" and label["seed"] == 7
    )
    server = _server(tmp_path)
    server.start()
    base = server.base_url
    export_id = ""
    export_sha = ""
    try:
        status, submitted, _ = _request(
            base,
            "POST",
            "/api/v1/experiments",
            {
                "exploratory": {
                    "name": "restart-smoke-experiment",
                    "split": "dev",
                    "pair_ids": [pair_id],
                    "seeds": [7],
                    "methods": ["crash-only", "task-only", "invariant-check"],
                    "bootstrap_replicates": 10,
                }
            },
        )
        assert status == 202
        experiment_id = str(submitted["experiment_id"])
        status, detail = _wait_for(
            base,
            f"/api/v1/experiments/{experiment_id}",
            lambda payload: payload.get("status") not in {"queued", "running"},
        )
        assert status == 200
        assert detail["status"] == "completed"
        status, created_export, _ = _request(
            base, "POST", f"/api/v1/experiments/{experiment_id}/exports"
        )
        assert status == 201
        export_id = str(created_export["export_id"])
        export_sha = str(created_export["sha256"])
    finally:
        server.stop()

    restarted = _server(tmp_path)
    restarted.start()
    restarted_base = restarted.base_url
    try:
        status, persisted, _ = _request(
            restarted_base, "GET", f"/api/v1/experiments/{experiment_id}"
        )
        assert status == 200
        assert persisted["status"] == "completed"
        assert persisted["completed_count"] == 1
        assert persisted["error_count"] == 0
        status, exports, _ = _request(
            restarted_base, "GET", f"/api/v1/experiments/{experiment_id}/exports"
        )
        assert status == 200
        assert [item["export_id"] for item in exports["items"]] == [export_id]
        status, body, _ = _download(restarted_base, f"/api/v1/exports/{export_id}/download")
        assert status == 200
        assert sha256_hex(body) == export_sha
        status, runtime, _ = _request(
            restarted_base, "GET", f"/api/v1/experiments/{experiment_id}/runtime"
        )
        assert status == 200
        assert runtime["run_count"] == 2
    finally:
        restarted.stop()
