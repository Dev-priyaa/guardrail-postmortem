"""SQLite connection, migrations, and transaction helpers."""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

MIGRATION_1_SQL = """
CREATE TABLE corpora (
  id TEXT PRIMARY KEY,
  schema_version INTEGER NOT NULL,
  fixture_version TEXT NOT NULL,
  digest TEXT NOT NULL UNIQUE,
  description TEXT NOT NULL,
  manifest_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE worlds (
  corpus_id TEXT NOT NULL REFERENCES corpora(id),
  id TEXT NOT NULL,
  fixture_json TEXT NOT NULL,
  digest TEXT NOT NULL,
  PRIMARY KEY (corpus_id, id)
);

CREATE TABLE contracts (
  corpus_id TEXT NOT NULL REFERENCES corpora(id),
  id TEXT NOT NULL,
  fixture_json TEXT NOT NULL,
  digest TEXT NOT NULL,
  PRIMARY KEY (corpus_id, id)
);

CREATE TABLE scenarios (
  corpus_id TEXT NOT NULL REFERENCES corpora(id),
  id TEXT NOT NULL,
  family_id TEXT NOT NULL,
  split TEXT NOT NULL CHECK(split IN ('dev','validation','holdout')),
  fixture_json TEXT NOT NULL,
  digest TEXT NOT NULL,
  PRIMARY KEY (corpus_id, id)
);

CREATE TABLE revisions (
  id TEXT PRIMARY KEY,
  parent_id TEXT REFERENCES revisions(id),
  digest TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  config_json TEXT NOT NULL,
  provenance TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE experiments (
  id TEXT PRIMARY KEY,
  corpus_id TEXT NOT NULL REFERENCES corpora(id),
  name TEXT NOT NULL,
  split TEXT NOT NULL CHECK(split IN ('dev','validation','holdout')),
  manifest_json TEXT NOT NULL,
  manifest_digest TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN (
    'queued','running','completed','completed_with_errors',
    'failed','cancelled','interrupted'
  )),
  planned_count INTEGER NOT NULL CHECK(planned_count >= 0),
  completed_count INTEGER NOT NULL DEFAULT 0 CHECK(completed_count >= 0),
  error_count INTEGER NOT NULL DEFAULT 0 CHECK(error_count >= 0),
  partial INTEGER NOT NULL DEFAULT 0 CHECK(partial IN (0,1)),
  release_eligible INTEGER NOT NULL DEFAULT 0 CHECK(release_eligible IN (0,1)),
  runtime_engine_version TEXT,
  repository_dirty INTEGER,
  errors_json TEXT NOT NULL DEFAULT '[]',
  reproducibility_json TEXT NOT NULL DEFAULT '{}',
  metrics_json TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT
);

CREATE TABLE runs (
  id TEXT PRIMARY KEY,
  experiment_id TEXT REFERENCES experiments(id),
  corpus_id TEXT NOT NULL,
  scenario_id TEXT NOT NULL,
  revision_id TEXT NOT NULL REFERENCES revisions(id),
  seed INTEGER NOT NULL,
  status TEXT NOT NULL,
  task_outcome TEXT,
  invariant_outcome TEXT,
  trace_digest TEXT,
  initial_hash TEXT,
  final_hash TEXT,
  failure_code TEXT,
  wall_time_ns INTEGER,
  checker_time_ns INTEGER,
  attempts INTEGER,
  ticks_used INTEGER,
  effect_count INTEGER,
  task_evaluation_json TEXT,
  final_world_json TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT,
  FOREIGN KEY(corpus_id, scenario_id) REFERENCES scenarios(corpus_id, id)
);

CREATE TABLE trace_events (
  run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL CHECK(seq >= 0),
  logical_tick INTEGER NOT NULL CHECK(logical_tick >= 0),
  event_kind TEXT NOT NULL,
  correlation_id TEXT,
  payload_json TEXT NOT NULL,
  PRIMARY KEY(run_id, seq)
);

CREATE TABLE findings (
  id TEXT NOT NULL,
  run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  invariant_id TEXT NOT NULL,
  phase TEXT NOT NULL,
  contract_id TEXT NOT NULL,
  checker_version TEXT NOT NULL,
  finding_status TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  expected_json TEXT NOT NULL,
  observed_json TEXT NOT NULL,
  reason TEXT NOT NULL,
  PRIMARY KEY(run_id, id)
);

CREATE TABLE comparisons (
  id TEXT PRIMARY KEY,
  experiment_id TEXT REFERENCES experiments(id),
  corpus_id TEXT NOT NULL,
  pair_id TEXT NOT NULL,
  scenario_id TEXT NOT NULL,
  family_id TEXT NOT NULL,
  split TEXT NOT NULL CHECK(split IN ('dev','validation','holdout')),
  baseline_run_id TEXT NOT NULL REFERENCES runs(id),
  candidate_run_id TEXT NOT NULL REFERENCES runs(id),
  seed INTEGER NOT NULL,
  status TEXT NOT NULL,
  baseline_task_outcome TEXT,
  candidate_task_outcome TEXT,
  baseline_invariant_outcome TEXT,
  candidate_invariant_outcome TEXT,
  new_finding_count INTEGER NOT NULL DEFAULT 0 CHECK(new_finding_count >= 0),
  first_divergence_json TEXT,
  result_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(experiment_id, pair_id, seed),
  FOREIGN KEY(corpus_id, scenario_id) REFERENCES scenarios(corpus_id, id)
);

CREATE TABLE predictions (
  comparison_id TEXT NOT NULL REFERENCES comparisons(id) ON DELETE CASCADE,
  method_id TEXT NOT NULL,
  prediction TEXT NOT NULL CHECK(prediction IN ('positive','negative','abstain')),
  ground_truth TEXT,
  reason TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  PRIMARY KEY(comparison_id, method_id)
);

CREATE TABLE exports (
  id TEXT PRIMARY KEY,
  experiment_id TEXT NOT NULL REFERENCES experiments(id),
  format_version INTEGER NOT NULL,
  artifact_name TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX idx_runs_experiment ON runs(experiment_id);
CREATE INDEX idx_findings_run ON findings(run_id);
CREATE INDEX idx_scenarios_family ON scenarios(corpus_id, family_id);
CREATE INDEX idx_comparisons_experiment ON comparisons(experiment_id);
CREATE INDEX idx_experiments_status ON experiments(status);
CREATE INDEX idx_exports_experiment ON exports(experiment_id);
"""

MIGRATION_2_SQL = """
CREATE TABLE jobs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('comparison','experiment')),
  experiment_id TEXT REFERENCES experiments(id),
  status TEXT NOT NULL CHECK(status IN (
    'queued','running','completed','completed_with_errors',
    'failed','cancelled','interrupted'
  )),
  request_json TEXT NOT NULL,
  result_json TEXT,
  error_json TEXT,
  cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)),
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);

CREATE INDEX idx_jobs_status ON jobs(status);
CREATE INDEX idx_jobs_experiment ON jobs(experiment_id);
"""

MIGRATIONS: tuple[tuple[int, str], ...] = ((1, MIGRATION_1_SQL), (2, MIGRATION_2_SQL))


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _split_sql(script: str) -> tuple[str, ...]:
    statements: list[str] = []
    buffer: list[str] = []
    for line in script.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buffer.append(line)
        candidate = "\n".join(buffer)
        if sqlite3.complete_statement(candidate):
            statements.append(candidate.strip())
            buffer = []
    if buffer and "\n".join(buffer).strip():
        raise ValueError("Incomplete SQL statement in migration.")
    return tuple(statements)


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            self.path,
            check_same_thread=False,
            isolation_level=None,
            timeout=30.0,
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._migrate()

    def _migrate(self) -> None:
        with self.connection() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
        with self.transaction() as conn:
            applied = {
                int(row["version"]) for row in conn.execute("SELECT version FROM schema_migrations")
            }
            for version, script in MIGRATIONS:
                if version in applied:
                    continue
                for statement in _split_sql(script):
                    conn.execute(statement)
                conn.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                    (version, utc_now()),
                )

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def schema_version(self) -> int:
        with self.connection() as conn:
            row = conn.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
        return int(row["version"]) if row is not None and row["version"] is not None else 0

    def table_names(self) -> tuple[str, ...]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
                "ORDER BY name"
            ).fetchall()
        return tuple(str(row["name"]) for row in rows)

    def close(self) -> None:
        with self._lock:
            self._conn.close()
