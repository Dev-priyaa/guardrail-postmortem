from pathlib import Path

import pytest

from guardrail_postmortem.errors import GuardrailError
from guardrail_postmortem.reporting import exports as exports_module
from guardrail_postmortem.reporting.exports import (
    create_export_archive,
    export_artifact_path,
    metric_intervals,
    runtime_summary,
    sanitize_csv_cell,
)
from guardrail_postmortem.storage import Database, Storage


def test_sanitize_csv_cell_escapes_formula_prefixes() -> None:
    assert sanitize_csv_cell("normal text") == "normal text"
    assert sanitize_csv_cell(None) == ""
    assert sanitize_csv_cell(True) == "true"
    assert sanitize_csv_cell(3) == "3"
    assert sanitize_csv_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert sanitize_csv_cell("+1") == "'+1"
    assert sanitize_csv_cell("-1") == "'-1"
    assert sanitize_csv_cell("@cmd") == "'@cmd"
    assert sanitize_csv_cell("\tvalue") == "'\tvalue"
    assert sanitize_csv_cell("\rvalue") == "'\rvalue"
    assert sanitize_csv_cell({"a": 1}) == '{"a":1}'


def test_export_artifact_path_rejects_traversal_and_unknown_extensions(tmp_path: Path) -> None:
    exports_dir = tmp_path / "exports"
    valid = export_artifact_path(exports_dir, "guardrail-postmortem-export-1.zip")
    assert valid.parent == exports_dir.resolve()
    for bad in (
        "../evil.zip",
        "/tmp/evil.zip",
        "evil.txt",
        "evil.zip/../other.zip",
        "",
        ".",
    ):
        with pytest.raises(GuardrailError):
            export_artifact_path(exports_dir, bad)


def test_create_export_archive_leaves_no_phantom_artifact_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = Storage(Database(tmp_path / "lab.sqlite"))
    exports_dir = tmp_path / "exports"

    def fail_build(_storage: Storage, _experiment_id: str) -> dict[str, bytes]:
        raise GuardrailError("injected export failure", code="EXPORT_FAILED")

    monkeypatch.setattr(exports_module, "build_export_files", fail_build)
    with pytest.raises(GuardrailError):
        create_export_archive(storage, "experiment-x", exports_dir, "export-test")
    assert exports_dir.exists()
    assert list(exports_dir.iterdir()) == []


def test_metric_intervals_handle_zero_denominators() -> None:
    intervals = metric_intervals(
        {
            "confusion": {"tp": 0, "fp": 0, "tn": 0, "fn": 0},
            "counts": {"eligible": 0, "classified": 0, "positive_total": 0},
        }
    )
    assert intervals == {
        "recall": None,
        "precision": None,
        "false_positive_rate": None,
        "coverage": None,
        "conservative_recall": None,
    }
    intervals = metric_intervals(
        {
            "confusion": {"tp": 2, "fp": 1, "tn": 2, "fn": 1},
            "counts": {"eligible": 6, "classified": 6, "positive_total": 4},
        }
    )
    assert intervals["recall"] is not None
    assert intervals["recall"]["lower"] < intervals["recall"]["upper"]
    assert intervals["precision"] is not None
    assert intervals["false_positive_rate"] is not None
    assert intervals["coverage"]["lower"] <= 1.0
    assert intervals["conservative_recall"] is not None


def test_runtime_summary_uses_nearest_rank_p95_and_handles_missing_timings() -> None:
    empty = runtime_summary([])
    assert empty["run_count"] == 0
    assert empty["wall_time_ms"] == {"count": 0, "median_ms": None, "p95_ms": None}
    summary = runtime_summary(
        [
            {"wall_time_ns": 1_000_000, "checker_time_ns": 100_000},
            {"wall_time_ns": 3_000_000, "checker_time_ns": 200_000},
            {"wall_time_ns": 2_000_000, "checker_time_ns": None},
        ]
    )
    assert summary["run_count"] == 3
    assert summary["wall_time_ms"] == {"count": 3, "median_ms": 2.0, "p95_ms": 3.0}
    assert summary["checker_time_ms"]["count"] == 2
    assert summary["checker_time_ms"]["median_ms"] == pytest.approx(0.15)
    assert summary["checker_time_ms"]["p95_ms"] == pytest.approx(0.2)
    assert "not comparable across machines" in summary["hardware_note"]
