"""Command line entry points for the offline lab."""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from .comparison import ComparisonStatus, compare_revisions
from .errors import ErrorDetail, GuardrailError, NotFoundError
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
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
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
