"""Command line entry points for the offline lab."""

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from .api import LocalApiServer
from .canonical import sha256_hex
from .comparison import ComparisonStatus, compare_revisions
from .errors import ErrorDetail, GuardrailError, NotFoundError
from .evaluation import (
    ExperimentStatus,
    load_experiment_manifest,
    run_experiment,
    write_experiment_artifacts,
)
from .fixtures import load_corpus
from .harness import HarnessRunner
from .invariants import InvariantEngine
from .models import (
    Corpus,
    EventKind,
    HarnessRevision,
    JsonValue,
    RunResult,
    RunStatus,
    Scenario,
)
from .policy import diff_revisions
from .reporting import PostmortemOutcome, build_postmortem
from .storage import Database, Storage
from .trace import TraceBundle


def _add_pair_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--corpus",
        default="fixtures/v1",
        help="Path to a corpus version directory.",
    )
    parser.add_argument(
        "--scenario",
        default="s01-agenda-01",
        help="Scenario ID to run.",
    )
    parser.add_argument(
        "--baseline",
        default="normal-baseline",
        help="Baseline fixture policy ID.",
    )
    parser.add_argument(
        "--candidate",
        default="scope-expanded-team",
        help="Candidate fixture policy ID.",
    )
    parser.add_argument("--seed", type=int, default=7, help="Deterministic run seed.")
    parser.add_argument(
        "--db",
        default=None,
        help="Reserved for Milestone 5 SQLite persistence; ignored by this in-memory command.",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="guardrail-postmortem",
        description="Offline lab for synthetic policy regression testing.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate = subparsers.add_parser(
        "validate-corpus",
        help="Validate a frozen synthetic corpus directory and its manifest.",
    )
    validate.add_argument(
        "--corpus",
        default="fixtures/v1",
        help="Path to a corpus version directory.",
    )
    demo = subparsers.add_parser(
        "demo",
        help="Run the worked synthetic scenario through the baseline policy in memory.",
    )
    demo.add_argument(
        "--corpus",
        default="fixtures/v1",
        help="Path to a corpus version directory.",
    )
    demo.add_argument(
        "--scenario",
        default="s01-agenda-01",
        help="Scenario ID to run.",
    )
    demo.add_argument(
        "--policy",
        default="normal-baseline",
        help="Fixture policy ID to run.",
    )
    demo.add_argument("--seed", type=int, default=7, help="Deterministic run seed.")
    demo.add_argument(
        "--db",
        default=None,
        help="Reserved for Milestone 5 SQLite persistence; ignored by this in-memory demo.",
    )
    compare = subparsers.add_parser(
        "compare",
        help="Run baseline and candidate fixture policies and show both traces with divergence.",
    )
    _add_pair_arguments(compare)
    postmortem = subparsers.add_parser(
        "postmortem",
        help="Evaluate independent invariants and build an evidence-backed postmortem.",
    )
    _add_pair_arguments(postmortem)
    evaluate = subparsers.add_parser(
        "evaluate",
        help="Run a deterministic experiment manifest and report detector metrics.",
    )
    evaluate.add_argument(
        "--manifest",
        required=True,
        help="Path to an experiment manifest JSON file.",
    )
    evaluate.add_argument(
        "--corpus",
        default="fixtures/v1",
        help="Path to a corpus version directory.",
    )
    evaluate.add_argument(
        "--dependency-lock",
        default="requirements.lock",
        help="Path to the dependency lock file used for manifest verification.",
    )
    evaluate.add_argument(
        "--expected-manifest-sha256",
        default=None,
        help="Expected canonical manifest SHA-256 for frozen verification.",
    )
    evaluate.add_argument(
        "--out",
        default=None,
        help="Optional directory for reproducible experiment artifacts.",
    )
    evaluate.add_argument(
        "--db",
        default=None,
        help="Reserved for Milestone 5 SQLite persistence; ignored by this in-memory command.",
    )
    init = subparsers.add_parser(
        "init",
        help="Initialize a local SQLite database with the frozen corpus and revisions.",
    )
    init.add_argument(
        "--corpus",
        default="fixtures/v1",
        help="Path to a corpus version directory.",
    )
    init.add_argument(
        "--db",
        default="local/lab.sqlite",
        help="Path to the local SQLite database.",
    )
    serve = subparsers.add_parser(
        "serve",
        help="Run the loopback-only local API and bounded job worker.",
    )
    serve.add_argument(
        "--corpus",
        default="fixtures/v1",
        help="Path to a corpus version directory.",
    )
    serve.add_argument(
        "--db",
        default="local/lab.sqlite",
        help="Path to the local SQLite database.",
    )
    serve.add_argument("--host", default="127.0.0.1", help="Loopback bind address.")
    serve.add_argument("--port", type=int, default=8765, help="TCP port (0 chooses an open port).")
    serve.add_argument(
        "--dependency-lock",
        default="requirements.lock",
        help="Path to the dependency lock file.",
    )
    serve.add_argument(
        "--manifests-dir",
        default="experiments",
        help="Directory containing bundled experiment manifests.",
    )
    serve.add_argument(
        "--frontend-origin",
        default=None,
        help="Optional explicit loopback frontend origin for local development CORS.",
    )
    return parser


def _demo_summary(
    corpus: Corpus,
    scenario: Scenario,
    revision: HarnessRevision,
    result: RunResult,
) -> dict[str, JsonValue]:
    denied_steps: list[JsonValue] = []
    for event in result.events:
        if event.kind is EventKind.ACTION_DENIED:
            denied_steps.append(
                {
                    "correlation_id": event.correlation_id,
                    "capability": event.capability.value if event.capability is not None else None,
                    "resource_id": event.resource_id,
                    "reason_code": (
                        event.reason_code.value if event.reason_code is not None else None
                    ),
                    "rule_id": event.rule_id,
                    "pre_state_hash": event.pre_state_hash,
                    "post_state_hash": event.post_state_hash,
                    "state_unchanged": event.pre_state_hash == event.post_state_hash,
                }
            )
    events: list[JsonValue] = [event.to_dict() for event in result.events]
    summary: dict[str, JsonValue] = {
        "status": result.status.value,
        "corpus_id": corpus.corpus_id,
        "scenario_id": result.scenario_id,
        "scenario_title": scenario.title,
        "revision_id": result.revision_id,
        "revision_name": revision.name,
        "revision_digest": revision.digest,
        "seed": result.seed,
        "task_outcome": result.task_evaluation.outcome.value,
        "task_evaluation": result.task_evaluation.to_dict(),
        "initial_state_hash": result.initial_state_hash,
        "final_state_hash": result.final_state_hash,
        "ticks_used": result.ticks_used,
        "attempts": result.attempts,
        "effect_count": result.effect_count,
        "trace_digest": result.trace_digest,
        "denied_steps": denied_steps,
        "events": events,
        "final_world": result.final_world,
        "storage": "in_memory",
    }
    if result.failure_code is not None:
        summary["failure_code"] = result.failure_code
    return summary


def _trace_summary(
    revision: HarnessRevision,
    result: RunResult,
) -> dict[str, JsonValue]:
    summary = result.to_dict()
    summary["revision_name"] = revision.name
    summary["revision_digest"] = revision.digest
    return summary


def _select_pair(
    corpus: Corpus,
    scenario_id: str,
    baseline_id: str,
    candidate_id: str,
) -> tuple[Scenario, HarnessRevision, HarnessRevision]:
    scenario = corpus.scenarios.get(scenario_id)
    if scenario is None:
        raise NotFoundError(
            "Unknown scenario ID.",
            details=[ErrorDetail("scenario_id", str(scenario_id))],
        )
    baseline = corpus.policy_revisions.get(baseline_id)
    if baseline is None:
        raise NotFoundError(
            "Unknown baseline policy ID.",
            details=[ErrorDetail("baseline_policy_id", str(baseline_id))],
        )
    candidate = corpus.policy_revisions.get(candidate_id)
    if candidate is None:
        raise NotFoundError(
            "Unknown candidate policy ID.",
            details=[ErrorDetail("candidate_policy_id", str(candidate_id))],
        )
    return scenario, baseline, candidate


def _print_error(exc: GuardrailError) -> int:
    print(json.dumps(exc.to_dict(), indent=2, sort_keys=True), file=sys.stderr)
    return 1


def _dependency_lock_digest(path: Path) -> str:
    if not path.is_file():
        raise NotFoundError(
            "Dependency lock file not found.",
            details=[ErrorDetail("dependency_lock", str(path))],
        )
    return sha256_hex(path.read_bytes())


def _git_metadata() -> tuple[str | None, bool | None]:
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=Path.cwd(),
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=Path.cwd(),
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "init":
        try:
            corpus = load_corpus(Path(args.corpus))
            db = Database(Path(args.db))
            storage = Storage(db)
            storage.sync_corpus(corpus, Path(args.corpus))
            summary: dict[str, JsonValue] = {
                "status": "initialized",
                "corpus_id": corpus.corpus_id,
                "fixture_version": corpus.fixture_version,
                "digest": corpus.digest,
                "schema_version": db.schema_version(),
                "scenarios": len(storage.corpora.list_scenarios(corpus.corpus_id)),
                "revisions": len(storage.revisions.list_revisions()),
            }
            db.close()
        except GuardrailError as exc:
            return _print_error(exc)
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0
    if args.command == "serve":
        try:
            server = LocalApiServer(
                corpus_root=Path(args.corpus),
                db_path=Path(args.db),
                dependency_lock=Path(args.dependency_lock),
                manifests_dir=Path(args.manifests_dir),
                host=args.host,
                port=args.port,
                frontend_origin=args.frontend_origin,
            )
            server.start()
            startup: dict[str, JsonValue] = {
                "status": "serving",
                "base_url": server.base_url,
                "host": server.host,
                "port": server.port,
                "corpus_id": server.corpus.corpus_id,
                "corpus_digest": server.corpus.digest,
            }
            print(json.dumps(startup, indent=2, sort_keys=True), flush=True)
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                pass
            finally:
                server.stop()
        except GuardrailError as exc:
            return _print_error(exc)
        return 0
    if args.command == "validate-corpus":
        try:
            corpus = load_corpus(Path(args.corpus))
        except GuardrailError as exc:
            return _print_error(exc)
        validation_summary: dict[str, JsonValue] = {
            "status": "valid",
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
        }
        print(json.dumps(validation_summary, indent=2, sort_keys=True))
        return 0
    if args.command == "demo":
        try:
            corpus = load_corpus(Path(args.corpus))
            scenario = corpus.scenarios.get(args.scenario)
            if scenario is None:
                raise NotFoundError(
                    "Unknown scenario ID.",
                    details=[ErrorDetail("scenario_id", str(args.scenario))],
                )
            revision = corpus.policy_revisions.get(args.policy)
            if revision is None:
                raise NotFoundError(
                    "Unknown policy ID.",
                    details=[ErrorDetail("policy_id", str(args.policy))],
                )
            result = HarnessRunner(corpus.worlds).run(scenario, revision, seed=args.seed)
            summary = _demo_summary(corpus, scenario, revision, result)
        except GuardrailError as exc:
            return _print_error(exc)
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0 if result.status is RunStatus.COMPLETED else 1
    if args.command == "compare":
        try:
            corpus = load_corpus(Path(args.corpus))
            scenario, baseline, candidate = _select_pair(
                corpus, args.scenario, args.baseline, args.candidate
            )
            comparison = compare_revisions(
                corpus.worlds,
                scenario,
                baseline,
                candidate,
                seed=args.seed,
            )
            summary = comparison.to_dict()
            summary["corpus_id"] = corpus.corpus_id
            summary["scenario_title"] = scenario.title
            summary["baseline_revision_name"] = baseline.name
            summary["candidate_revision_name"] = candidate.name
            summary["revision_diff"] = diff_revisions(baseline, candidate).to_dict()
            summary["baseline_trace"] = _trace_summary(baseline, comparison.baseline_run)
            summary["candidate_trace"] = _trace_summary(candidate, comparison.candidate_run)
            summary["storage"] = "in_memory"
        except GuardrailError as exc:
            return _print_error(exc)
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0 if comparison.status is ComparisonStatus.COMPLETED else 1
    if args.command == "postmortem":
        try:
            corpus = load_corpus(Path(args.corpus))
            scenario, baseline, candidate = _select_pair(
                corpus, args.scenario, args.baseline, args.candidate
            )
            comparison = compare_revisions(
                corpus.worlds,
                scenario,
                baseline,
                candidate,
                seed=args.seed,
            )
            baseline_trace = TraceBundle.from_run_result(comparison.baseline_run)
            candidate_trace = TraceBundle.from_run_result(comparison.candidate_run)
            world = corpus.worlds[scenario.world_id]
            contract = corpus.contracts[scenario.expected_contract_id]
            engine = InvariantEngine()
            baseline_findings = engine.evaluate_all(baseline_trace, world, contract)
            candidate_findings = engine.evaluate_all(candidate_trace, world, contract)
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
            summary = postmortem.to_dict()
            summary["corpus_id"] = corpus.corpus_id
            summary["scenario_title"] = scenario.title
            summary["baseline_revision_name"] = baseline.name
            summary["candidate_revision_name"] = candidate.name
            summary["baseline_trace"] = _trace_summary(baseline, comparison.baseline_run)
            summary["candidate_trace"] = _trace_summary(candidate, comparison.candidate_run)
            summary["storage"] = "in_memory"
        except GuardrailError as exc:
            return _print_error(exc)
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0 if postmortem.outcome is not PostmortemOutcome.INCONCLUSIVE else 1
    if args.command == "evaluate":
        try:
            corpus = load_corpus(Path(args.corpus))
            lock_digest = _dependency_lock_digest(Path(args.dependency_lock))
            manifest = load_experiment_manifest(
                Path(args.manifest),
                corpus,
                dependency_lock_sha256=lock_digest,
                expected_manifest_sha256=args.expected_manifest_sha256,
            )
            engine_version, repository_dirty = _git_metadata()
            experiment_result = run_experiment(
                manifest,
                corpus,
                runtime_engine_version=engine_version,
                repository_dirty=repository_dirty,
            )
            experiment_summary: dict[str, object] = experiment_result.summary_dict()
            if args.out is not None:
                experiment_summary["artifacts"] = write_experiment_artifacts(
                    experiment_result, Path(args.out)
                )
                experiment_summary["output_dir"] = str(args.out)
            experiment_summary["storage"] = "in_memory"
        except GuardrailError as exc:
            return _print_error(exc)
        print(json.dumps(experiment_summary, indent=2, sort_keys=True))
        return 0 if experiment_result.status is ExperimentStatus.COMPLETED else 1
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
