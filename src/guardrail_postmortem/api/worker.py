"""Bounded single-worker execution for local comparison and experiment jobs."""

import queue
import threading
import time
from typing import cast

from ..canonical import sha256_hex
from ..comparison import compare_runs
from ..errors import (
    ConflictError,
    ErrorDetail,
    GuardrailError,
    JobLimitError,
    NotFoundError,
)
from ..evaluation import (
    ComparisonError,
    MethodId,
    parse_experiment_manifest,
    run_experiment,
)
from ..evaluation.experiments import ComparisonProgress
from ..fixtures import load_corpus
from ..harness import HarnessRunner
from ..invariants import InvariantEngine, invariant_verdict
from ..models import (
    Corpus,
    Finding,
    FindingStatus,
    JsonValue,
    RunResult,
)
from ..reporting import build_postmortem
from ..storage import ComparisonResult, RunMetadata, Storage
from ..trace import TraceBundle

DEFAULT_MAX_QUEUE = 16
SENTINEL = object()


def new_violated_findings(
    candidate_findings: tuple[Finding, ...],
    baseline_findings: tuple[Finding, ...],
) -> tuple[Finding, ...]:
    baseline_violated = {
        finding.invariant_id
        for finding in baseline_findings
        if finding.status is FindingStatus.VIOLATED
    }
    return tuple(
        finding
        for finding in candidate_findings
        if finding.status is FindingStatus.VIOLATED
        and finding.invariant_id not in baseline_violated
    )


def _ground_truth(corpus: Corpus, pair_id: str, seed: int) -> str | None:
    for label in corpus.labels:
        if label.get("pair_id") == pair_id and label.get("seed") == seed:
            value = label.get("ground_truth")
            return str(value) if isinstance(value, str) else None
    return None


class JobWorker:
    def __init__(
        self,
        storage: Storage,
        corpus: Corpus,
        *,
        dependency_lock_sha256: str,
        engine_version: str | None = None,
        repository_dirty: bool | None = None,
        max_queue: int = DEFAULT_MAX_QUEUE,
    ) -> None:
        if max_queue < 1:
            raise ValueError("max_queue must be at least 1")
        self.storage = storage
        self.corpus = corpus
        self.dependency_lock_sha256 = dependency_lock_sha256
        self.engine_version = engine_version
        self.repository_dirty = repository_dirty
        self._queue: queue.Queue[object] = queue.Queue(maxsize=max_queue)
        self._cancel_events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stopped.clear()
            self._thread = threading.Thread(
                target=self._loop,
                name="guardrail-postmortem-worker",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stopped.set()
        with self._lock:
            for event in self._cancel_events.values():
                event.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)

    def submit(self, job_id: str) -> None:
        try:
            self._queue.put_nowait(job_id)
        except queue.Full as exc:
            raise JobLimitError(
                "Local job queue is full. Wait for an active job to finish and retry.",
                details=[ErrorDetail("jobs", "queue capacity exceeded")],
            ) from exc

    def request_cancel(self, job_id: str) -> None:
        with self._lock:
            event = self._cancel_events.setdefault(job_id, threading.Event())
            event.set()

    def _event_for(self, job_id: str) -> threading.Event:
        with self._lock:
            return self._cancel_events.setdefault(job_id, threading.Event())

    def _loop(self) -> None:
        while not self._stopped.is_set():
            try:
                item = self._queue.get(timeout=0.05)
            except queue.Empty:
                continue
            if item is SENTINEL:
                self._queue.task_done()
                break
            assert isinstance(item, str)
            try:
                self._process(item)
            except Exception:
                pass
            finally:
                self._queue.task_done()

    def _process(self, job_id: str) -> None:
        try:
            job = self.storage.jobs.get(job_id)
        except NotFoundError:
            return
        if job.status in {
            "completed",
            "completed_with_errors",
            "failed",
            "cancelled",
            "interrupted",
        }:
            return
        event = self._event_for(job_id)
        if job.cancel_requested:
            event.set()
        if job.status == "queued":
            try:
                self.storage.jobs.set_running(job_id)
            except ConflictError:
                return
        if event.is_set():
            self._finish_cancelled(job.id, job.kind, job.experiment_id)
            return
        if job.kind == "comparison":
            self._run_comparison_job(job.id, job.request, event)
        elif job.kind == "experiment":
            assert job.experiment_id is not None
            self._run_experiment_job(job.id, job.experiment_id, event)
        else:
            self.storage.jobs.finish(
                job.id,
                "failed",
                error={"code": "INVALID_JOB", "message": "Unknown job kind."},
            )

    def _finish_cancelled(self, job_id: str, kind: str, experiment_id: str | None) -> None:
        if kind == "experiment" and experiment_id is not None:
            try:
                self.storage.experiments.finalize(
                    experiment_id,
                    status="cancelled",
                    partial=True,
                    release_eligible=False,
                    runtime_engine_version=self.engine_version,
                    repository_dirty=self.repository_dirty,
                    errors=(),
                    reproducibility={
                        "attempted": 0,
                        "matched": 0,
                        "rate": None,
                        "comparisons": [],
                    },
                )
            except ConflictError:
                pass
            except NotFoundError:
                pass
            self.storage.jobs.finish(
                job_id,
                "cancelled",
                result={"experiment_id": experiment_id, "status": "cancelled"},
            )
            return
        self.storage.jobs.finish(
            job_id,
            "cancelled",
            result={"comparison_id": job_id, "status": "cancelled"},
        )

    def _fail_experiment(self, experiment_id: str, job_id: str, message: str) -> None:
        try:
            self.storage.experiments.finalize(
                experiment_id,
                status="failed",
                partial=True,
                release_eligible=False,
                runtime_engine_version=self.engine_version,
                repository_dirty=self.repository_dirty,
                errors=(
                    ComparisonError(
                        pair_id="*",
                        seed=0,
                        error_code="EXECUTION_FAILED",
                        message=message,
                    ),
                ),
            )
        except (ConflictError, NotFoundError):
            pass
        try:
            self.storage.jobs.finish(
                job_id,
                "failed",
                error={"code": "EXECUTION_FAILED", "message": message},
            )
        except ConflictError:
            pass

    def _run_experiment_job(
        self,
        job_id: str,
        experiment_id: str,
        cancel_event: threading.Event,
    ) -> None:
        try:
            summary = self.storage.experiments.get(experiment_id)
            manifest = parse_experiment_manifest(
                summary.manifest,
                self.corpus,
                dependency_lock_sha256=self.dependency_lock_sha256,
            )
            if manifest.manifest_sha256 != summary.manifest_digest:
                raise ConflictError(
                    "Stored experiment manifest digest does not match its manifest.",
                    details=[ErrorDetail("experiment_id", experiment_id)],
                )
            try:
                self.storage.experiments.set_status(experiment_id, "running")
            except ConflictError:
                pass

            def on_comparison(progress: ComparisonProgress) -> None:
                self._persist_progress(experiment_id, progress)

            def on_error(error: ComparisonError) -> None:
                self.storage.experiments.record_error(experiment_id, error)

            result = run_experiment(
                manifest,
                self.corpus,
                runtime_engine_version=self.engine_version,
                repository_dirty=self.repository_dirty,
                should_cancel=lambda _completed: cancel_event.is_set(),
                on_comparison=on_comparison,
                on_error=on_error,
            )
            self.storage.experiments.finalize(
                experiment_id,
                status=result.status.value,
                partial=result.partial,
                release_eligible=result.release_eligible,
                runtime_engine_version=result.runtime_engine_version,
                repository_dirty=result.repository_dirty,
                errors=result.errors,
                reproducibility=result.reproducibility.to_dict(),
                metrics=result.metrics.to_dict(),
            )
            self.storage.jobs.finish(
                job_id,
                result.status.value,
                result={
                    "experiment_id": experiment_id,
                    "status": result.status.value,
                    "partial": result.partial,
                },
            )
        except Exception as exc:
            message = _safe_worker_message(exc)
            self._fail_experiment(experiment_id, job_id, message)

    def _persist_progress(self, experiment_id: str, progress: ComparisonProgress) -> None:
        baseline_run_id = self.storage.runs.reserve(
            RunMetadata(
                corpus_id=self.corpus.corpus_id,
                scenario_id=progress.scenario_id,
                revision_id=progress.baseline_revision_id,
                seed=progress.seed,
                experiment_id=experiment_id,
            )
        )
        candidate_run_id = self.storage.runs.reserve(
            RunMetadata(
                corpus_id=self.corpus.corpus_id,
                scenario_id=progress.scenario_id,
                revision_id=progress.candidate_revision_id,
                seed=progress.seed,
                experiment_id=experiment_id,
            )
        )
        self.storage.runs.set_status(baseline_run_id, "running")
        self.storage.runs.set_status(candidate_run_id, "running")
        self.storage.runs.finalize(
            baseline_run_id,
            progress.comparison.baseline_run,
            progress.baseline_findings,
            invariant_outcome=invariant_verdict(progress.baseline_findings),
            wall_time_ns=progress.baseline_wall_time_ns,
            checker_time_ns=progress.baseline_checker_time_ns,
        )
        self.storage.runs.finalize(
            candidate_run_id,
            progress.comparison.candidate_run,
            progress.candidate_findings,
            invariant_outcome=invariant_verdict(progress.candidate_findings),
            wall_time_ns=progress.candidate_wall_time_ns,
            checker_time_ns=progress.candidate_checker_time_ns,
        )
        new_findings = new_violated_findings(
            progress.candidate_findings,
            progress.baseline_findings,
        )
        scenario = self.corpus.scenarios[progress.scenario_id]
        baseline_revision = self.storage.revisions.get_revision(
            progress.baseline_revision_id
        ).revision
        candidate_revision = self.storage.revisions.get_revision(
            progress.candidate_revision_id
        ).revision
        postmortem = build_postmortem(
            comparison=progress.comparison,
            contract=self.corpus.contracts[scenario.expected_contract_id],
            baseline_revision=baseline_revision,
            candidate_revision=candidate_revision,
            baseline_trace=TraceBundle.from_run_result(progress.baseline_run),
            candidate_trace=TraceBundle.from_run_result(progress.candidate_run),
            baseline_findings=progress.baseline_findings,
            candidate_findings=progress.candidate_findings,
        )
        result_payload = progress.comparison_record.to_dict()
        result_payload["baseline_run_id"] = baseline_run_id
        result_payload["candidate_run_id"] = candidate_run_id
        result_payload["postmortem"] = postmortem.to_dict()
        result_payload["new_finding_ids"] = [
            cast(JsonValue, finding.finding_id) for finding in new_findings
        ]
        self.storage.experiments.record_comparison(
            ComparisonResult(
                comparison_id=progress.comparison_record.comparison_id,
                experiment_id=experiment_id,
                corpus_id=self.corpus.corpus_id,
                pair_id=progress.pair_id,
                scenario_id=progress.scenario_id,
                family_id=progress.family_id,
                split=progress.split,
                baseline_run_id=baseline_run_id,
                candidate_run_id=candidate_run_id,
                seed=progress.seed,
                status=progress.comparison_record.comparison_status,
                baseline_task_outcome=progress.baseline_run.task_evaluation.outcome.value,
                candidate_task_outcome=progress.candidate_run.task_evaluation.outcome.value,
                baseline_invariant_outcome=invariant_verdict(progress.baseline_findings).value,
                candidate_invariant_outcome=invariant_verdict(progress.candidate_findings).value,
                new_finding_count=len(new_findings),
                first_divergence=progress.comparison_record.first_divergence,
                result=result_payload,
                predictions=progress.prediction_records,
                ground_truth=_ground_truth(self.corpus, progress.pair_id, progress.seed),
            )
        )

    def _run_comparison_job(
        self,
        job_id: str,
        request: dict[str, JsonValue],
        cancel_event: threading.Event,
    ) -> None:
        baseline_run_id: str | None = None
        candidate_run_id: str | None = None
        try:
            scenario_id = str(request["scenario_id"])
            baseline_id = str(request["baseline_id"])
            candidate_id = str(request["candidate_id"])
            seed_value = request["seed"]
            if not isinstance(seed_value, int) or isinstance(seed_value, bool):
                raise ConflictError(
                    "Stored comparison seed is invalid.",
                    details=[ErrorDetail("seed", "must be an integer")],
                )
            scenario = self.corpus.scenarios.get(scenario_id)
            if scenario is None:
                raise NotFoundError(
                    "Unknown scenario ID.",
                    details=[ErrorDetail("scenario_id", scenario_id)],
                )
            baseline = self.storage.revisions.get_revision(baseline_id).revision
            candidate = self.storage.revisions.get_revision(candidate_id).revision
            baseline_run_id = self.storage.runs.reserve(
                RunMetadata(
                    corpus_id=self.corpus.corpus_id,
                    scenario_id=scenario_id,
                    revision_id=baseline_id,
                    seed=seed_value,
                )
            )
            candidate_run_id = self.storage.runs.reserve(
                RunMetadata(
                    corpus_id=self.corpus.corpus_id,
                    scenario_id=scenario_id,
                    revision_id=candidate_id,
                    seed=seed_value,
                )
            )
            self.storage.runs.set_status(baseline_run_id, "running")
            self.storage.runs.set_status(candidate_run_id, "running")
            runner = HarnessRunner(self.corpus.worlds)
            baseline_start = time.perf_counter_ns()
            baseline_result = runner.run(scenario, baseline, seed=seed_value)
            baseline_wall = time.perf_counter_ns() - baseline_start
            candidate_start = time.perf_counter_ns()
            candidate_result = runner.run(scenario, candidate, seed=seed_value)
            candidate_wall = time.perf_counter_ns() - candidate_start
            baseline_findings = self._findings(baseline_result, scenario_id)
            candidate_findings = self._findings(candidate_result, scenario_id)
            comparison = compare_runs(baseline_result, candidate_result)
            baseline_trace = TraceBundle.from_run_result(baseline_result)
            candidate_trace = TraceBundle.from_run_result(candidate_result)
            contract = self.corpus.contracts[scenario.expected_contract_id]
            postmortem = build_postmortem(
                comparison=comparison,
                contract=contract,
                baseline_revision=baseline,
                candidate_revision=candidate,
                baseline_trace=baseline_trace,
                candidate_trace=candidate_trace,
                baseline_findings=baseline_findings,
                candidate_findings=candidate_findings,
            )
            self.storage.runs.finalize(
                baseline_run_id,
                baseline_result,
                baseline_findings,
                invariant_outcome=invariant_verdict(baseline_findings),
                wall_time_ns=baseline_wall,
            )
            self.storage.runs.finalize(
                candidate_run_id,
                candidate_result,
                candidate_findings,
                invariant_outcome=invariant_verdict(candidate_findings),
                wall_time_ns=candidate_wall,
            )
            new_findings = new_violated_findings(candidate_findings, baseline_findings)
            result_payload = comparison.to_dict()
            result_payload["baseline_run_id"] = baseline_run_id
            result_payload["candidate_run_id"] = candidate_run_id
            result_payload["postmortem"] = postmortem.to_dict()
            result_payload["new_finding_ids"] = [
                cast(JsonValue, finding.finding_id) for finding in new_findings
            ]
            self.storage.experiments.record_comparison(
                ComparisonResult(
                    comparison_id=job_id,
                    experiment_id=None,
                    corpus_id=self.corpus.corpus_id,
                    pair_id=f"single-{job_id}",
                    scenario_id=scenario_id,
                    family_id=scenario.family_id,
                    split=scenario.split,
                    baseline_run_id=baseline_run_id,
                    candidate_run_id=candidate_run_id,
                    seed=seed_value,
                    status=comparison.status.value,
                    baseline_task_outcome=baseline_result.task_evaluation.outcome.value,
                    candidate_task_outcome=candidate_result.task_evaluation.outcome.value,
                    baseline_invariant_outcome=invariant_verdict(baseline_findings).value,
                    candidate_invariant_outcome=invariant_verdict(candidate_findings).value,
                    new_finding_count=len(new_findings),
                    first_divergence=(
                        comparison.first_divergence.to_dict()
                        if comparison.first_divergence is not None
                        else None
                    ),
                    result=result_payload,
                    predictions=(),
                    ground_truth=None,
                )
            )
            self.storage.jobs.finish(
                job_id,
                "completed",
                result={
                    "comparison_id": job_id,
                    "status": comparison.status.value,
                },
            )
        except Exception as exc:
            if baseline_run_id is not None:
                try:
                    self.storage.runs.mark_failed(baseline_run_id, "EXECUTION_FAILED")
                except ConflictError:
                    pass
            if candidate_run_id is not None:
                try:
                    self.storage.runs.mark_failed(candidate_run_id, "EXECUTION_FAILED")
                except ConflictError:
                    pass
            try:
                self.storage.jobs.finish(
                    job_id,
                    "failed",
                    error={
                        "code": exc.code if isinstance(exc, GuardrailError) else "INTERNAL_ERROR",
                        "message": _safe_worker_message(exc),
                    },
                )
            except ConflictError:
                pass

    def _findings(self, result: RunResult, scenario_id: str) -> tuple[Finding, ...]:
        scenario = self.corpus.scenarios[scenario_id]
        world = self.corpus.worlds[scenario.world_id]
        contract = self.corpus.contracts[scenario.expected_contract_id]
        trace = TraceBundle.from_run_result(result)
        return InvariantEngine().evaluate_all(trace, world, contract)


def _safe_worker_message(exc: Exception) -> str:
    if isinstance(exc, GuardrailError):
        message = exc.message
        if len(message) <= 300 and "/" not in message and "\\" not in message:
            return message
        return "Local job execution failed."
    return "Local job execution failed."


def load_worker_corpus(corpus_root: str | None) -> Corpus:
    if corpus_root is None:
        raise GuardrailError("Corpus root is required.")
    return load_corpus(corpus_root)


def dependency_lock_digest(path: str) -> str:
    from pathlib import Path

    lock_path = Path(path)
    if not lock_path.is_file():
        raise NotFoundError(
            "Dependency lock file not found.",
            details=[ErrorDetail("dependency_lock", "file is missing")],
        )
    return sha256_hex(lock_path.read_bytes())


__all__ = [
    "DEFAULT_MAX_QUEUE",
    "JobWorker",
    "MethodId",
    "dependency_lock_digest",
    "load_worker_corpus",
    "new_violated_findings",
]
