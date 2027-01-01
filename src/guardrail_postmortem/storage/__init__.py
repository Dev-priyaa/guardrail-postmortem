"""SQLite persistence for corpora, revisions, runs, findings, and experiments."""

from pathlib import Path

from ..models import Corpus
from .db import MIGRATIONS, Database, utc_now
from .models import (
    ComparisonResult,
    CorpusSummary,
    ExperimentSummary,
    ExportRecord,
    RevisionRecord,
    RunDetail,
    RunMetadata,
    ScenarioDetail,
    ScenarioSummary,
)
from .repositories import (
    CorpusRepository,
    ExperimentRepository,
    ExportRepository,
    RevisionRepository,
    RunRepository,
    validate_revision_config,
)


class Storage:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.corpora = CorpusRepository(db)
        self.revisions = RevisionRepository(db)
        self.runs = RunRepository(db)
        self.experiments = ExperimentRepository(db)
        self.exports = ExportRepository(db)

    def sync_corpus(self, corpus: Corpus, corpus_root: Path) -> None:
        self.corpora.sync_corpus(corpus, corpus_root)
        self.revisions.sync_revisions(corpus)

    def recover_interrupted(self) -> tuple[int, int]:
        return self.experiments.mark_interrupted()


__all__ = [
    "MIGRATIONS",
    "ComparisonResult",
    "CorpusRepository",
    "CorpusSummary",
    "Database",
    "ExperimentRepository",
    "ExperimentSummary",
    "ExportRecord",
    "ExportRepository",
    "RevisionRecord",
    "RevisionRepository",
    "RunDetail",
    "RunMetadata",
    "RunRepository",
    "ScenarioDetail",
    "ScenarioSummary",
    "Storage",
    "utc_now",
    "validate_revision_config",
]
