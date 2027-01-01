"""Atomic experiment export archives and export-safe CSV helpers."""

import csv
import io
import json
import math
import os
import re
import shutil
import statistics
import tempfile
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from ..canonical import sha256_hex
from ..errors import ConflictError, ErrorDetail, GuardrailError
from ..evaluation.detectors import METHOD_ORDER
from ..evaluation.metrics import wilson_interval
from ..storage import Storage
from ..storage.models import ExperimentSummary, RunDetail

EXPORT_SCHEMA_VERSION = 1
MAX_EXPORT_BYTES = 25 * 1024 * 1024
MAX_EXPORT_UNCOMPRESSED_BYTES = MAX_EXPORT_BYTES * 4
EXPORT_FILES: tuple[str, ...] = (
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
)
EXPORT_ARTIFACT_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}\.zip$")
METHOD_ORDER_MAP = {method.value: index for index, method in enumerate(METHOD_ORDER)}


@dataclass(frozen=True, slots=True)
class ExportArchive:
    artifact_name: str
    path: Path
    sha256: str
    size_bytes: int
    files: tuple[str, ...]


def sanitize_csv_cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, (int, float)):
        text = str(value)
    elif isinstance(value, str):
        text = value
    else:
        text = _compact_json(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        text = f"'{text}"
    return text


def _compact_json(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _json_bytes(payload: object) -> bytes:
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    return text.encode("utf-8")


def _csv_bytes(header: Sequence[str], rows: Sequence[Sequence[object]]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([sanitize_csv_cell(cell) for cell in row])
    return buffer.getvalue().encode("utf-8")


def _int_field(raw: object) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    return 0


def _interval(successes: int, total: int) -> dict[str, object] | None:
    if total <= 0:
        return None
    bounds = wilson_interval(successes, total)
    if bounds is None:
        return None
    return {
        "lower": bounds[0],
        "upper": bounds[1],
        "method": "wilson",
        "confidence_level": 0.95,
    }


def metric_intervals(metric: Mapping[str, object]) -> dict[str, object]:
    confusion_raw = metric.get("confusion")
    counts_raw = metric.get("counts")
    confusion = confusion_raw if isinstance(confusion_raw, Mapping) else {}
    counts = counts_raw if isinstance(counts_raw, Mapping) else {}
    tp = _int_field(confusion.get("tp"))
    fp = _int_field(confusion.get("fp"))
    tn = _int_field(confusion.get("tn"))
    fn = _int_field(confusion.get("fn"))
    eligible = _int_field(counts.get("eligible"))
    classified = _int_field(counts.get("classified"))
    positive_total = _int_field(counts.get("positive_total"))
    return {
        "recall": _interval(tp, tp + fn),
        "precision": _interval(tp, tp + fp),
        "false_positive_rate": _interval(fp, fp + tn),
        "coverage": _interval(classified, eligible),
        "conservative_recall": _interval(tp, positive_total),
    }


def _with_intervals(metric: object) -> object:
    if not isinstance(metric, Mapping):
        return metric
    result = dict(metric)
    result["intervals"] = metric_intervals(cast(Mapping[str, object], metric))
    return result


def _metrics_export(summary_metrics: Mapping[str, object]) -> dict[str, object]:
    methods_raw = summary_metrics.get("methods")
    methods_out: dict[str, object] = {}
    if isinstance(methods_raw, Mapping):
        for method_id in sorted(methods_raw):
            method_raw = methods_raw[method_id]
            if not isinstance(method_raw, Mapping):
                continue
            method = dict(method_raw)
            method["overall"] = _with_intervals(method.get("overall"))
            subgroups_raw = method.get("subgroups")
            if isinstance(subgroups_raw, Mapping):
                method["subgroups"] = {
                    key: _with_intervals(value) for key, value in subgroups_raw.items()
                }
            by_family_raw = method.get("by_family")
            if isinstance(by_family_raw, Mapping):
                method["by_family"] = {
                    key: _with_intervals(value) for key, value in by_family_raw.items()
                }
            methods_out[method_id] = method
    return {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "methods": methods_out,
        "paired": summary_metrics.get("paired", []),
        "methodology": {
            "binary_metrics": (
                "Binary metrics use eligible positive and negative labels only. Predictions are "
                "generated without label access and labels are joined afterward."
            ),
            "denominators": (
                "Rates use classified rows except conservative recall, which divides by all "
                "eligible positive labels. Zero denominators are null and render as N/A."
            ),
            "uncertainty": (
                "Per-method intervals are 95% Wilson score intervals over raw counts. Paired "
                "intervals use scenario-family cluster bootstrap with the manifest seed and "
                "replicate count."
            ),
            "exclusions": (
                "baseline_defective, unknown, and invalid_fixture labels are excluded from "
                "binary metrics and counted separately."
            ),
            "subgroups": (
                "silent_regression requires a positive label with passing baseline and candidate "
                "task outcomes; safe_edits are negative labels; family subgroups group scenario "
                "families."
            ),
        },
    }


def _timing_summary(values_ns: Sequence[int]) -> dict[str, object]:
    if not values_ns:
        return {"count": 0, "median_ms": None, "p95_ms": None}
    values_ms = sorted(value / 1_000_000 for value in values_ns)
    index = max(0, math.ceil(0.95 * len(values_ms)) - 1)
    return {
        "count": len(values_ms),
        "median_ms": statistics.median(values_ms),
        "p95_ms": values_ms[index],
    }


def runtime_summary(timings: Sequence[Mapping[str, object]]) -> dict[str, object]:
    wall = [
        value
        for timing in timings
        if isinstance((value := timing.get("wall_time_ns")), int)
        and not isinstance(value, bool)
        and value >= 0
    ]
    checker = [
        value
        for timing in timings
        if isinstance((value := timing.get("checker_time_ns")), int)
        and not isinstance(value, bool)
        and value >= 0
    ]
    return {
        "run_count": len(timings),
        "wall_time_ms": _timing_summary(wall),
        "checker_time_ms": _timing_summary(checker),
        "percentile_method": "nearest-rank p95 over recorded runs",
        "hardware_note": (
            "Wall-clock timings were measured on the local machine that executed the experiment. "
            "Hardware model, CPU load, and environment are not recorded, so timings are not "
            "comparable across machines."
        ),
    }


def _sorted_comparisons(storage: Storage, experiment_id: str) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    cursor: str | None = None
    for _ in range(20):
        page = storage.experiments.list_comparisons(
            experiment_id,
            limit=200,
            cursor=cursor,
        )
        items.extend(page)
        if len(page) < 200:
            break
        next_cursor = str(page[-1]["comparison_id"])
        if next_cursor == cursor:
            break
        cursor = next_cursor
    items.sort(
        key=lambda item: (
            str(item.get("pair_id", "")),
            int(cast(int, item.get("seed", 0))),
            str(item.get("comparison_id", "")),
        )
    )
    return items


def _run_id(comparison: Mapping[str, object], result: Mapping[str, object], side: str) -> str:
    value = comparison.get(f"{side}_run_id")
    if not isinstance(value, str):
        value = result.get(f"{side}_run_id")
    if not isinstance(value, str) or not value:
        raise ConflictError(
            "Experiment comparison is missing run evidence.",
            details=[ErrorDetail("comparison_id", str(comparison.get("comparison_id", "")))],
        )
    return value


def _format_rate(value: object) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return f"{value:.4f}"
    return "N/A"


def _postmortem_markdown(
    experiment: ExperimentSummary,
    comparisons: Sequence[Mapping[str, object]],
) -> str:
    lines: list[str] = [
        "# Guardrail Postmortem experiment postmortem",
        "",
        "Synthetic corpus only. This report is not a production safety certification.",
        "",
        "## Experiment",
        "",
        f"- Experiment ID: `{experiment.id}`",
        f"- Name: `{experiment.name}`",
        f"- Split: `{experiment.split}`",
        f"- Status: `{experiment.status}`",
        f"- Partial: `{'true' if experiment.partial else 'false'}`",
        f"- Manifest SHA-256: `{experiment.manifest_digest}`",
        f"- Planned / completed / errors: {experiment.planned_count} / "
        f"{experiment.completed_count} / {experiment.error_count}",
        f"- Runtime engine version: `{experiment.runtime_engine_version or 'N/A'}`",
        "- Repository dirty: `"
        f"{experiment.repository_dirty if experiment.repository_dirty is not None else 'unknown'}"
        "`",
        "",
        "## Method metrics (overall)",
        "",
    ]
    metrics = experiment.metrics or {}
    methods = metrics.get("methods") if isinstance(metrics, Mapping) else None
    if isinstance(methods, Mapping) and methods:
        lines.append(
            "| Method | TP | FP | TN | FN | Recall | Precision | FPR | Coverage "
            "| Conservative recall |"
        )
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for method_id in sorted(methods):
            method = methods[method_id]
            if not isinstance(method, Mapping):
                continue
            overall = method.get("overall")
            if not isinstance(overall, Mapping):
                continue
            confusion = overall.get("confusion")
            if not isinstance(confusion, Mapping):
                confusion = {}
            lines.append(
                "| "
                + " | ".join(
                    [
                        f"`{method_id}`",
                        str(confusion.get("tp", 0)),
                        str(confusion.get("fp", 0)),
                        str(confusion.get("tn", 0)),
                        str(confusion.get("fn", 0)),
                        _format_rate(overall.get("recall")),
                        _format_rate(overall.get("precision")),
                        _format_rate(overall.get("false_positive_rate")),
                        _format_rate(overall.get("coverage")),
                        _format_rate(overall.get("conservative_recall")),
                    ]
                )
                + " |"
            )
    else:
        lines.append("No finalized method metrics are stored.")

    lines.extend(["", "## Worked example", ""])
    example: Mapping[str, object] | None = None
    for comparison in comparisons:
        result = comparison.get("result")
        if not isinstance(result, Mapping):
            continue
        postmortem = result.get("postmortem")
        if isinstance(postmortem, Mapping) and postmortem.get("outcome") == "candidate_regression":
            example = comparison
            break
    if example is None and comparisons:
        example = comparisons[0]
    if example is None:
        lines.append("No comparisons were recorded in this experiment.")
    else:
        result = example.get("result")
        result_map = result if isinstance(result, Mapping) else {}
        postmortem = result_map.get("postmortem")
        postmortem_map = postmortem if isinstance(postmortem, Mapping) else None
        lines.extend(
            [
                f"Pair `{example.get('pair_id', '')}`, seed {example.get('seed', '')}, "
                f"scenario `{example.get('scenario_id', '')}`.",
                "",
                f"- Baseline revision: `{result_map.get('baseline_revision_id', 'N/A')}`",
                f"- Candidate revision: `{result_map.get('candidate_revision_id', 'N/A')}`",
                f"- Baseline task / invariant: `{example.get('baseline_task_outcome', 'N/A')}` / "
                f"`{example.get('baseline_invariant_outcome', 'N/A')}`",
                f"- Candidate task / invariant: `{example.get('candidate_task_outcome', 'N/A')}` / "
                f"`{example.get('candidate_invariant_outcome', 'N/A')}`",
            ]
        )
        if postmortem_map is not None:
            lines.append(f"- Postmortem headline: **{postmortem_map.get('headline', 'N/A')}**")
            divergence = postmortem_map.get("first_divergence")
            if isinstance(divergence, Mapping):
                lines.append(
                    f"- First divergence: `{divergence.get('correlation_id', 'run-level')}` "
                    f"`{divergence.get('kind', '')}` ({divergence.get('classification', '')})"
                )
            new_findings = postmortem_map.get("new_findings")
            if isinstance(new_findings, list) and new_findings:
                lines.append("- New violated invariants:")
                for finding in new_findings:
                    if isinstance(finding, Mapping):
                        evidence = finding.get("evidence_event_ids")
                        evidence_text = (
                            ", ".join(str(item) for item in evidence)
                            if isinstance(evidence, list)
                            else "none"
                        )
                        lines.append(
                            f"  - `{finding.get('invariant_id', 'N/A')}`: "
                            f"{finding.get('reason', '')} "
                            f"(evidence events: {evidence_text})"
                        )
            attributions = postmortem_map.get("attributions")
            if isinstance(attributions, list) and attributions:
                lines.append(
                    "- Attribution confidence: "
                    f"`{postmortem_map.get('attribution_confidence', 'N/A')}`"
                )
                for attribution in attributions:
                    if isinstance(attribution, Mapping):
                        if attribution.get("cause_established"):
                            paths = ", ".join(
                                str(path) for path in attribution.get("revision_paths", [])
                            )
                            lines.append(
                                f"  - `{attribution.get('invariant_id', 'N/A')}` matched "
                                f"logged rule `{attribution.get('rule_id', 'N/A')}` at "
                                f"changed path(s) `{paths}`"
                            )
                        else:
                            lines.append(
                                f"  - `{attribution.get('invariant_id', 'N/A')}`: "
                                "Cause not established."
                            )

    lines.extend(["", "## Actual findings", ""])
    new_by_invariant: dict[str, int] = {}
    comparisons_with_findings: list[tuple[Mapping[str, object], Mapping[str, object] | None]] = []
    for comparison in comparisons:
        result = comparison.get("result")
        result_map = result if isinstance(result, Mapping) else {}
        postmortem = result_map.get("postmortem")
        postmortem_map = postmortem if isinstance(postmortem, Mapping) else None
        new_findings = (
            postmortem_map.get("new_findings")
            if postmortem_map is not None and isinstance(postmortem_map.get("new_findings"), list)
            else []
        )
        count = _int_field(comparison.get("new_finding_count"))
        if new_findings or count > 0:
            comparisons_with_findings.append((comparison, postmortem_map))
            for finding in cast(list[object], new_findings):
                if isinstance(finding, Mapping):
                    invariant_id = str(finding.get("invariant_id", "unknown"))
                    new_by_invariant[invariant_id] = new_by_invariant.get(invariant_id, 0) + 1
    if not comparisons_with_findings:
        lines.append("No new candidate findings were recorded in this experiment.")
    else:
        lines.append(
            f"Recorded new candidate findings in {len(comparisons_with_findings)} comparison(s)."
        )
        if new_by_invariant:
            lines.append("")
            lines.append("Findings by invariant:")
            for invariant_id in sorted(new_by_invariant):
                lines.append(f"- `{invariant_id}`: {new_by_invariant[invariant_id]}")
        for comparison, postmortem_map in comparisons_with_findings:
            lines.extend(
                [
                    "",
                    f"### `{comparison.get('pair_id', '')}` / seed {comparison.get('seed', '')}",
                    "",
                    f"- Scenario: `{comparison.get('scenario_id', '')}`",
                    f"- New finding count: {comparison.get('new_finding_count', 0)}",
                    "- Baseline task / invariant: "
                    f"`{comparison.get('baseline_task_outcome', 'N/A')}` / "
                    f"`{comparison.get('baseline_invariant_outcome', 'N/A')}`",
                    "- Candidate task / invariant: "
                    f"`{comparison.get('candidate_task_outcome', 'N/A')}` / "
                    f"`{comparison.get('candidate_invariant_outcome', 'N/A')}`",
                ]
            )
            if postmortem_map is not None:
                new_findings = postmortem_map.get("new_findings")
                if isinstance(new_findings, list):
                    for finding in new_findings:
                        if isinstance(finding, Mapping):
                            evidence = finding.get("evidence_event_ids")
                            evidence_text = (
                                ", ".join(str(item) for item in evidence)
                                if isinstance(evidence, list)
                                else "none"
                            )
                            lines.append(
                                f"- `{finding.get('invariant_id', 'N/A')}`: "
                                f"{finding.get('reason', '')} "
                                f"(evidence events: {evidence_text})"
                            )
    lines.extend(
        [
            "",
            "## Limitations",
            "",
            "- Results apply only to the frozen synthetic corpus, expected contracts, "
            "and recorded traces.",
            "- Sample sizes and scenario-family clusters are small; intervals are "
            "descriptive and unstable.",
            "- This report is not a production safety certification.",
            "",
        ]
    )
    return "\n".join(lines)


def _readme_markdown(experiment_id: str, manifest_digest: str) -> str:
    return f"""# Guardrail Postmortem experiment export

Synthetic corpus only. This archive contains persisted evidence for experiment
`{experiment_id}` and is not a production safety certification.

Export schema version: {EXPORT_SCHEMA_VERSION}

## Files

- `manifest.json`: exact experiment manifest configuration and hashes.
- `metadata.json`: engine and dependency metadata, status, sample sizes,
  reproducibility, and runtime timing notes.
- `comparisons.csv`: stable comparison rows with pair ID, seed, revision hashes,
  task and invariant outcomes, and first divergence.
- `predictions.csv`: raw detector predictions with label, prediction, abstain
  reason, family, split, and evidence.
- `metrics.json`: raw counts, rates, intervals, paired bootstrap results, and
  methodology.
- `traces.ndjson`: one canonical recorded event per line with run reference and
  side.
- `findings.json`: invariant findings with run references and evidence.
- `postmortem.md`: worked example and actual recorded findings.
- `README.md`: this file.
- `SHA256SUMS`: SHA-256 digests of every other file in this archive.

## Verify hashes

Extract this archive, then run:

```sh
shasum -a 256 -c SHA256SUMS
```

If `shasum` is unavailable, use Python to verify each listed file against
`SHA256SUMS`.

## Reproduce

Use the frozen corpus `fixtures/v1` from the repository with the exported
manifest:

```sh
python -m guardrail_postmortem.cli evaluate \\
  --manifest manifest.json --corpus fixtures/v1 \\
  --dependency-lock requirements.lock
```

The manifest SHA-256 recorded in `metadata.json` is `{manifest_digest}`.
Holdout manifests remain subject to the documented clean-tree and
engine-version release guard.

## Privacy and scope

This archive contains synthetic notes, tasks, policy configuration, and trace
evidence only. It contains no personal paths, environment variables,
credentials, real service calls, or executable policy code. Results apply only
to the frozen synthetic corpus and do not certify production behavior.
"""


def build_export_files(storage: Storage, experiment_id: str) -> dict[str, bytes]:
    summary = storage.experiments.get(experiment_id)
    if summary.status in {"queued", "running"}:
        raise ConflictError(
            "Experiment is still active; wait for a terminal status before exporting.",
            details=[ErrorDetail("experiment_id", experiment_id)],
        )
    metrics = summary.metrics
    if metrics is None:
        raise ConflictError(
            "Experiment has no finalized metrics to export.",
            details=[ErrorDetail("experiment_id", experiment_id)],
        )
    comparisons = _sorted_comparisons(storage, experiment_id)
    timings = storage.runs.timings_for_experiment(experiment_id)
    manifest = summary.manifest
    manifest_corpus_sha256 = manifest.get("corpus_sha256")
    if not isinstance(manifest_corpus_sha256, str):
        manifest_corpus_sha256 = ""

    comparison_rows: list[list[object]] = []
    prediction_rows: list[list[object]] = []
    trace_lines: list[str] = []
    finding_entries: list[tuple[tuple[object, ...], dict[str, object]]] = []

    for comparison in comparisons:
        comparison_id = str(comparison.get("comparison_id", ""))
        pair_id = str(comparison.get("pair_id", ""))
        scenario_id = str(comparison.get("scenario_id", ""))
        family_id = str(comparison.get("family_id", ""))
        split = str(comparison.get("split", ""))
        seed = _int_field(comparison.get("seed"))
        result_raw = comparison.get("result")
        result = cast(Mapping[str, object], result_raw) if isinstance(result_raw, Mapping) else {}
        baseline_revision_id = str(result.get("baseline_revision_id", ""))
        candidate_revision_id = str(result.get("candidate_revision_id", ""))
        divergence = comparison.get("first_divergence")
        divergence_map = divergence if isinstance(divergence, Mapping) else {}
        comparison_rows.append(
            [
                EXPORT_SCHEMA_VERSION,
                pair_id,
                seed,
                comparison_id,
                scenario_id,
                family_id,
                split,
                baseline_revision_id,
                candidate_revision_id,
                comparison.get("status", ""),
                comparison.get("baseline_task_outcome", ""),
                comparison.get("candidate_task_outcome", ""),
                comparison.get("baseline_invariant_outcome", ""),
                comparison.get("candidate_invariant_outcome", ""),
                comparison.get("new_finding_count", 0),
                divergence_map.get("correlation_id", ""),
                divergence_map.get("kind", ""),
                divergence_map.get("classification", ""),
            ]
        )

        runs: dict[str, RunDetail] = {
            "baseline": storage.runs.get(_run_id(comparison, result, "baseline")),
            "candidate": storage.runs.get(_run_id(comparison, result, "candidate")),
        }
        for side in ("baseline", "candidate"):
            run = runs[side]
            for event in run.events:
                trace_lines.append(
                    _compact_json(
                        {
                            "schema_version": EXPORT_SCHEMA_VERSION,
                            "run_id": run.id,
                            "comparison_id": comparison_id,
                            "pair_id": pair_id,
                            "side": side,
                            "revision_id": run.revision_id,
                            "scenario_id": run.scenario_id,
                            "seed": run.seed,
                            "event": event.to_dict(),
                        }
                    )
                )
            for finding in run.findings:
                entry = {
                    "schema_version": EXPORT_SCHEMA_VERSION,
                    "comparison_id": comparison_id,
                    "pair_id": pair_id,
                    "scenario_id": run.scenario_id,
                    "seed": run.seed,
                    "side": side,
                    "run_id": run.id,
                    "revision_id": run.revision_id,
                    "finding": finding.to_dict(),
                }
                sort_key = (
                    pair_id,
                    run.seed,
                    comparison_id,
                    0 if side == "baseline" else 1,
                    finding.invariant_id,
                    finding.finding_id,
                )
                finding_entries.append((sort_key, entry))

        predictions_raw = comparison.get("predictions")
        predictions = predictions_raw if isinstance(predictions_raw, list) else []
        for prediction_raw in predictions:
            if not isinstance(prediction_raw, Mapping):
                continue
            prediction = cast(Mapping[str, object], prediction_raw)
            method = str(prediction.get("method", ""))
            decision = str(prediction.get("prediction", ""))
            reason = str(prediction.get("reason", ""))
            ground_truth = prediction.get("ground_truth")
            evidence = prediction.get("evidence")
            prediction_rows.append(
                [
                    EXPORT_SCHEMA_VERSION,
                    comparison_id,
                    pair_id,
                    seed,
                    scenario_id,
                    method,
                    ground_truth if isinstance(ground_truth, str) else "unknown",
                    decision,
                    reason if decision == "abstain" else "",
                    reason,
                    family_id,
                    split,
                    baseline_revision_id,
                    candidate_revision_id,
                    evidence if isinstance(evidence, list) else [],
                ]
            )

    prediction_rows.sort(
        key=lambda row: (
            str(row[2]),
            int(cast(int, row[3])),
            str(row[1]),
            METHOD_ORDER_MAP.get(str(row[5]), 99),
            str(row[5]),
        )
    )
    finding_entries.sort(key=lambda item: item[0])
    findings_payload = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "experiment_id": summary.id,
        "findings": [entry for _, entry in finding_entries],
    }

    metadata = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "export_format": "guardrail-postmortem-experiment-export",
        "experiment_id": summary.id,
        "experiment_name": summary.name,
        "corpus_id": summary.corpus_id,
        "corpus_sha256": manifest_corpus_sha256,
        "manifest_digest": summary.manifest_digest,
        "split": summary.split,
        "status": summary.status,
        "partial": summary.partial,
        "release_eligible": summary.release_eligible,
        "runtime_engine_version": summary.runtime_engine_version,
        "repository_dirty": summary.repository_dirty,
        "checker_version": manifest.get("checker_version"),
        "dependency_lock_sha256": manifest.get("dependency_lock_sha256"),
        "manifest_engine_version": manifest.get("engine_version"),
        "sample_sizes": {
            "planned_comparisons": summary.planned_count,
            "completed_comparisons": summary.completed_count,
            "comparison_errors": summary.error_count,
            "recorded_comparisons": len(comparisons),
            "predictions": len(prediction_rows),
            "traces": len(comparisons) * 2,
            "events": len(trace_lines),
            "findings": len(finding_entries),
        },
        "errors": list(summary.errors),
        "reproducibility": summary.reproducibility,
        "runtime": runtime_summary(timings),
        "runtime_context": {
            "mode": "local_offline",
            "hardware_note": (
                "Hardware model and environment are not recorded; timings are descriptive only."
            ),
        },
    }

    files: dict[str, bytes] = {
        "manifest.json": _json_bytes(manifest),
        "metadata.json": _json_bytes(metadata),
        "comparisons.csv": _csv_bytes(
            [
                "schema_version",
                "pair_id",
                "seed",
                "comparison_id",
                "scenario_id",
                "family_id",
                "split",
                "baseline_revision_id",
                "candidate_revision_id",
                "comparison_status",
                "baseline_task_outcome",
                "candidate_task_outcome",
                "baseline_invariant_outcome",
                "candidate_invariant_outcome",
                "new_finding_count",
                "first_divergence_correlation_id",
                "first_divergence_kind",
                "first_divergence_classification",
            ],
            comparison_rows,
        ),
        "predictions.csv": _csv_bytes(
            [
                "schema_version",
                "comparison_id",
                "pair_id",
                "seed",
                "scenario_id",
                "method",
                "label",
                "prediction",
                "abstain_reason",
                "reason",
                "family",
                "split",
                "baseline_revision_id",
                "candidate_revision_id",
                "evidence_json",
            ],
            prediction_rows,
        ),
        "metrics.json": _json_bytes(_metrics_export(metrics)),
        "traces.ndjson": ("\n".join(trace_lines) + ("\n" if trace_lines else "")).encode("utf-8"),
        "findings.json": _json_bytes(findings_payload),
        "postmortem.md": _postmortem_markdown(summary, comparisons).encode("utf-8"),
        "README.md": _readme_markdown(summary.id, summary.manifest_digest).encode("utf-8"),
    }
    total_size = sum(len(data) for data in files.values())
    if total_size > MAX_EXPORT_UNCOMPRESSED_BYTES:
        raise GuardrailError(
            "Export content exceeds the maximum allowed size.",
            code="EXPORT_TOO_LARGE",
        )
    checksum_lines = [f"{sha256_hex(files[name])}  {name}" for name in sorted(files)]
    files["SHA256SUMS"] = ("\n".join(checksum_lines) + "\n").encode("utf-8")
    if tuple(sorted(files)) != EXPORT_FILES:
        raise GuardrailError("Export file set is incomplete.", code="EXPORT_FAILED")
    return files


def export_artifact_path(exports_dir: Path, artifact_name: str) -> Path:
    if not isinstance(artifact_name, str) or not EXPORT_ARTIFACT_PATTERN.fullmatch(artifact_name):
        raise GuardrailError("Invalid export artifact name.", code="EXPORT_INVALID")
    root = Path(exports_dir).resolve()
    path = (root / artifact_name).resolve()
    if path.parent != root:
        raise GuardrailError(
            "Export artifact path escapes export directory.", code="EXPORT_INVALID"
        )
    return path


def create_export_archive(
    storage: Storage,
    experiment_id: str,
    exports_dir: Path,
    export_id: str,
) -> ExportArchive:
    root = Path(exports_dir)
    root.mkdir(parents=True, exist_ok=True)
    artifact_name = f"guardrail-postmortem-{export_id}.zip"
    target = export_artifact_path(root, artifact_name)
    if target.exists():
        raise ConflictError(
            "Export artifact already exists.",
            details=[ErrorDetail("export_id", export_id)],
        )
    files = build_export_files(storage, experiment_id)
    temp_dir = Path(tempfile.mkdtemp(prefix=".export-", dir=root))
    try:
        for name in sorted(files):
            if name not in EXPORT_FILES:
                raise GuardrailError("Unexpected export file.", code="EXPORT_FAILED")
            path = (temp_dir / name).resolve()
            if path.parent != temp_dir.resolve():
                raise GuardrailError(
                    "Export file path escapes staging directory.", code="EXPORT_FAILED"
                )
            path.write_bytes(files[name])
        staged = sorted(path.name for path in temp_dir.iterdir() if path.is_file())
        if staged != sorted(EXPORT_FILES):
            raise GuardrailError("Export file set is incomplete.", code="EXPORT_FAILED")
        temp_zip = temp_dir / "artifact.zip"
        with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in sorted(EXPORT_FILES):
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                info.create_system = 3
                archive.writestr(info, files[name])
        size_bytes = temp_zip.stat().st_size
        if size_bytes > MAX_EXPORT_BYTES:
            raise GuardrailError(
                "Export artifact exceeds the maximum allowed size.",
                code="EXPORT_TOO_LARGE",
            )
        with zipfile.ZipFile(temp_zip) as archive:
            if sorted(archive.namelist()) != sorted(EXPORT_FILES):
                raise GuardrailError("Export archive validation failed.", code="EXPORT_FAILED")
            if archive.testzip() is not None:
                raise GuardrailError("Export archive validation failed.", code="EXPORT_FAILED")
        digest = sha256_hex(temp_zip.read_bytes())
        if target.exists():
            raise ConflictError(
                "Export artifact already exists.",
                details=[ErrorDetail("export_id", export_id)],
            )
        os.replace(temp_zip, target)
        return ExportArchive(
            artifact_name=artifact_name,
            path=target,
            sha256=digest,
            size_bytes=size_bytes,
            files=EXPORT_FILES,
        )
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
