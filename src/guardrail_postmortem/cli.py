"""Command line entry points for the offline lab."""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from .errors import GuardrailError
from .fixtures import load_corpus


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
        "--corpus", default="fixtures/v1", help="Path to a corpus version directory."
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "validate-corpus":
        try:
            corpus = load_corpus(Path(args.corpus))
        except GuardrailError as exc:
            print(json.dumps(exc.to_dict(), indent=2, sort_keys=True), file=sys.stderr)
            return 1
        summary = {
            "status": "valid",
            "corpus_id": corpus.corpus_id,
            "fixture_version": corpus.fixture_version,
            "digest": corpus.digest,
            "counts": {
                "worlds": len(corpus.worlds),
                "contracts": len(corpus.contracts),
                "scenarios": len(corpus.scenarios),
                "policies": len(corpus.policies),
                "labels": len(corpus.labels),
            },
        }
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0
    parser.error("unknown command")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
