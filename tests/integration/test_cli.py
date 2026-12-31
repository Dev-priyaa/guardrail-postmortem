import json
import shutil
import subprocess
import sys
from pathlib import Path

from guardrail_postmortem.cli import main
from guardrail_postmortem.fixtures import write_corpus_manifest

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS = REPO_ROOT / "fixtures" / "v1"


def test_cli_validate_corpus_returns_valid_summary(capsys: object) -> None:
    assert hasattr(capsys, "readouterr")
    exit_code = main(["validate-corpus", "--corpus", str(CORPUS)])
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["status"] == "valid"
    assert payload["corpus_id"] == "guardrail-fixtures-v1"
    assert payload["counts"]["scenarios"] == 1
    assert len(payload["digest"]) == 64


def test_cli_validate_corpus_reports_structured_error(tmp_path: Path, capsys: object) -> None:
    root = tmp_path / "v1"
    shutil.copytree(CORPUS, root)
    scenario_path = root / "scenarios" / "s01-agenda-01.json"
    data = json.loads(scenario_path.read_text(encoding="utf-8"))
    data["world_id"] = "w-missing"
    scenario_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    write_corpus_manifest(root)
    exit_code = main(["validate-corpus", "--corpus", str(root)])
    assert hasattr(capsys, "readouterr")
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert exit_code == 1
    payload = json.loads(captured.err)
    assert payload["error"]["code"] == "INVALID_FIXTURE"
    assert any("world_id" in detail["field"] for detail in payload["error"]["details"])


def test_cli_module_entrypoint_runs() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "guardrail_postmortem.cli",
            "validate-corpus",
            "--corpus",
            str(CORPUS),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "valid"
