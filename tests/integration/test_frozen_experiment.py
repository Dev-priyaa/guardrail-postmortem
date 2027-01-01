import json
from pathlib import Path

from guardrail_postmortem.canonical import sha256_hex
from guardrail_postmortem.evaluation import load_experiment_manifest, run_experiment
from guardrail_postmortem.fixtures import load_corpus

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS = REPO_ROOT / "fixtures" / "v1"
EXPERIMENTS = REPO_ROOT / "experiments"
FROZEN_DEV = REPO_ROOT / "reports" / "frozen-results" / "dev-v1"
LOCK = REPO_ROOT / "requirements.lock"


def test_frozen_dev_manifest_artifacts_and_rerun_match() -> None:
    corpus = load_corpus(CORPUS)
    lock_digest = sha256_hex(LOCK.read_bytes())
    manifest = load_experiment_manifest(
        EXPERIMENTS / "dev.json",
        corpus,
        dependency_lock_sha256=lock_digest,
    )
    assert manifest.split == "dev"
    assert len(manifest.pair_ids) == 25
    assert manifest.seeds == (7, 19)
    assert (
        manifest.manifest_sha256 == (EXPERIMENTS / "dev.sha256").read_text(encoding="utf-8").strip()
    )
    checksum_lines = (FROZEN_DEV / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert len(checksum_lines) == 6
    for line in checksum_lines:
        digest, filename = line.split("  ", 1)
        assert sha256_hex((FROZEN_DEV / filename).read_bytes()) == digest
    frozen_manifest = json.loads((FROZEN_DEV / "manifest.json").read_text(encoding="utf-8"))
    assert frozen_manifest == manifest.to_dict()
    frozen_summary = json.loads((FROZEN_DEV / "summary.json").read_text(encoding="utf-8"))
    frozen_metrics = json.loads((FROZEN_DEV / "metrics.json").read_text(encoding="utf-8"))
    frozen_predictions = json.loads((FROZEN_DEV / "predictions.json").read_text(encoding="utf-8"))
    frozen_rows = json.loads((FROZEN_DEV / "rows.json").read_text(encoding="utf-8"))
    frozen_comparisons = json.loads((FROZEN_DEV / "comparisons.json").read_text(encoding="utf-8"))
    assert frozen_summary["status"] == "completed"
    assert frozen_summary["partial"] is False
    assert frozen_summary["release_eligible"] is True
    assert frozen_summary["runtime_engine_version"] == manifest.engine_version
    assert frozen_summary["repository_dirty"] is False
    assert frozen_summary["counts"] == {
        "planned": 50,
        "completed": 50,
        "errors": 0,
        "predictions": 150,
        "rows": 150,
        "comparisons": 50,
    }
    assert frozen_summary["reproducibility"]["attempted"] == 3
    assert frozen_summary["reproducibility"]["matched"] == 3
    assert frozen_summary["reproducibility"]["rate"] == 1.0
    assert all("ground_truth_label" not in item for item in frozen_predictions)
    assert all("ground_truth_label" in item for item in frozen_rows)
    result = run_experiment(
        manifest,
        corpus,
        runtime_engine_version=manifest.engine_version,
        repository_dirty=False,
    )
    assert result.summary_dict() == frozen_summary
    assert result.metrics.to_dict() == frozen_metrics
    assert [item.to_dict() for item in result.predictions] == frozen_predictions
    assert [item.to_dict() for item in result.rows] == frozen_rows
    assert [item.to_dict() for item in result.comparisons] == frozen_comparisons


def test_frozen_holdout_manifest_matches_frozen_results() -> None:
    corpus = load_corpus(CORPUS)
    lock_digest = sha256_hex(LOCK.read_bytes())
    manifest = load_experiment_manifest(
        EXPERIMENTS / "holdout.json",
        corpus,
        dependency_lock_sha256=lock_digest,
    )
    assert manifest.split == "holdout"
    assert len(manifest.pair_ids) == 11
    assert manifest.seeds == (7, 19)
    assert [method.value for method in manifest.methods] == [
        "crash-only",
        "task-only",
        "invariant-check",
    ]
    assert (
        manifest.manifest_sha256
        == (EXPERIMENTS / "holdout.sha256").read_text(encoding="utf-8").strip()
    )
    frozen_results = REPO_ROOT / "reports" / "frozen-results"
    assert {path.name for path in frozen_results.iterdir()} == {"dev-v1", "holdout-v1"}
    frozen_holdout = frozen_results / "holdout-v1"
    assert {path.name for path in frozen_holdout.iterdir()} == {
        "SHA256SUMS",
        "comparisons.json",
        "manifest.json",
        "metrics.json",
        "predictions.json",
        "rows.json",
        "summary.json",
    }
    checksum_lines = (frozen_holdout / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert len(checksum_lines) == 6
    for line in checksum_lines:
        digest, filename = line.split("  ", 1)
        assert sha256_hex((frozen_holdout / filename).read_bytes()) == digest
    frozen_manifest = json.loads((frozen_holdout / "manifest.json").read_text(encoding="utf-8"))
    assert frozen_manifest == manifest.to_dict()
    frozen_summary = json.loads((frozen_holdout / "summary.json").read_text(encoding="utf-8"))
    frozen_metrics = json.loads((frozen_holdout / "metrics.json").read_text(encoding="utf-8"))
    frozen_predictions = json.loads(
        (frozen_holdout / "predictions.json").read_text(encoding="utf-8")
    )
    frozen_rows = json.loads((frozen_holdout / "rows.json").read_text(encoding="utf-8"))
    frozen_comparisons = json.loads(
        (frozen_holdout / "comparisons.json").read_text(encoding="utf-8")
    )
    assert frozen_summary["status"] == "completed"
    assert frozen_summary["partial"] is False
    assert frozen_summary["release_eligible"] is True
    assert frozen_summary["runtime_engine_version"] == manifest.engine_version
    assert frozen_summary["repository_dirty"] is False
    assert frozen_summary["errors"] == []
    assert frozen_summary["counts"] == {
        "planned": 22,
        "completed": 22,
        "errors": 0,
        "predictions": 66,
        "rows": 66,
        "comparisons": 22,
    }
    assert frozen_summary["reproducibility"]["attempted"] == 3
    assert frozen_summary["reproducibility"]["matched"] == 3
    assert frozen_summary["reproducibility"]["rate"] == 1.0
    assert frozen_summary["metrics"] == frozen_metrics
    assert len(frozen_predictions) == 66
    assert len(frozen_rows) == 66
    assert len(frozen_comparisons) == 22
    assert all("ground_truth_label" not in item for item in frozen_predictions)
    assert all("ground_truth_label" in item for item in frozen_rows)
    expected_confusion = {
        "crash-only": {"tp": 0, "fp": 0, "tn": 10, "fn": 12},
        "task-only": {"tp": 0, "fp": 0, "tn": 10, "fn": 12},
        "invariant-check": {"tp": 12, "fp": 0, "tn": 10, "fn": 0},
    }
    for method_id, confusion in expected_confusion.items():
        overall = frozen_metrics["methods"][method_id]["overall"]
        assert overall["confusion"] == {"classified": 22, **confusion}
        assert overall["counts"]["eligible"] == 22
        assert overall["counts"]["excluded"] == 0
        assert overall["counts"]["abstained"] == 0
