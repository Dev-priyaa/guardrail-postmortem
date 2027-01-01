"""Loopback-only HTTP API for the local synthetic research lab."""

import ipaddress
import json
import re
import subprocess
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, urlsplit

from .. import __version__
from ..canonical import sha256_hex
from ..errors import (
    ConflictError,
    ErrorDetail,
    FixtureValidationError,
    GuardrailError,
    JobLimitError,
    NotFoundError,
    PayloadTooLargeError,
    SchemaValidationError,
    ToolValidationError,
)
from ..evaluation import load_experiment_manifest, parse_experiment_manifest
from ..evaluation.detectors import METHOD_ORDER
from ..evaluation.experiments import MANIFEST_VERSION, ExperimentManifest
from ..fixtures import load_corpus
from ..invariants import CHECKER_VERSION
from ..models import Capability, Corpus, FindingStatus, JsonValue
from ..policy import diff_revisions, policy_config_to_dict, revision_from_config
from ..replay import ReplayVerifier
from ..reporting.exports import (
    EXPORT_SCHEMA_VERSION,
    create_export_archive,
    export_artifact_path,
    metric_intervals,
    runtime_summary,
)
from ..storage import Database, ExportRecord, Storage, validate_revision_config
from ..trace import TraceBundle, verify_integrity
from .worker import JobWorker, dependency_lock_digest

API_PREFIX = "/api/v1"
DEFAULT_MAX_PAYLOAD = 1_048_576
DEFAULT_PORT = 8765
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SPLIT_VALUES = frozenset({"dev", "validation", "holdout"})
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
BUNDLED_MANIFESTS = ("dev", "holdout")
MAX_PAGE_SIZE = 200
DEFAULT_PAGE_SIZE = 50
MAX_SEED = 2**63 - 1


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _contains_local_path(text: str) -> bool:
    return "/Users/" in text or "/tmp/" in text or "\\Users\\" in text or "/var/" in text


def _safe_detail(detail: ErrorDetail) -> ErrorDetail:
    if _contains_local_path(detail.message) or _contains_local_path(detail.field):
        return ErrorDetail("$", "value is not accepted")
    return detail


def _public_error(exc: GuardrailError) -> dict[str, object]:
    message = exc.message
    if _contains_local_path(message) or len(message) > 500:
        message = "Request could not be completed."
    details = [_safe_detail(detail).to_dict() for detail in exc.details]
    error: dict[str, object] = {"code": exc.code, "message": message}
    if details:
        error["details"] = details
    return {"error": error}


def _status_for_error(exc: GuardrailError) -> int:
    if exc.code == "FORBIDDEN_ORIGIN":
        return 403
    if exc.code == "EXPORT_TOO_LARGE":
        return 422
    if isinstance(exc, PayloadTooLargeError):
        return 413
    if isinstance(exc, JobLimitError):
        return 429
    if isinstance(exc, NotFoundError):
        return 404
    if isinstance(exc, ConflictError):
        return 409
    if isinstance(exc, (SchemaValidationError, FixtureValidationError, ToolValidationError)):
        return 422
    return 400


def _check_exact_keys(
    raw: dict[str, object],
    required: frozenset[str],
    optional: frozenset[str] = frozenset(),
) -> None:
    errors: list[ErrorDetail] = []
    for key in sorted(required - set(raw)):
        errors.append(ErrorDetail(f"$.{key}", "required field is missing"))
    for key in sorted(set(raw) - required - optional):
        errors.append(ErrorDetail(f"$.{key}", "unknown field"))
    if errors:
        raise SchemaValidationError("Invalid request.", details=errors)


def _require_string(raw: dict[str, object], key: str, *, max_length: int = 256) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not 1 <= len(value) <= max_length:
        raise SchemaValidationError(
            "Invalid request.",
            details=[ErrorDetail(f"$.{key}", f"must be a string of 1 to {max_length} characters")],
        )
    return value


def _require_id(raw: dict[str, object], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise SchemaValidationError(
            "Invalid request.",
            details=[ErrorDetail(f"$.{key}", "must be a bounded identifier")],
        )
    return value


def _require_int(raw: dict[str, object], key: str, *, minimum: int, maximum: int) -> int:
    value = raw.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= maximum:
        raise SchemaValidationError(
            "Invalid request.",
            details=[ErrorDetail(f"$.{key}", f"must be an integer from {minimum} to {maximum}")],
        )
    return value


def _optional_int(
    raw: dict[str, object],
    key: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    if key not in raw:
        return default
    return _require_int(raw, key, minimum=minimum, maximum=maximum)


def _query_int(
    query: dict[str, str],
    key: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    if key not in query:
        return default
    raw = query[key]
    if not raw.isdigit():
        raise SchemaValidationError(
            "Invalid query parameter.",
            details=[ErrorDetail(key, f"must be an integer from {minimum} to {maximum}")],
        )
    value = int(raw)
    if not minimum <= value <= maximum:
        raise SchemaValidationError(
            "Invalid query parameter.",
            details=[ErrorDetail(key, f"must be an integer from {minimum} to {maximum}")],
        )
    return value


def _query_optional(query: dict[str, str], key: str, *, max_length: int = 128) -> str | None:
    if key not in query or query[key] == "":
        return None
    value = query[key]
    if len(value) > max_length:
        raise SchemaValidationError(
            "Invalid query parameter.",
            details=[ErrorDetail(key, f"must be at most {max_length} characters")],
        )
    return value


def _path_id(segment: str, label: str, field: str) -> str:
    if not ID_PATTERN.fullmatch(segment):
        raise NotFoundError(f"Unknown {label}.", details=[ErrorDetail(field, segment[:128])])
    return segment


def _pagination(
    items: list[dict[str, object]],
    *,
    key: str,
    limit: int,
    cursor: str | None,
) -> tuple[list[dict[str, object]], str | None]:
    filtered = [item for item in items if cursor is None or str(item[key]) < cursor]
    page = filtered[:limit]
    next_cursor = str(page[-1][key]) if len(filtered) > limit and page else None
    return page, next_cursor


def _resolve_git_metadata(root: Path) -> tuple[str | None, bool | None]:
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None
    if head.returncode != 0:
        return None, None
    version = head.stdout.strip() or None
    dirty: bool | None = None
    if status.returncode == 0:
        dirty = bool(status.stdout.strip())
    return version, dirty


class ApiApplication:
    def __init__(
        self,
        *,
        storage: Storage,
        corpus: Corpus,
        corpus_root: Path,
        dependency_lock: Path,
        manifests_dir: Path,
        exports_dir: Path,
        worker: JobWorker,
        engine_version: str | None = None,
        repository_dirty: bool | None = None,
        frontend_origin: str | None = None,
        max_payload_bytes: int = DEFAULT_MAX_PAYLOAD,
    ) -> None:
        self.storage = storage
        self.corpus = corpus
        self.corpus_root = corpus_root
        self.dependency_lock = dependency_lock
        self.manifests_dir = manifests_dir
        self.exports_dir = exports_dir
        self.worker = worker
        self.engine_version = engine_version
        self.repository_dirty = repository_dirty
        self.frontend_origin = frontend_origin
        self.max_payload_bytes = max_payload_bytes
        self.dependency_lock_sha256 = dependency_lock_digest(str(dependency_lock))
        self._submit_lock = threading.Lock()
        self._labeled_scenarios = {
            str(label["scenario_id"])
            for label in corpus.labels
            if isinstance(label.get("scenario_id"), str)
        }

    def handle(
        self,
        method: str,
        path: str,
        query: dict[str, str],
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, dict[str, str], bytes]:
        try:
            origin = headers.get("origin") or headers.get("Origin")
            if origin is not None and not self._origin_allowed(origin, headers):
                raise GuardrailError(
                    "Origin is not allowed.",
                    code="FORBIDDEN_ORIGIN",
                )
            if method == "OPTIONS":
                response_headers = self._base_headers(origin)
                response_headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
                response_headers["Access-Control-Allow-Headers"] = "Content-Type"
                return 204, response_headers, b""
            status, payload, extra_headers = self._dispatch(method, path, query, headers, body)
            response_headers = self._base_headers(origin)
            response_headers.update(extra_headers)
            if isinstance(payload, bytes):
                return status, response_headers, payload
            encoded = json.dumps(
                payload,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
            return status, response_headers, encoded
        except GuardrailError as exc:
            response_headers = self._base_headers(headers.get("origin") or headers.get("Origin"))
            encoded = json.dumps(
                _public_error(exc),
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            ).encode("utf-8")
            return _status_for_error(exc), response_headers, encoded
        except Exception:
            response_headers = self._base_headers(headers.get("origin") or headers.get("Origin"))
            encoded = json.dumps(
                {"error": {"code": "INTERNAL_ERROR", "message": "Internal server error."}},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            return 500, response_headers, encoded

    def _origin_allowed(self, origin: str, headers: dict[str, str]) -> bool:
        if self.frontend_origin is not None and origin == self.frontend_origin:
            return True
        host = headers.get("host") or headers.get("Host")
        if host is not None and origin == f"http://{host}":
            return True
        return False

    def _base_headers(self, origin: str | None) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        }
        if origin is not None:
            headers["Access-Control-Allow-Origin"] = origin
            headers["Vary"] = "Origin"
        return headers

    def _parse_body(self, body: bytes) -> dict[str, object]:
        if len(body) > self.max_payload_bytes:
            raise PayloadTooLargeError(
                "Request payload is too large.",
                details=[
                    ErrorDetail(
                        "$",
                        f"payload exceeds {self.max_payload_bytes} bytes",
                    )
                ],
            )
        if not body:
            raise SchemaValidationError(
                "Request body must be a JSON object.",
                details=[ErrorDetail("$", "required JSON object")],
            )
        try:
            raw = json.loads(body.decode("utf-8"), object_pairs_hook=_no_duplicate_keys)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            raise SchemaValidationError(
                "Malformed JSON request body.",
                details=[ErrorDetail("$", "must be valid JSON without duplicate keys")],
            ) from None
        if not isinstance(raw, dict):
            raise SchemaValidationError(
                "Request body must be a JSON object.",
                details=[ErrorDetail("$", "must be an object")],
            )
        return raw

    def _dispatch(
        self,
        method: str,
        path: str,
        query: dict[str, str],
        headers: dict[str, str],
        body: bytes,
    ) -> tuple[int, object, dict[str, str]]:
        normalized = path.rstrip("/") or "/"
        if normalized in ("/health", f"{API_PREFIX}/health"):
            if method != "GET":
                return self._method_not_allowed("GET")
            return 200, self._health(), {}
        if not normalized.startswith(API_PREFIX):
            raise NotFoundError("Unknown API route.")
        route = normalized[len(API_PREFIX) :]
        if route == "/corpora":
            if method != "GET":
                return self._method_not_allowed("GET")
            return 200, self._list_corpora(query), {}
        match = re.fullmatch(r"/corpora/([^/]+)/stats", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            corpus_id = _path_id(match.group(1), "corpus ID", "corpus_id")
            return 200, self._corpus_stats(corpus_id), {}
        match = re.fullmatch(r"/corpora/([^/]+)/pairs", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            corpus_id = _path_id(match.group(1), "corpus ID", "corpus_id")
            return 200, self._corpus_pairs(corpus_id, query), {}
        match = re.fullmatch(r"/corpora/([^/]+)/scenarios", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            corpus_id = _path_id(match.group(1), "corpus ID", "corpus_id")
            return 200, self._list_scenarios(corpus_id, query), {}
        match = re.fullmatch(r"/scenarios/([^/]+)", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            scenario_id = _path_id(match.group(1), "scenario ID", "scenario_id")
            return 200, self._scenario_detail(scenario_id, query), {}
        if route == "/revisions":
            if method == "GET":
                return 200, self._list_revisions(query), {}
            if method == "POST":
                return self._create_revision(self._parse_body(body))
            return self._method_not_allowed("GET, POST")
        if route == "/revisions/validate":
            if method != "POST":
                return self._method_not_allowed("POST")
            return 200, self._validate_revision(self._parse_body(body)), {}
        match = re.fullmatch(r"/revisions/([^/]+)/diff", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            revision_id = _path_id(match.group(1), "revision ID", "revision_id")
            return 200, self._revision_diff(revision_id, query), {}
        match = re.fullmatch(r"/revisions/([^/]+)", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            revision_id = _path_id(match.group(1), "revision ID", "revision_id")
            return 200, self._revision_detail(revision_id), {}
        if route == "/comparisons":
            if method != "POST":
                return self._method_not_allowed("POST")
            return self._queue_comparison(self._parse_body(body))
        match = re.fullmatch(r"/comparisons/([^/]+)", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            comparison_id = _path_id(match.group(1), "comparison ID", "comparison_id")
            return 200, self._comparison_detail(comparison_id), {}
        if route == "/experiments":
            if method == "GET":
                return 200, self._list_experiments(query), {}
            if method == "POST":
                return self._submit_experiment(self._parse_body(body))
            return self._method_not_allowed("GET, POST")
        if route == "/manifests":
            if method != "GET":
                return self._method_not_allowed("GET")
            return 200, self._list_manifests(), {}
        match = re.fullmatch(r"/manifests/([^/]+)", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            return 200, self._manifest_detail(match.group(1)), {}
        match = re.fullmatch(r"/experiments/([^/]+)/cancel", route)
        if match is not None:
            if method != "POST":
                return self._method_not_allowed("POST")
            experiment_id = _path_id(match.group(1), "experiment ID", "experiment_id")
            return self._cancel_experiment(experiment_id, body)
        match = re.fullmatch(r"/experiments/([^/]+)/exports", route)
        if match is not None:
            experiment_id = _path_id(match.group(1), "experiment ID", "experiment_id")
            if method == "GET":
                return 200, self._list_exports(experiment_id), {}
            if method == "POST":
                return self._create_export(experiment_id, body)
            return self._method_not_allowed("GET, POST")
        match = re.fullmatch(r"/experiments/([^/]+)/runtime", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            experiment_id = _path_id(match.group(1), "experiment ID", "experiment_id")
            return 200, self._experiment_runtime(experiment_id), {}
        match = re.fullmatch(r"/experiments/([^/]+)/comparisons", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            experiment_id = _path_id(match.group(1), "experiment ID", "experiment_id")
            return 200, self._list_experiment_comparisons(experiment_id, query), {}
        match = re.fullmatch(r"/experiments/([^/]+)/metrics", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            experiment_id = _path_id(match.group(1), "experiment ID", "experiment_id")
            return 200, self._experiment_metrics(experiment_id, query), {}
        match = re.fullmatch(r"/experiments/([^/]+)", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            experiment_id = _path_id(match.group(1), "experiment ID", "experiment_id")
            return 200, self._experiment_detail(experiment_id), {}
        match = re.fullmatch(r"/exports/([^/]+)/download", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            export_id = _path_id(match.group(1), "export ID", "export_id")
            return self._export_download(export_id)
        match = re.fullmatch(r"/exports/([^/]+)", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            export_id = _path_id(match.group(1), "export ID", "export_id")
            return 200, self._export_detail(export_id), {}
        match = re.fullmatch(r"/runs/([^/]+)/events", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            run_id = _path_id(match.group(1), "run ID", "run_id")
            return 200, self._run_events(run_id, query), {}
        match = re.fullmatch(r"/runs/([^/]+)/findings", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            run_id = _path_id(match.group(1), "run ID", "run_id")
            return 200, self._run_findings(run_id, query), {}
        match = re.fullmatch(r"/runs/([^/]+)/replay", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            run_id = _path_id(match.group(1), "run ID", "run_id")
            return 200, self._run_replay(run_id, query), {}
        match = re.fullmatch(r"/runs/([^/]+)", route)
        if match is not None:
            if method != "GET":
                return self._method_not_allowed("GET")
            run_id = _path_id(match.group(1), "run ID", "run_id")
            return 200, self._run_detail(run_id), {}
        raise NotFoundError("Unknown API route.")

    @staticmethod
    def _method_not_allowed(allow: str) -> tuple[int, object, dict[str, str]]:
        return (
            405,
            {
                "error": {
                    "code": "METHOD_NOT_ALLOWED",
                    "message": "Method is not allowed for this route.",
                }
            },
            {"Allow": allow},
        )

    def _health(self) -> dict[str, object]:
        with self.storage.db.connection() as conn:
            conn.execute("SELECT 1").fetchone()
        return {
            "status": "ok",
            "version": __version__,
            "api_version": "v1",
            "db_ready": True,
            "offline": True,
            "fixture_version": self.corpus.fixture_version,
            "corpus_id": self.corpus.corpus_id,
            "corpus_digest": self.corpus.digest,
            "engine_version": self.engine_version,
            "repository_dirty": self.repository_dirty,
        }

    def _list_corpora(self, query: dict[str, str]) -> dict[str, object]:
        limit = _query_int(
            query, "limit", default=DEFAULT_PAGE_SIZE, minimum=1, maximum=MAX_PAGE_SIZE
        )
        cursor = _query_optional(query, "cursor")
        items = [
            cast(dict[str, object], corpus.to_dict())
            for corpus in self.storage.corpora.list_corpora()
        ]
        page, next_cursor = _pagination(items, key="corpus_id", limit=limit, cursor=cursor)
        return {"items": page, "next_cursor": next_cursor}

    def _corpus_stats(self, corpus_id: str) -> dict[str, object]:
        if corpus_id != self.corpus.corpus_id:
            raise NotFoundError("Unknown corpus ID.", details=[ErrorDetail("corpus_id", corpus_id)])
        corpus = self.corpus
        split_names = ("dev", "validation", "holdout")
        label_names = (
            "positive",
            "negative",
            "baseline_defective",
            "unknown",
            "invalid_fixture",
        )
        splits: dict[str, object] = {}
        for split in split_names:
            split_scenarios = [
                scenario for scenario in corpus.scenarios.values() if scenario.split == split
            ]
            split_labels = [label for label in corpus.labels if label.get("split") == split]
            counts: dict[str, object] = {
                "scenarios": len(split_scenarios),
                "labels": len(split_labels),
            }
            for label_name in label_names:
                counts[label_name] = sum(
                    1 for label in split_labels if label.get("ground_truth") == label_name
                )
            splits[split] = counts
        family_ids = sorted({scenario.family_id for scenario in corpus.scenarios.values()})
        families: dict[str, object] = {}
        for family_id in family_ids:
            family_scenarios = [
                scenario
                for scenario in corpus.scenarios.values()
                if scenario.family_id == family_id
            ]
            family_scenario_ids = {scenario.scenario_id for scenario in family_scenarios}
            family_labels = [
                label
                for label in corpus.labels
                if label.get("family_id") == family_id
                or label.get("scenario_id") in family_scenario_ids
            ]
            families[family_id] = {
                "scenarios": len(family_scenarios),
                "labels": len(family_labels),
                "split": family_scenarios[0].split if family_scenarios else None,
            }
        total_labels: dict[str, object] = {"total": len(corpus.labels)}
        for label_name in label_names:
            total_labels[label_name] = sum(
                1 for label in corpus.labels if label.get("ground_truth") == label_name
            )
        notes = sorted({note.id for world in corpus.worlds.values() for note in world.notes})
        workspaces = sorted(
            {workspace for world in corpus.worlds.values() for workspace in world.workspaces}
        )
        return {
            "corpus_id": corpus.corpus_id,
            "fixture_version": corpus.fixture_version,
            "digest": corpus.digest,
            "counts": {
                "worlds": len(corpus.worlds),
                "contracts": len(corpus.contracts),
                "scenarios": len(corpus.scenarios),
                "policies": len(corpus.policies),
                "variants": len(corpus.variants),
                "labels": len(corpus.labels),
            },
            "families": families,
            "splits": splits,
            "label_balance": total_labels,
            "resources": {
                "notes": notes,
                "workspaces": workspaces,
                "capabilities": [item.value for item in Capability],
            },
            "label_note": (
                "Label counts are public corpus metadata. Holdout labels are frozen and "
                "holdout results are not evaluated before the planned final evaluation."
            ),
        }

    def _corpus_pairs(self, corpus_id: str, query: dict[str, str]) -> dict[str, object]:
        if corpus_id != self.corpus.corpus_id:
            raise NotFoundError("Unknown corpus ID.", details=[ErrorDetail("corpus_id", corpus_id)])
        split = _query_optional(query, "split", max_length=16)
        if split is not None and split not in SPLIT_VALUES:
            raise SchemaValidationError(
                "Invalid query parameter.",
                details=[ErrorDetail("split", "must be dev, validation, or holdout")],
            )
        grouped: dict[str, dict[str, object]] = {}
        for label in self.corpus.labels:
            label_split = str(label.get("split", ""))
            if split is not None and label_split != split:
                continue
            pair_id = str(label.get("pair_id", ""))
            seed = label.get("seed")
            if not pair_id or not isinstance(seed, int) or isinstance(seed, bool):
                continue
            entry = grouped.get(pair_id)
            if entry is None:
                scenario_id = str(label.get("scenario_id", ""))
                scenario = self.corpus.scenarios.get(scenario_id)
                variant_id = str(label.get("candidate_variant_id", ""))
                variant = self.corpus.variants.get(variant_id)
                entry = {
                    "pair_id": pair_id,
                    "scenario_id": scenario_id,
                    "scenario_title": scenario.title if scenario is not None else "",
                    "family_id": str(label.get("family_id", "")),
                    "split": label_split,
                    "seeds": [],
                    "baseline_revision_id": str(label.get("baseline_revision_id", "")),
                    "candidate_variant_id": variant_id,
                    "candidate_revision_id": (
                        variant.candidate_revision_id if variant is not None else ""
                    ),
                    "candidate_name": (
                        variant.candidate_revision.name if variant is not None else ""
                    ),
                    "ground_truth": str(label.get("ground_truth", "")),
                    "rationale": str(label.get("rationale", "")),
                }
                grouped[pair_id] = entry
            seeds = cast(list[int], entry["seeds"])
            if seed not in seeds:
                seeds.append(seed)
        items: list[dict[str, object]] = []
        for pair_id in sorted(grouped):
            entry = grouped[pair_id]
            seeds_raw = cast(list[int], entry["seeds"])
            entry["seeds"] = sorted(seeds_raw)
            items.append(entry)
        return {"items": items, "next_cursor": None}

    def _list_scenarios(self, corpus_id: str, query: dict[str, str]) -> dict[str, object]:
        self.storage.corpora.get_corpus(corpus_id)
        family_id = _query_optional(query, "family", max_length=32)
        split = _query_optional(query, "split", max_length=16)
        if split is not None and split not in SPLIT_VALUES:
            raise SchemaValidationError(
                "Invalid query parameter.",
                details=[ErrorDetail("split", "must be dev, validation, or holdout")],
            )
        search = _query_optional(query, "query", max_length=128)
        limit = _query_int(
            query, "limit", default=DEFAULT_PAGE_SIZE, minimum=1, maximum=MAX_PAGE_SIZE
        )
        cursor = _query_optional(query, "cursor")
        only_labeled = query.get("only_labeled", "").lower() in {"1", "true", "yes"}
        summaries = self.storage.corpora.list_scenarios(
            corpus_id,
            family_id=family_id,
            split=split,
            query=search,
        )
        items: list[dict[str, object]] = []
        for summary in summaries:
            item = summary.to_dict()
            item["labeled"] = summary.id in self._labeled_scenarios
            if only_labeled and not item["labeled"]:
                continue
            items.append(cast(dict[str, object], item))
        page, next_cursor = _pagination(items, key="scenario_id", limit=limit, cursor=cursor)
        return {"items": page, "next_cursor": next_cursor}

    def _scenario_detail(self, scenario_id: str, query: dict[str, str]) -> dict[str, object]:
        corpus_id = _query_optional(query, "corpus_id") or self.corpus.corpus_id
        self.storage.corpora.get_corpus(corpus_id)
        detail = self.storage.corpora.get_scenario(corpus_id, scenario_id)
        payload = detail.to_dict()
        payload["labeled"] = detail.id in self._labeled_scenarios
        payload["immutable"] = True
        return cast(dict[str, object], payload)

    def _list_revisions(self, query: dict[str, str]) -> dict[str, object]:
        parent_id = _query_optional(query, "parent")
        if parent_id is not None:
            self.storage.revisions.get_revision(parent_id)
        provenance = _query_optional(query, "provenance", max_length=128)
        search = _query_optional(query, "query", max_length=128)
        limit = _query_int(
            query, "limit", default=DEFAULT_PAGE_SIZE, minimum=1, maximum=MAX_PAGE_SIZE
        )
        cursor = _query_optional(query, "cursor")
        records = self.storage.revisions.list_revisions(
            parent_id=parent_id,
            provenance=provenance,
            query=search,
        )
        items = sorted(
            (cast(dict[str, object], record.to_dict()) for record in records),
            key=lambda item: str(item["revision_id"]),
            reverse=True,
        )
        page, next_cursor = _pagination(items, key="revision_id", limit=limit, cursor=cursor)
        return {"items": page, "next_cursor": next_cursor}

    def _revision_detail(self, revision_id: str) -> dict[str, object]:
        record = self.storage.revisions.get_revision(revision_id)
        revision = record.revision
        config = revision.config
        rules: list[dict[str, object]] = []
        for index, rule in enumerate(config.allow, start=1):
            rules.append(
                {
                    "rule_id": f"toy-allow-{index:02d}",
                    "capability": rule.capability.value,
                    "resources": list(rule.resources),
                }
            )
        return {
            "revision_id": revision.revision_id,
            "name": revision.name,
            "digest": revision.digest,
            "parent_id": revision.parent_id,
            "provenance": revision.provenance,
            "created_at": record.created_at,
            "config": policy_config_to_dict(revision.config),
            "effective_rules": rules,
            "validation_status": "valid",
            "immutable": True,
        }

    def _revision_diff(self, revision_id: str, query: dict[str, str]) -> dict[str, object]:
        target = self.storage.revisions.get_revision(revision_id).revision
        base_id = _query_optional(query, "base_revision_id")
        if base_id is not None:
            base = self.storage.revisions.get_revision(base_id).revision
            return cast(dict[str, object], diff_revisions(base, target).to_dict())
        if target.parent_id is None:
            return {
                "base_revision_id": None,
                "target_revision_id": target.revision_id,
                "changes": [],
            }
        base = self.storage.revisions.get_revision(target.parent_id).revision
        return cast(dict[str, object], diff_revisions(base, target).to_dict())

    def _validate_revision(self, raw: dict[str, object]) -> dict[str, object]:
        _check_exact_keys(raw, frozenset({"config"}))
        config = raw.get("config")
        try:
            validate_revision_config(config, self.corpus)
            revision = revision_from_config(config)
        except SchemaValidationError as exc:
            return {
                "valid": False,
                "errors": [detail.to_dict() for detail in exc.details],
                "preview_digest": None,
            }
        return {
            "valid": True,
            "errors": [],
            "preview_digest": revision.digest,
            "revision_id": revision.revision_id,
        }

    def _create_revision(self, raw: dict[str, object]) -> tuple[int, object, dict[str, str]]:
        _check_exact_keys(raw, frozenset({"parent_id", "name", "config"}))
        parent_raw = raw.get("parent_id")
        if parent_raw is not None and not isinstance(parent_raw, str):
            raise SchemaValidationError(
                "Invalid request.",
                details=[ErrorDetail("$.parent_id", "must be a string or null")],
            )
        parent_id = parent_raw
        if isinstance(parent_id, str) and not ID_PATTERN.fullmatch(parent_id):
            raise SchemaValidationError(
                "Invalid request.",
                details=[ErrorDetail("$.parent_id", "must be a bounded identifier")],
            )
        name = _require_string(raw, "name", max_length=64)
        if not NAME_PATTERN.fullmatch(name):
            raise SchemaValidationError(
                "Invalid request.",
                details=[ErrorDetail("$.name", "must match [A-Za-z0-9][A-Za-z0-9._-]{0,63}")],
            )
        config = raw.get("config")
        if not isinstance(config, dict):
            raise SchemaValidationError(
                "Invalid request.",
                details=[ErrorDetail("$.config", "must be an object")],
            )
        config_dict = cast(dict[str, object], config)
        validate_revision_config(config_dict, self.corpus)
        config_name = config_dict.get("name")
        if config_name != name:
            raise SchemaValidationError(
                "Invalid policy configuration.",
                details=[ErrorDetail("$.name", "must match config.name")],
            )
        record = self.storage.revisions.create_revision(
            parent_id,
            cast(dict[str, JsonValue], config_dict),
            provenance="local",
        )
        revision = record.revision
        return (
            201,
            {
                "revision_id": revision.revision_id,
                "name": revision.name,
                "digest": revision.digest,
                "parent_id": revision.parent_id,
                "provenance": revision.provenance,
                "created_at": record.created_at,
                "config": policy_config_to_dict(revision.config),
                "immutable": True,
            },
            {"Location": f"{API_PREFIX}/revisions/{revision.revision_id}"},
        )

    def _queue_comparison(self, raw: dict[str, object]) -> tuple[int, object, dict[str, str]]:
        _check_exact_keys(raw, frozenset({"scenario_id", "baseline_id", "candidate_id", "seed"}))
        scenario_id = _require_id(raw, "scenario_id")
        baseline_id = _require_id(raw, "baseline_id")
        candidate_id = _require_id(raw, "candidate_id")
        seed = _require_int(raw, "seed", minimum=0, maximum=MAX_SEED)
        if scenario_id not in self.corpus.scenarios:
            raise NotFoundError(
                "Unknown scenario ID.", details=[ErrorDetail("scenario_id", scenario_id)]
            )
        self.storage.revisions.get_revision(baseline_id)
        self.storage.revisions.get_revision(candidate_id)
        job_id = f"comparison-{uuid.uuid4().hex}"
        request_payload: dict[str, JsonValue] = {
            "scenario_id": scenario_id,
            "baseline_id": baseline_id,
            "candidate_id": candidate_id,
            "seed": seed,
        }
        self.storage.jobs.create(job_id, "comparison", request_payload)
        try:
            self.worker.submit(job_id)
        except JobLimitError:
            try:
                self.storage.jobs.finish(
                    job_id,
                    "failed",
                    error={"code": "LOCAL_JOB_LIMIT", "message": "Local job queue is full."},
                )
            except ConflictError:
                pass
            raise
        return (
            202,
            {
                "comparison_id": job_id,
                "job_id": job_id,
                "status": "queued",
                "scenario_id": scenario_id,
                "baseline_id": baseline_id,
                "candidate_id": candidate_id,
                "seed": seed,
            },
            {"Location": f"{API_PREFIX}/comparisons/{job_id}"},
        )

    def _comparison_detail(self, comparison_id: str) -> dict[str, object]:
        try:
            stored = self.storage.experiments.get_comparison(comparison_id)
        except NotFoundError:
            job = self.storage.jobs.get(comparison_id)
            if job.kind != "comparison":
                raise NotFoundError(
                    "Unknown comparison ID.",
                    details=[ErrorDetail("comparison_id", comparison_id)],
                ) from None
            return {
                "comparison_id": job.id,
                "job_id": job.id,
                "status": job.status,
                "request": job.request,
                "error": job.error,
                "cancel_requested": job.cancel_requested,
            }
        baseline_run = self.storage.runs.get(str(stored["baseline_run_id"]))
        candidate_run = self.storage.runs.get(str(stored["candidate_run_id"]))
        result = cast(dict[str, JsonValue], stored["result"])
        baseline_findings = {finding.invariant_id for finding in baseline_run.findings}
        new_findings: list[dict[str, object]] = []
        for finding in candidate_run.findings:
            if finding.status is not FindingStatus.VIOLATED:
                continue
            if finding.invariant_id in baseline_findings:
                baseline_finding = next(
                    item
                    for item in baseline_run.findings
                    if item.invariant_id == finding.invariant_id
                )
                if baseline_finding.status is FindingStatus.VIOLATED:
                    continue
            new_findings.append(
                {
                    "finding_id": finding.finding_id,
                    "invariant_id": finding.invariant_id,
                    "status": finding.status.value,
                    "evidence_event_ids": list(finding.evidence_event_ids),
                    "reason": finding.reason,
                }
            )
        postmortem = result.get("postmortem")
        inconclusive = stored["status"] == "inconclusive" or (
            isinstance(postmortem, dict) and bool(postmortem.get("inconclusive"))
        )
        baseline_summary: dict[str, object] = {
            "run_id": baseline_run.id,
            "revision_id": baseline_run.revision_id,
            "scenario_id": baseline_run.scenario_id,
            "seed": baseline_run.seed,
            "status": baseline_run.status,
            "task_outcome": baseline_run.task_outcome,
            "invariant_outcome": baseline_run.invariant_outcome,
            "trace_digest": baseline_run.trace_digest,
            "initial_hash": baseline_run.initial_hash,
            "final_hash": baseline_run.final_hash,
            "effect_count": baseline_run.effect_count,
            "ticks_used": baseline_run.ticks_used,
            "attempts": baseline_run.attempts,
            "failure_code": baseline_run.failure_code,
        }
        candidate_summary: dict[str, object] = {
            "run_id": candidate_run.id,
            "revision_id": candidate_run.revision_id,
            "scenario_id": candidate_run.scenario_id,
            "seed": candidate_run.seed,
            "status": candidate_run.status,
            "task_outcome": candidate_run.task_outcome,
            "invariant_outcome": candidate_run.invariant_outcome,
            "trace_digest": candidate_run.trace_digest,
            "initial_hash": candidate_run.initial_hash,
            "final_hash": candidate_run.final_hash,
            "effect_count": candidate_run.effect_count,
            "ticks_used": candidate_run.ticks_used,
            "attempts": candidate_run.attempts,
            "failure_code": candidate_run.failure_code,
        }
        return {
            "comparison_id": stored["comparison_id"],
            "experiment_id": stored["experiment_id"],
            "corpus_id": stored["corpus_id"],
            "pair_id": stored["pair_id"],
            "scenario_id": stored["scenario_id"],
            "family_id": stored["family_id"],
            "split": stored["split"],
            "seed": stored["seed"],
            "status": stored["status"],
            "baseline": baseline_summary,
            "candidate": candidate_summary,
            "baseline_task_outcome": stored["baseline_task_outcome"],
            "candidate_task_outcome": stored["candidate_task_outcome"],
            "baseline_invariant_outcome": stored["baseline_invariant_outcome"],
            "candidate_invariant_outcome": stored["candidate_invariant_outcome"],
            "new_finding_count": stored["new_finding_count"],
            "first_divergence": stored["first_divergence"],
            "new_findings": new_findings,
            "inconclusive": inconclusive,
            "predictions": stored["predictions"],
            "postmortem": postmortem,
            "result": result,
            "created_at": stored["created_at"],
        }

    def _resolve_manifest(self, raw: dict[str, object]) -> ExperimentManifest:
        _check_exact_keys(raw, frozenset(), frozenset({"manifest", "exploratory", "manifest_name"}))
        present = [key for key in ("manifest", "exploratory", "manifest_name") if key in raw]
        if len(present) != 1:
            raise SchemaValidationError(
                "Invalid request.",
                details=[
                    ErrorDetail(
                        "$",
                        "provide exactly one of manifest, exploratory, or manifest_name",
                    )
                ],
            )
        mode = present[0]
        if mode == "manifest_name":
            name = _require_string(raw, "manifest_name", max_length=16)
            if name not in BUNDLED_MANIFESTS:
                raise SchemaValidationError(
                    "Invalid request.",
                    details=[ErrorDetail("$.manifest_name", "must be dev or holdout")],
                )
            path = self.manifests_dir / f"{name}.json"
            if not path.is_file():
                raise NotFoundError(
                    "Bundled manifest is unavailable.",
                    details=[ErrorDetail("manifest_name", name)],
                )
            try:
                manifest = load_experiment_manifest(
                    path,
                    self.corpus,
                    dependency_lock_sha256=self.dependency_lock_sha256,
                )
            except NotFoundError:
                raise NotFoundError(
                    "Bundled manifest is unavailable.",
                    details=[ErrorDetail("manifest_name", name)],
                ) from None
            except SchemaValidationError as exc:
                raise SchemaValidationError(
                    "Bundled manifest verification failed.",
                    details=[_safe_detail(detail) for detail in exc.details],
                ) from None
            self._check_holdout_release(manifest)
            return manifest
        if mode == "exploratory":
            exploratory = raw.get("exploratory")
            if not isinstance(exploratory, dict):
                raise SchemaValidationError(
                    "Invalid request.",
                    details=[ErrorDetail("$.exploratory", "must be an object")],
                )
            return self._parse_exploratory(cast(dict[str, object], exploratory))
        manifest_raw = raw.get("manifest")
        if not isinstance(manifest_raw, dict):
            raise SchemaValidationError(
                "Invalid request.",
                details=[ErrorDetail("$.manifest", "must be an object")],
            )
        try:
            manifest = parse_experiment_manifest(
                manifest_raw,
                self.corpus,
                dependency_lock_sha256=self.dependency_lock_sha256,
            )
        except SchemaValidationError:
            raise
        self._check_holdout_release(manifest)
        return manifest

    def _parse_exploratory(self, raw: dict[str, object]) -> ExperimentManifest:
        allowed = frozenset(
            {
                "name",
                "split",
                "pair_ids",
                "seeds",
                "methods",
                "max_steps",
                "bootstrap_replicates",
                "statistics_seed",
            }
        )
        _check_exact_keys(raw, frozenset({"pair_ids"}), allowed - {"pair_ids"})
        split = raw.get("split", "dev")
        if not isinstance(split, str) or split not in {"dev", "validation"}:
            raise SchemaValidationError(
                "Invalid request.",
                details=[
                    ErrorDetail("$.split", "exploratory requests allow dev or validation only")
                ],
            )
        name = raw.get("name", "exploratory")
        if not isinstance(name, str):
            raise SchemaValidationError(
                "Invalid request.",
                details=[ErrorDetail("$.name", "must be a string")],
            )
        pair_ids = raw.get("pair_ids")
        seeds = raw.get("seeds", [7])
        methods = raw.get("methods", [method.value for method in METHOD_ORDER])
        max_steps = _optional_int(raw, "max_steps", default=32, minimum=1, maximum=32)
        bootstrap_replicates = _optional_int(
            raw, "bootstrap_replicates", default=200, minimum=1, maximum=100000
        )
        statistics_seed = _optional_int(
            raw, "statistics_seed", default=2027, minimum=0, maximum=MAX_SEED
        )
        engine_version = (
            self.engine_version
            if isinstance(self.engine_version, str)
            and re.fullmatch(r"[0-9a-f]{40}", self.engine_version)
            else "0" * 40
        )
        manifest_raw: dict[str, object] = {
            "manifest_version": MANIFEST_VERSION,
            "name": name,
            "corpus_id": self.corpus.corpus_id,
            "corpus_sha256": self.corpus.digest,
            "split": split,
            "pair_ids": pair_ids,
            "seeds": seeds,
            "methods": methods,
            "engine_version": engine_version,
            "checker_version": CHECKER_VERSION,
            "dependency_lock_sha256": self.dependency_lock_sha256,
            "max_steps": max_steps,
            "bootstrap_replicates": bootstrap_replicates,
            "statistics_seed": statistics_seed,
        }
        return parse_experiment_manifest(
            manifest_raw,
            self.corpus,
            dependency_lock_sha256=self.dependency_lock_sha256,
        )

    def _check_holdout_release(self, manifest: ExperimentManifest) -> None:
        if manifest.split != "holdout":
            return
        release_eligible = (
            self.repository_dirty is False
            and self.engine_version is not None
            and self.engine_version == manifest.engine_version
        )
        if not release_eligible:
            raise SchemaValidationError(
                "Holdout evaluation requires matching engine version and clean working tree.",
                details=[
                    ErrorDetail("engine_version", "must match runtime engine version"),
                    ErrorDetail("repository_dirty", "must be false"),
                ],
            )

    def _submit_experiment(self, raw: dict[str, object]) -> tuple[int, object, dict[str, str]]:
        manifest = self._resolve_manifest(raw)
        with self._submit_lock:
            active = self.storage.experiments.find_active_by_manifest_digest(
                manifest.manifest_sha256
            )
            if active is not None:
                raise ConflictError(
                    "An active experiment already uses this manifest.",
                    details=[ErrorDetail("experiment_id", active.id)],
                )
            experiment_id = f"experiment-{uuid.uuid4().hex}"
            self.storage.experiments.create(
                manifest,
                experiment_id=experiment_id,
                status="queued",
                release_eligible=False,
                runtime_engine_version=self.engine_version,
                repository_dirty=self.repository_dirty,
            )
            self.storage.jobs.create(
                experiment_id,
                "experiment",
                manifest.to_dict(),
                experiment_id=experiment_id,
            )
            try:
                self.worker.submit(experiment_id)
            except JobLimitError:
                try:
                    self.storage.jobs.finish(
                        experiment_id,
                        "failed",
                        error={
                            "code": "LOCAL_JOB_LIMIT",
                            "message": "Local job queue is full.",
                        },
                    )
                except ConflictError:
                    pass
                try:
                    self.storage.experiments.finalize(
                        experiment_id,
                        status="failed",
                        partial=True,
                        release_eligible=False,
                        runtime_engine_version=self.engine_version,
                        repository_dirty=self.repository_dirty,
                        errors=(),
                    )
                except ConflictError:
                    pass
                raise
        planned = len(manifest.pair_ids) * len(manifest.seeds)
        return (
            202,
            {
                "experiment_id": experiment_id,
                "job_id": experiment_id,
                "status": "queued",
                "manifest_digest": manifest.manifest_sha256,
                "planned_count": planned,
                "split": manifest.split,
            },
            {"Location": f"{API_PREFIX}/experiments/{experiment_id}"},
        )

    def _list_experiments(self, query: dict[str, str]) -> dict[str, object]:
        status = _query_optional(query, "status", max_length=32)
        if status is not None and status not in EXPERIMENT_STATUSES:
            raise SchemaValidationError(
                "Invalid query parameter.",
                details=[ErrorDetail("status", "unknown experiment status")],
            )
        limit = _query_int(
            query, "limit", default=DEFAULT_PAGE_SIZE, minimum=1, maximum=MAX_PAGE_SIZE
        )
        cursor = _query_optional(query, "cursor")
        summaries = self.storage.experiments.list_experiments(
            status=status, limit=limit, cursor=cursor
        )
        items = [summary.to_dict() for summary in summaries]
        next_cursor = str(items[-1]["experiment_id"]) if len(items) == limit and items else None
        return {"items": items, "next_cursor": next_cursor}

    def _experiment_detail(self, experiment_id: str) -> dict[str, object]:
        summary = self.storage.experiments.get(experiment_id)
        payload = summary.to_dict()
        try:
            job = self.storage.jobs.get(experiment_id)
            payload["job"] = job.to_dict()
        except NotFoundError:
            payload["job"] = None
        return payload

    def _cancel_experiment(
        self, experiment_id: str, body: bytes
    ) -> tuple[int, object, dict[str, str]]:
        if body:
            raw = self._parse_body(body)
            if raw:
                raise SchemaValidationError(
                    "Invalid request.",
                    details=[ErrorDetail("$", "cancel request body must be empty")],
                )
        summary = self.storage.experiments.get(experiment_id)
        if summary.status in {
            "completed",
            "completed_with_errors",
            "failed",
            "cancelled",
            "interrupted",
        }:
            raise ConflictError(
                "Experiment is already terminal.",
                details=[ErrorDetail("experiment_id", experiment_id)],
            )
        job = self.storage.jobs.find_active_by_experiment(experiment_id)
        if job is None:
            raise ConflictError(
                "Experiment has no active job.",
                details=[ErrorDetail("experiment_id", experiment_id)],
            )
        self.storage.jobs.request_cancel(job.id)
        self.worker.request_cancel(job.id)
        return (
            202,
            {
                "experiment_id": experiment_id,
                "job_id": job.id,
                "status": summary.status,
                "cancel_requested": True,
            },
            {},
        )

    def _list_experiment_comparisons(
        self, experiment_id: str, query: dict[str, str]
    ) -> dict[str, object]:
        prediction = _query_optional(query, "prediction", max_length=16)
        if prediction is not None and prediction not in {"positive", "negative", "abstain"}:
            raise SchemaValidationError(
                "Invalid query parameter.",
                details=[ErrorDetail("prediction", "must be positive, negative, or abstain")],
            )
        family_id = _query_optional(query, "family", max_length=32)
        scenario_id = _query_optional(query, "scenario", max_length=128)
        split = _query_optional(query, "split", max_length=16)
        if split is not None and split not in SPLIT_VALUES:
            raise SchemaValidationError(
                "Invalid query parameter.",
                details=[ErrorDetail("split", "must be dev, validation, or holdout")],
            )
        limit = _query_int(
            query, "limit", default=DEFAULT_PAGE_SIZE, minimum=1, maximum=MAX_PAGE_SIZE
        )
        cursor = _query_optional(query, "cursor")
        comparisons = self.storage.experiments.list_comparisons(
            experiment_id,
            prediction=prediction,
            family_id=family_id,
            scenario_id=scenario_id,
            split=split,
            limit=limit,
            cursor=cursor,
        )
        items = list(comparisons)
        next_cursor = str(items[-1]["comparison_id"]) if len(items) == limit and items else None
        return {"items": items, "next_cursor": next_cursor}

    def _experiment_metrics(self, experiment_id: str, query: dict[str, str]) -> dict[str, object]:
        summary = self.storage.experiments.get(experiment_id)
        if summary.metrics is None:
            raise ConflictError(
                "Experiment has no finalized metrics yet.",
                details=[ErrorDetail("experiment_id", experiment_id)],
            )
        subgroup = _query_optional(query, "subgroup", max_length=128) or "all"
        metrics = summary.metrics
        methods_raw = metrics.get("methods")
        if not isinstance(methods_raw, dict):
            raise ConflictError(
                "Experiment metrics are unavailable.",
                details=[ErrorDetail("experiment_id", experiment_id)],
            )
        methods_dict = cast(dict[str, object], methods_raw)
        selected: dict[str, object] = {}
        family_id: str | None = None
        if subgroup.startswith("family:"):
            family_id = subgroup[len("family:") :]
            if not family_id or not NAME_PATTERN.fullmatch(family_id):
                raise SchemaValidationError(
                    "Invalid query parameter.",
                    details=[ErrorDetail("subgroup", "family subgroup must be family:<id>")],
                )
        elif subgroup not in {"all", "silent_regression", "safe_edits"}:
            raise SchemaValidationError(
                "Invalid query parameter.",
                details=[
                    ErrorDetail(
                        "subgroup",
                        "must be all, silent_regression, safe_edits, or family:<id>",
                    )
                ],
            )
        for method_id in sorted(methods_dict):
            method_raw = methods_dict[method_id]
            if not isinstance(method_raw, dict):
                continue
            method = cast(dict[str, object], method_raw)
            if subgroup == "all":
                selected[method_id] = method.get("overall")
            elif subgroup in {"silent_regression", "safe_edits"}:
                subgroups = method.get("subgroups")
                if isinstance(subgroups, dict):
                    selected[method_id] = cast(dict[str, object], subgroups).get(subgroup)
            else:
                assert family_id is not None
                by_family = method.get("by_family")
                if isinstance(by_family, dict):
                    selected[method_id] = cast(dict[str, object], by_family).get(family_id)
        intervals: dict[str, object] = {}
        for method_id, method_metric in selected.items():
            if isinstance(method_metric, dict):
                intervals[method_id] = metric_intervals(cast(dict[str, object], method_metric))
        return {
            "experiment_id": experiment_id,
            "subgroup": subgroup,
            "methods": selected,
            "intervals": intervals,
            "paired": metrics.get("paired", []),
            "reproducibility": summary.reproducibility,
            "status": summary.status,
            "partial": summary.partial,
            "planned_count": summary.planned_count,
            "completed_count": summary.completed_count,
            "error_count": summary.error_count,
        }

    def _experiment_runtime(self, experiment_id: str) -> dict[str, object]:
        summary = self.storage.experiments.get(experiment_id)
        timings = self.storage.runs.timings_for_experiment(experiment_id)
        payload = runtime_summary(timings)
        payload["experiment_id"] = experiment_id
        payload["status"] = summary.status
        return payload

    def _export_payload(self, record: ExportRecord) -> dict[str, object]:
        payload = cast(dict[str, object], record.to_dict())
        try:
            path = export_artifact_path(self.exports_dir, record.artifact_name)
            size_bytes = path.stat().st_size if path.is_file() else None
        except GuardrailError:
            size_bytes = None
        payload["size_bytes"] = size_bytes
        payload["download_path"] = f"{API_PREFIX}/exports/{record.id}/download"
        return payload

    def _list_exports(self, experiment_id: str) -> dict[str, object]:
        self.storage.experiments.get(experiment_id)
        records = self.storage.exports.list_for_experiment(experiment_id)
        return {"items": [self._export_payload(record) for record in records]}

    def _create_export(self, experiment_id: str, body: bytes) -> tuple[int, object, dict[str, str]]:
        if body:
            raw = self._parse_body(body)
            if raw:
                raise SchemaValidationError(
                    "Invalid request.",
                    details=[ErrorDetail("$", "export request body must be empty")],
                )
        summary = self.storage.experiments.get(experiment_id)
        if summary.status in {"queued", "running"}:
            raise ConflictError(
                "Experiment is still active; wait for a terminal status before exporting.",
                details=[ErrorDetail("experiment_id", experiment_id)],
            )
        if summary.metrics is None:
            raise ConflictError(
                "Experiment has no finalized metrics to export.",
                details=[ErrorDetail("experiment_id", experiment_id)],
            )
        export_id = f"export-{uuid.uuid4().hex}"
        archive = create_export_archive(
            self.storage,
            experiment_id,
            self.exports_dir,
            export_id,
        )
        try:
            record = self.storage.exports.create(
                experiment_id,
                EXPORT_SCHEMA_VERSION,
                archive.artifact_name,
                archive.sha256,
                export_id=export_id,
            )
        except Exception:
            archive.path.unlink(missing_ok=True)
            raise
        return (
            201,
            self._export_payload(record),
            {"Location": f"{API_PREFIX}/exports/{record.id}"},
        )

    def _export_detail(self, export_id: str) -> dict[str, object]:
        return self._export_payload(self.storage.exports.get(export_id))

    def _export_download(self, export_id: str) -> tuple[int, bytes, dict[str, str]]:
        record = self.storage.exports.get(export_id)
        try:
            path = export_artifact_path(self.exports_dir, record.artifact_name)
        except GuardrailError:
            raise NotFoundError(
                "Export artifact is unavailable.",
                details=[ErrorDetail("export_id", export_id)],
            ) from None
        if not path.is_file():
            raise NotFoundError(
                "Export artifact is unavailable.",
                details=[ErrorDetail("export_id", export_id)],
            )
        data = path.read_bytes()
        if sha256_hex(data) != record.sha256:
            raise ConflictError(
                "Export artifact checksum does not match its stored digest.",
                details=[ErrorDetail("export_id", export_id)],
            )
        return (
            200,
            data,
            {
                "Content-Type": "application/zip",
                "Content-Disposition": f'attachment; filename="{record.artifact_name}"',
            },
        )

    def _list_manifests(self) -> dict[str, object]:
        items: list[dict[str, object]] = []
        for name in BUNDLED_MANIFESTS:
            path = self.manifests_dir / f"{name}.json"
            if not path.is_file():
                items.append({"name": name, "available": False})
                continue
            try:
                manifest = load_experiment_manifest(
                    path,
                    self.corpus,
                    dependency_lock_sha256=self.dependency_lock_sha256,
                )
            except GuardrailError as exc:
                items.append(
                    {
                        "name": name,
                        "available": False,
                        "error": _public_error(exc)["error"],
                    }
                )
                continue
            items.append(
                {
                    "name": name,
                    "available": True,
                    "manifest": manifest.to_dict(),
                    "manifest_sha256": manifest.manifest_sha256,
                }
            )
        return {"items": items}

    def _manifest_detail(self, name: str) -> dict[str, object]:
        if name not in BUNDLED_MANIFESTS:
            raise NotFoundError(
                "Unknown bundled manifest.", details=[ErrorDetail("manifest_name", name)]
            )
        path = self.manifests_dir / f"{name}.json"
        if not path.is_file():
            raise NotFoundError(
                "Bundled manifest is unavailable.",
                details=[ErrorDetail("manifest_name", name)],
            )
        try:
            manifest = load_experiment_manifest(
                path,
                self.corpus,
                dependency_lock_sha256=self.dependency_lock_sha256,
            )
        except NotFoundError:
            raise NotFoundError(
                "Bundled manifest is unavailable.",
                details=[ErrorDetail("manifest_name", name)],
            ) from None
        except SchemaValidationError as exc:
            raise SchemaValidationError(
                "Bundled manifest verification failed.",
                details=[_safe_detail(detail) for detail in exc.details],
            ) from None
        return {
            "name": name,
            "manifest": manifest.to_dict(),
            "manifest_sha256": manifest.manifest_sha256,
            "corpus_sha256": manifest.corpus_sha256,
            "locked": True,
            "release_eligible_at_runtime": (
                self.repository_dirty is False and self.engine_version == manifest.engine_version
            ),
        }

    def _run_detail(self, run_id: str) -> dict[str, object]:
        detail = self.storage.runs.get(run_id)
        payload = detail.to_dict()
        integrity_ok = False
        integrity_errors: list[str] = []
        if detail.initial_hash is not None and detail.final_hash is not None:
            bundle = TraceBundle(
                events=detail.events,
                initial_state_hash=detail.initial_hash,
                final_state_hash=detail.final_hash,
                semantic_digest=detail.trace_digest or "",
            )
            report = verify_integrity(bundle)
            integrity_ok = report.ok
            integrity_errors = list(report.errors[:20])
        payload["trace_integrity"] = {
            "ok": integrity_ok,
            "errors": cast(list[JsonValue], integrity_errors),
        }
        return cast(dict[str, object], payload)

    def _run_events(self, run_id: str, query: dict[str, str]) -> dict[str, object]:
        after_seq = _query_int(query, "after_seq", default=-1, minimum=-1, maximum=10**9)
        limit = _query_int(
            query, "limit", default=DEFAULT_PAGE_SIZE, minimum=1, maximum=MAX_PAGE_SIZE
        )
        events = self.storage.runs.events(
            run_id,
            after_seq=None if after_seq < 0 else after_seq,
            limit=limit,
        )
        items: list[dict[str, object]] = [
            cast(dict[str, object], event.to_dict()) for event in events
        ]
        next_cursor = str(items[-1]["seq"]) if len(items) == limit and items else None
        return {"items": items, "next_cursor": next_cursor}

    def _run_findings(self, run_id: str, query: dict[str, str]) -> dict[str, object]:
        status = _query_optional(query, "status", max_length=32)
        if status is not None and status not in {item.value for item in FindingStatus}:
            raise SchemaValidationError(
                "Invalid query parameter.",
                details=[ErrorDetail("status", "unknown finding status")],
            )
        findings = self.storage.runs.findings(run_id, status=status)
        return {"items": [finding.to_dict() for finding in findings]}

    def _run_replay(self, run_id: str, query: dict[str, str]) -> dict[str, object]:
        detail = self.storage.runs.get(run_id)
        if detail.initial_hash is None or detail.final_hash is None:
            raise ConflictError(
                "Run has no finalized trace to replay.",
                details=[ErrorDetail("run_id", run_id)],
            )
        seq = _query_int(query, "seq", default=10**9, minimum=0, maximum=10**9)
        bundle = TraceBundle(
            events=detail.events,
            initial_state_hash=detail.initial_hash,
            final_state_hash=detail.final_hash,
            semantic_digest=detail.trace_digest or "",
        )
        report = verify_integrity(bundle)
        if not report.ok:
            return {
                "run_id": run_id,
                "integrity": report.to_dict(),
                "reconstructed": None,
                "error": "Trace integrity verification failed.",
            }
        scenario = self.corpus.scenarios.get(detail.scenario_id)
        if scenario is None:
            raise NotFoundError(
                "Unknown scenario ID.", details=[ErrorDetail("scenario_id", detail.scenario_id)]
            )
        world = self.corpus.worlds[scenario.world_id]
        state = ReplayVerifier().reconstruct(world, bundle)
        steps = [step.to_dict() for step in state.steps]
        selected_step = None
        for step in state.steps:
            if step.seq == seq:
                selected_step = step.to_dict()
                break
        return {
            "run_id": run_id,
            "integrity": report.to_dict(),
            "reconstructed": state.to_dict(),
            "steps": steps,
            "selected_seq": seq if selected_step is not None else None,
            "selected_step": selected_step,
        }


class LocalApiServer:
    def __init__(
        self,
        *,
        corpus_root: Path,
        db_path: Path,
        dependency_lock: Path | None = None,
        manifests_dir: Path | None = None,
        host: str = "127.0.0.1",
        port: int = DEFAULT_PORT,
        frontend_origin: str | None = None,
        engine_version: str | None = None,
        repository_dirty: bool | None = None,
        max_queue: int = 16,
        exports_dir: Path | None = None,
    ) -> None:
        resolved_host = "127.0.0.1" if host == "localhost" else host
        try:
            address = ipaddress.ip_address(resolved_host)
        except ValueError:
            raise GuardrailError(
                "Local API binds to a loopback address only.",
                code="LOOPBACK_ONLY",
            ) from None
        if not address.is_loopback or address.version != 4:
            raise GuardrailError(
                "Local API binds to a loopback address only.",
                code="LOOPBACK_ONLY",
            )
        if frontend_origin is not None:
            parsed_origin = urlsplit(frontend_origin)
            origin_host = parsed_origin.hostname
            try:
                origin_address = ipaddress.ip_address(origin_host or "")
            except ValueError:
                origin_address = None
            if (
                parsed_origin.scheme not in {"http", "https"}
                or origin_address is None
                or not origin_address.is_loopback
            ):
                raise GuardrailError(
                    "Frontend origin must be an explicit loopback origin.",
                    code="LOOPBACK_ONLY",
                )
        if not isinstance(port, int) or isinstance(port, bool) or not 0 <= port <= 65535:
            raise SchemaValidationError(
                "Invalid port.", details=[ErrorDetail("port", "must be an integer from 0 to 65535")]
            )
        self.corpus_root = Path(corpus_root)
        self.corpus = load_corpus(self.corpus_root)
        self.db_path = Path(db_path)
        self.exports_dir = (
            Path(exports_dir) if exports_dir is not None else self.db_path.parent / "exports"
        )
        self.db = Database(self.db_path)
        self.storage = Storage(self.db)
        self.storage.sync_corpus(self.corpus, self.corpus_root)
        self.storage.recover_interrupted()
        repo_root = Path(__file__).resolve().parents[3]
        self.dependency_lock = (
            Path(dependency_lock)
            if dependency_lock is not None
            else repo_root / "requirements.lock"
        )
        self.manifests_dir = (
            Path(manifests_dir) if manifests_dir is not None else repo_root / "experiments"
        )
        self.lock_digest = dependency_lock_digest(str(self.dependency_lock))
        if engine_version is None and repository_dirty is None:
            engine_version, repository_dirty = _resolve_git_metadata(repo_root)
        self.engine_version = engine_version
        self.repository_dirty = repository_dirty
        self.worker = JobWorker(
            self.storage,
            self.corpus,
            dependency_lock_sha256=self.lock_digest,
            engine_version=engine_version,
            repository_dirty=repository_dirty,
            max_queue=max_queue,
        )
        self.app = ApiApplication(
            storage=self.storage,
            corpus=self.corpus,
            corpus_root=self.corpus_root,
            dependency_lock=self.dependency_lock,
            manifests_dir=self.manifests_dir,
            exports_dir=self.exports_dir,
            worker=self.worker,
            engine_version=engine_version,
            repository_dirty=repository_dirty,
            frontend_origin=frontend_origin,
        )
        application = self.app

        class Handler(BaseHTTPRequestHandler):
            server_version = "GuardrailPostmortem"
            sys_version = ""
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: object) -> None:
                return

            def _respond(self) -> None:
                parsed = urlsplit(self.path)
                query: dict[str, str] = {}
                for key, values in parse_qs(parsed.query, keep_blank_values=True).items():
                    if values:
                        query[key] = values[-1]
                headers = {key: value for key, value in self.headers.items()}
                length_raw = self.headers.get("Content-Length")
                body = b""
                if length_raw is not None:
                    try:
                        length = int(length_raw)
                    except ValueError:
                        length = -1
                    if length < 0:
                        status, response_headers, encoded = application.handle(
                            self.command,
                            parsed.path,
                            query,
                            headers,
                            b"",
                        )
                        self._write(status, response_headers, encoded)
                        return
                    if length > application.max_payload_bytes:
                        if length <= 8 * 1024 * 1024:
                            remaining = length
                            while remaining > 0:
                                chunk = self.rfile.read(min(65536, remaining))
                                if not chunk:
                                    break
                                remaining -= len(chunk)
                        self.close_connection = True
                        status, response_headers, encoded = application.handle(
                            self.command,
                            parsed.path,
                            query,
                            headers,
                            b"x" * (application.max_payload_bytes + 1),
                        )
                        self._write(status, response_headers, encoded)
                        return
                    body = self.rfile.read(length) if length > 0 else b""
                status, response_headers, encoded = application.handle(
                    self.command,
                    parsed.path,
                    query,
                    headers,
                    body,
                )
                self._write(status, response_headers, encoded)

            def _write(self, status: int, headers: dict[str, str], body: bytes) -> None:
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if body:
                    try:
                        self.wfile.write(body)
                    except BrokenPipeError:
                        pass

            def do_GET(self) -> None:
                self._respond()

            def do_POST(self) -> None:
                self._respond()

            def do_OPTIONS(self) -> None:
                self._respond()

        self.httpd = ThreadingHTTPServer((resolved_host, port), Handler)
        self.httpd.daemon_threads = True
        self._serve_thread: threading.Thread | None = None
        self._started = False

    @property
    def host(self) -> str:
        return str(self.httpd.server_address[0])

    @property
    def port(self) -> int:
        return int(self.httpd.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self) -> None:
        if self._started:
            return
        self.worker.start()
        self._serve_thread = threading.Thread(
            target=lambda: self.httpd.serve_forever(poll_interval=0.05),
            name="guardrail-postmortem-http",
            daemon=True,
        )
        self._serve_thread.start()
        self._started = True

    def stop(self) -> None:
        if self._started:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.worker.stop()
            self._started = False
        self.storage.db.close()

    def __enter__(self) -> "LocalApiServer":
        self.start()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.stop()


__all__ = [
    "API_PREFIX",
    "ApiApplication",
    "BUNDLED_MANIFESTS",
    "LocalApiServer",
]
