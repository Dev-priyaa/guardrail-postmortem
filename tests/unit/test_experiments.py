import json
from pathlib import Path
from typing import Any

import pytest

import guardrail_postmortem.cli as cli_module
import guardrail_postmortem.evaluation.experiments as experiments_module
from guardrail_postmortem.canonical import sha256_hex
from guardrail_postmortem.cli import main
from guardrail_postmortem.errors import GuardrailError, NotFoundError, SchemaValidationError
from guardrail_postmortem.evaluation import (
    ExperimentStatus,
    load_experiment_manifest,
    parse_experiment_manifest,
    run_experiment,
    write_experiment_artifacts,
)
from guardrail_postmortem.fixtures import load_corpus

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS = REPO_ROOT / "fixtures" / "v1"
LOCK = REPO_ROOT / "requirements.lock"
TEST_ENGINE_VERSION = "a" * 40


def _lock_digest() -> str:
    return sha256_hex(LOCK.read_bytes())


def _dev_pair_for(
    corpus: Any,
    ground_truth: str,
    *,
    family_id: str | None = None,
) -> str:
    for label in sorted(
        (item for item in corpus.labels if item["split"] == "dev"),
        key=lambda item: (str(item["family_id"]), str(item["pair_id"])),
    ):
        if label["ground_truth"] != ground_truth:
            continue
        if family_id is not None and label["family_id"] != family_id:
            continue
        return str(label["pair_id"])
    raise AssertionError("no matching dev pair")


def _dev_pair_ids(corpus: Any, limit: int | None = None) -> list[str]:
    pair_families: dict[str, str] = {}
    for label in corpus.labels:
        if label["split"] == "dev":
            pair_families[str(label["pair_id"])] = str(label["family_id"])
    selected: list[str] = []
    for family_id in sorted(set(pair_families.values())):
        for pair_id in sorted(
            pair for pair, family in pair_families.items() if family == family_id
        ):
            selected.append(pair_id)
            break
        if limit is not None and len(selected) >= limit:
            break
    return selected


def _holdout_pair_ids(corpus: Any) -> list[str]:
    return sorted({str(label["pair_id"]) for label in corpus.labels if label["split"] == "holdout"})


def _raw_manifest(
    corpus: Any,
    *,
    split: str = "dev",
    pair_ids: list[str] | None = None,
    seeds: list[int] | None = None,
    methods: list[str] | None = None,
    engine_version: str = TEST_ENGINE_VERSION,
    dependency_lock_sha256: str | None = None,
    max_steps: int = 32,
    bootstrap_replicates: int = 20,
    statistics_seed: int = 2027,
) -> dict[str, Any]:
    if pair_ids is None:
        pair_ids = _dev_pair_ids(corpus, limit=2) if split == "dev" else _holdout_pair_ids(corpus)
    if seeds is None:
        if split == "holdout":
            seeds = sorted(
                {int(label["seed"]) for label in corpus.labels if label["split"] == "holdout"}
            )
        else:
            seeds = [7]
    if methods is None:
        methods = ["crash-only", "task-only", "invariant-check"]
    return {
        "manifest_version": 1,
        "name": f"{split}-test-v1",
        "corpus_id": corpus.corpus_id,
        "corpus_sha256": corpus.digest,
        "split": split,
        "pair_ids": list(pair_ids),
        "seeds": list(seeds),
        "methods": list(methods),
        "engine_version": engine_version,
        "checker_version": "1.0",
        "dependency_lock_sha256": dependency_lock_sha256 or _lock_digest(),
        "max_steps": max_steps,
        "bootstrap_replicates": bootstrap_replicates,
        "statistics_seed": statistics_seed,
    }


def _manifest(corpus: Any, **kwargs: Any) -> Any:
    raw = _raw_manifest(corpus, **kwargs)
    return parse_experiment_manifest(
        raw,
        corpus,
        dependency_lock_sha256=_lock_digest(),
    )


def _small_result(corpus: Any) -> Any:
    manifest = _manifest(
        corpus,
        pair_ids=[
            _dev_pair_for(corpus, "positive", family_id="S02"),
            _dev_pair_for(corpus, "negative", family_id="S01"),
        ],
        seeds=[7],
        bootstrap_replicates=20,
    )
    return run_experiment(
        manifest,
        corpus,
        runtime_engine_version=manifest.engine_version,
        repository_dirty=False,
    )


def test_manifest_parses_normalizes_and_records_digest() -> None:
    corpus = load_corpus(CORPUS)
    pair_ids = _dev_pair_ids(corpus, limit=2)
    raw = _raw_manifest(
        corpus,
        pair_ids=list(reversed(pair_ids)),
        seeds=[19, 7],
        methods=["invariant-check", "task-only", "crash-only"],
    )
    manifest = parse_experiment_manifest(
        raw,
        corpus,
        dependency_lock_sha256=_lock_digest(),
    )
    assert manifest.pair_ids == tuple(sorted(pair_ids))
    assert manifest.seeds == (7, 19)
    assert [method.value for method in manifest.methods] == [
        "crash-only",
        "task-only",
        "invariant-check",
    ]
    assert len(manifest.manifest_sha256) == 64
    payload = manifest.to_dict()
    assert set(payload) == {
        "manifest_version",
        "name",
        "corpus_id",
        "corpus_sha256",
        "split",
        "pair_ids",
        "seeds",
        "methods",
        "engine_version",
        "checker_version",
        "dependency_lock_sha256",
        "max_steps",
        "bootstrap_replicates",
        "statistics_seed",
    }
    assert payload["pair_ids"] == sorted(pair_ids)


def test_manifest_rejects_corpus_lock_method_and_plan_mismatches() -> None:
    corpus = load_corpus(CORPUS)
    raw = _raw_manifest(corpus)
    bad_corpus = dict(raw)
    bad_corpus["corpus_sha256"] = "0" * 64
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(bad_corpus, corpus, dependency_lock_sha256=_lock_digest())
    assert any(detail.field == "$.corpus_sha256" for detail in exc_info.value.details)
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(raw, corpus, dependency_lock_sha256="0" * 64)
    assert any(detail.field == "$.dependency_lock_sha256" for detail in exc_info.value.details)
    bad_method = dict(raw)
    bad_method["methods"] = ["unknown"]
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(bad_method, corpus, dependency_lock_sha256=_lock_digest())
    assert any(detail.field == "$.methods[0]" for detail in exc_info.value.details)
    duplicate = dict(raw)
    duplicate["pair_ids"] = [raw["pair_ids"][0], raw["pair_ids"][0]]
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(duplicate, corpus, dependency_lock_sha256=_lock_digest())
    assert any(detail.field == "$.pair_ids[1]" for detail in exc_info.value.details)
    missing_seed = dict(raw)
    missing_seed["seeds"] = [123]
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(missing_seed, corpus, dependency_lock_sha256=_lock_digest())
    assert any("no frozen label" in detail.message for detail in exc_info.value.details)
    outside_split = dict(raw)
    outside_split["pair_ids"] = [raw["pair_ids"][0], _holdout_pair_ids(corpus)[0]]
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(outside_split, corpus, dependency_lock_sha256=_lock_digest())
    assert any("not in split dev" in detail.message for detail in exc_info.value.details)
    low_steps = dict(raw)
    low_steps["max_steps"] = 1
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(low_steps, corpus, dependency_lock_sha256=_lock_digest())
    assert any(detail.field == "$.max_steps" for detail in exc_info.value.details)
    too_many = dict(raw)
    too_many["pair_ids"] = sorted(
        {str(label["pair_id"]) for label in corpus.labels if label["split"] == "dev"}
    )
    too_many["seeds"] = list(range(11))
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(too_many, corpus, dependency_lock_sha256=_lock_digest())
    assert any("planned comparisons exceed" in detail.message for detail in exc_info.value.details)


def test_holdout_manifest_requires_frozen_checksum_and_release_guards() -> None:
    corpus = load_corpus(CORPUS)
    raw = _raw_manifest(corpus, split="holdout")
    unchecked = parse_experiment_manifest(
        raw,
        corpus,
        dependency_lock_sha256=_lock_digest(),
        require_holdout_checksum=False,
    )
    digest = unchecked.manifest_sha256
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(raw, corpus, dependency_lock_sha256=_lock_digest())
    assert any(detail.field == "manifest_sha256" for detail in exc_info.value.details)
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(
            raw,
            corpus,
            dependency_lock_sha256=_lock_digest(),
            expected_manifest_sha256="0" * 64,
        )
    assert any(detail.field == "manifest_sha256" for detail in exc_info.value.details)
    manifest = parse_experiment_manifest(
        raw,
        corpus,
        dependency_lock_sha256=_lock_digest(),
        expected_manifest_sha256=digest,
    )
    assert manifest.split == "holdout"
    assert manifest.pair_ids == tuple(_holdout_pair_ids(corpus))
    with pytest.raises(SchemaValidationError):
        run_experiment(
            manifest,
            corpus,
            runtime_engine_version="b" * 40,
            repository_dirty=False,
        )
    with pytest.raises(SchemaValidationError):
        run_experiment(
            manifest,
            corpus,
            runtime_engine_version=manifest.engine_version,
            repository_dirty=True,
        )


def test_holdout_manifest_rejects_partial_pairs_or_missing_methods() -> None:
    corpus = load_corpus(CORPUS)
    raw = _raw_manifest(corpus, split="holdout")
    raw["pair_ids"] = raw["pair_ids"][:-1]
    raw["methods"] = ["crash-only"]
    with pytest.raises(SchemaValidationError) as exc_info:
        parse_experiment_manifest(
            raw,
            corpus,
            dependency_lock_sha256=_lock_digest(),
            require_holdout_checksum=False,
        )
    fields = {detail.field for detail in exc_info.value.details}
    assert "$.pair_ids" in fields
    assert "$.methods" in fields


def test_load_manifest_handles_strict_json_checksum_and_missing_file(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS)
    manifest_path = tmp_path / "dev.json"
    raw = _raw_manifest(corpus)
    manifest_path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    manifest = load_experiment_manifest(
        manifest_path,
        corpus,
        dependency_lock_sha256=_lock_digest(),
    )
    checksum_path = manifest_path.with_suffix(".sha256")
    checksum_path.write_text("0" * 64 + "\n", encoding="utf-8")
    with pytest.raises(SchemaValidationError) as exc_info:
        load_experiment_manifest(
            manifest_path,
            corpus,
            dependency_lock_sha256=_lock_digest(),
        )
    assert any(detail.field == "manifest_sha256" for detail in exc_info.value.details)
    checksum_path.write_text(manifest.manifest_sha256 + "\n", encoding="utf-8")
    loaded = load_experiment_manifest(
        manifest_path,
        corpus,
        dependency_lock_sha256=_lock_digest(),
    )
    assert loaded == manifest
    duplicate_path = tmp_path / "duplicate.json"
    duplicate_path.write_text(
        '{"manifest_version":1,"manifest_version":1}\n',
        encoding="utf-8",
    )
    with pytest.raises(SchemaValidationError) as exc_info:
        load_experiment_manifest(
            duplicate_path,
            corpus,
            dependency_lock_sha256=_lock_digest(),
        )
    assert "duplicate object key" in exc_info.value.details[0].message
    with pytest.raises(NotFoundError):
        load_experiment_manifest(
            tmp_path / "missing.json",
            corpus,
            dependency_lock_sha256=_lock_digest(),
        )


def test_small_dev_experiment_counts_reproducibility_and_metric_shape() -> None:
    corpus = load_corpus(CORPUS)
    result = _small_result(corpus)
    assert result.status is ExperimentStatus.COMPLETED
    assert result.partial is False
    assert result.release_eligible is True
    assert result.planned == 2
    assert result.completed == 2
    assert result.errors == ()
    assert len(result.comparisons) == 2
    assert len(result.predictions) == 6
    assert len(result.rows) == 6
    assert result.experiment_id == f"experiment-{result.manifest_sha256}"
    for prediction in result.predictions:
        payload = prediction.to_dict()
        assert "ground_truth_label" not in payload
        assert "expected_invariant_ids" not in payload
        assert "rationale" not in payload
        assert payload["method"] in {"crash-only", "task-only", "invariant-check"}
    for row in result.rows:
        assert row.abstained == (row.prediction.value == "abstain")
        assert row.split == "dev"
    assert result.reproducibility.attempted == 2
    assert result.reproducibility.matched == 2
    assert result.reproducibility.rate == 1.0
    assert all(check.matched for check in result.reproducibility.comparisons)
    method_metrics = {item.method.value: item for item in result.metrics.methods}
    assert set(method_metrics) == {"crash-only", "task-only", "invariant-check"}
    for item in method_metrics.values():
        counts = item.overall.coverage_counts
        assert counts.eligible + counts.excluded == 2
        assert counts.positive_total == 1
        assert counts.negative_total == 1
        assert dict(item.excluded_by_label) == {
            "baseline_defective": 0,
            "invalid_fixture": 0,
            "unknown": 0,
        }
        assert len(item.by_family) >= 1
    assert len(result.metrics.paired) == 6
    for paired in result.metrics.paired:
        assert paired.interval.replicates == 20
        assert paired.interval.clusters == 2
        assert paired.interval.seed == 2027
        assert paired.interval.statistic == paired.statistic
        assert paired.interval.defined_replicates is not None
        assert 0 <= paired.interval.defined_replicates <= 20
    summary = result.summary_dict()
    assert summary["counts"] == {
        "planned": 2,
        "completed": 2,
        "errors": 0,
        "predictions": 6,
        "rows": 6,
        "comparisons": 2,
    }
    assert json.dumps(result.to_dict(), allow_nan=False, sort_keys=True)
    assert json.dumps(summary, allow_nan=False, sort_keys=True)


def test_small_dev_experiment_is_deterministic_and_flags_non_release() -> None:
    corpus = load_corpus(CORPUS)
    first = _small_result(corpus)
    second = _small_result(corpus)
    assert first.to_dict() == second.to_dict()
    dirty = run_experiment(
        first.manifest,
        corpus,
        runtime_engine_version=first.manifest.engine_version,
        repository_dirty=True,
    )
    assert dirty.status is ExperimentStatus.COMPLETED
    assert dirty.release_eligible is False
    mismatch = run_experiment(
        first.manifest,
        corpus,
        runtime_engine_version="b" * 40,
        repository_dirty=False,
    )
    assert mismatch.status is ExperimentStatus.COMPLETED
    assert mismatch.release_eligible is False


def test_cancellation_marks_partial_results_and_stops_between_comparisons() -> None:
    corpus = load_corpus(CORPUS)
    manifest = _manifest(
        corpus,
        pair_ids=_dev_pair_ids(corpus, limit=3),
        seeds=[7],
        methods=["crash-only"],
        bootstrap_replicates=5,
    )
    partial = run_experiment(
        manifest,
        corpus,
        runtime_engine_version=manifest.engine_version,
        repository_dirty=False,
        should_cancel=lambda completed: completed >= 1,
    )
    assert partial.status is ExperimentStatus.CANCELLED
    assert partial.partial is True
    assert partial.planned == 3
    assert partial.completed == 1
    assert partial.errors == ()
    assert len(partial.comparisons) == 1
    assert len(partial.predictions) == 1
    assert len(partial.rows) == 1
    assert partial.reproducibility.attempted == 1
    assert partial.reproducibility.matched == 1
    assert partial.reproducibility.rate == 1.0
    assert partial.summary_dict()["partial"] is True
    cancelled_at_zero = run_experiment(
        manifest,
        corpus,
        runtime_engine_version=manifest.engine_version,
        repository_dirty=False,
        should_cancel=lambda completed: True,
    )
    assert cancelled_at_zero.status is ExperimentStatus.CANCELLED
    assert cancelled_at_zero.partial is True
    assert cancelled_at_zero.completed == 0
    assert cancelled_at_zero.predictions == ()
    assert cancelled_at_zero.rows == ()
    assert cancelled_at_zero.reproducibility.attempted == 0
    assert cancelled_at_zero.reproducibility.rate is None
    assert cancelled_at_zero.metrics.methods[0].overall.coverage_counts.eligible == 0


def test_comparison_error_is_recorded_without_hiding_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus = load_corpus(CORPUS)
    manifest = _manifest(
        corpus,
        pair_ids=_dev_pair_ids(corpus, limit=2),
        seeds=[7],
        bootstrap_replicates=5,
    )
    original = experiments_module._run_comparison
    calls = {"count": 0}

    def flaky(entry: Any, corpus_arg: Any, methods: Any, engine: Any) -> Any:
        calls["count"] += 1
        if calls["count"] == 1:
            raise RuntimeError("injected comparison failure")
        return original(entry, corpus_arg, methods, engine)

    monkeypatch.setattr(experiments_module, "_run_comparison", flaky)
    result = run_experiment(
        manifest,
        corpus,
        runtime_engine_version=manifest.engine_version,
        repository_dirty=False,
    )
    assert result.status is ExperimentStatus.COMPLETED_WITH_ERRORS
    assert result.partial is True
    assert result.planned == 2
    assert result.completed == 1
    assert len(result.errors) == 1
    assert result.errors[0].error_code == "COMPARISON_FAILED"
    assert "injected comparison failure" in result.errors[0].message
    assert len(result.comparisons) == 1
    assert len(result.predictions) == 3
    assert len(result.rows) == 3
    assert result.reproducibility.attempted == 1
    assert result.reproducibility.matched == 1
    assert result.summary_dict()["counts"]["errors"] == 1


def test_write_experiment_artifacts_and_checksums(tmp_path: Path) -> None:
    corpus = load_corpus(CORPUS)
    result = _small_result(corpus)
    output = tmp_path / "artifacts"
    hashes = write_experiment_artifacts(result, output)
    expected_files = {
        "manifest.json",
        "summary.json",
        "metrics.json",
        "predictions.json",
        "rows.json",
        "comparisons.json",
        "SHA256SUMS",
    }
    assert set(hashes) == expected_files
    assert {path.name for path in output.iterdir()} == expected_files
    checksum_lines = (output / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert len(checksum_lines) == 6
    for line in checksum_lines:
        digest, filename = line.split("  ", 1)
        data = (output / filename).read_bytes()
        assert digest == sha256_hex(data)
        assert hashes[filename] == digest
    assert hashes["SHA256SUMS"] == sha256_hex((output / "SHA256SUMS").read_bytes())
    manifest_payload = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest_payload == result.manifest.to_dict()
    summary_payload = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert summary_payload["status"] == "completed"
    assert summary_payload["counts"]["completed"] == 2
    predictions_payload = json.loads((output / "predictions.json").read_text(encoding="utf-8"))
    assert len(predictions_payload) == 6
    assert all("ground_truth_label" not in item for item in predictions_payload)
    rows_payload = json.loads((output / "rows.json").read_text(encoding="utf-8"))
    assert len(rows_payload) == 6
    assert all("ground_truth_label" in item for item in rows_payload)
    with pytest.raises(GuardrailError):
        write_experiment_artifacts(result, output)


def test_cli_evaluate_writes_artifacts_and_rejects_invalid_manifest(
    tmp_path: Path,
    capsys: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus = load_corpus(CORPUS)
    raw = _raw_manifest(corpus, bootstrap_replicates=10)
    manifest = parse_experiment_manifest(
        raw,
        corpus,
        dependency_lock_sha256=_lock_digest(),
    )
    manifest_path = tmp_path / "dev.json"
    manifest_path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    manifest_path.with_suffix(".sha256").write_text(
        manifest.manifest_sha256 + "\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        cli_module,
        "_git_metadata",
        lambda: (manifest.engine_version, False),
    )
    output = tmp_path / "out"
    exit_code = main(
        [
            "evaluate",
            "--manifest",
            str(manifest_path),
            "--corpus",
            str(CORPUS),
            "--dependency-lock",
            str(LOCK),
            "--out",
            str(output),
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["status"] == "completed"
    assert payload["release_eligible"] is True
    assert payload["storage"] == "in_memory"
    assert payload["counts"]["completed"] == 2
    assert payload["output_dir"] == str(output)
    assert set(payload["artifacts"]) == {
        "manifest.json",
        "summary.json",
        "metrics.json",
        "predictions.json",
        "rows.json",
        "comparisons.json",
        "SHA256SUMS",
    }
    assert (output / "manifest.json").is_file()
    bad_raw = dict(raw)
    bad_raw["corpus_sha256"] = "0" * 64
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps(bad_raw, indent=2) + "\n", encoding="utf-8")
    bad_output = tmp_path / "bad-out"
    exit_code = main(
        [
            "evaluate",
            "--manifest",
            str(bad_path),
            "--corpus",
            str(CORPUS),
            "--dependency-lock",
            str(LOCK),
            "--out",
            str(bad_output),
        ]
    )
    captured = capsys.readouterr()
    assert exit_code == 1
    error_payload = json.loads(captured.err)
    assert error_payload["error"]["code"] == "VALIDATION_ERROR"
    assert not bad_output.exists()
