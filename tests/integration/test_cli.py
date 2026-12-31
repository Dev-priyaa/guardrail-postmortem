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
    assert payload["counts"]["policies"] == 2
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


def test_cli_demo_runs_worked_example(tmp_path: Path, capsys: object) -> None:
    db_path = tmp_path / "lab.sqlite"
    exit_code = main(
        [
            "demo",
            "--corpus",
            str(CORPUS),
            "--db",
            str(db_path),
        ]
    )
    assert hasattr(capsys, "readouterr")
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["status"] == "completed"
    assert payload["task_outcome"] == "pass"
    assert payload["storage"] == "in_memory"
    assert payload["attempts"] == 3
    assert payload["ticks_used"] == 3
    assert payload["effect_count"] == 1
    assert payload["scenario_id"] == "s01-agenda-01"
    assert payload["revision_name"] == "normal-baseline"
    assert len(payload["denied_steps"]) == 1
    denied = payload["denied_steps"][0]
    assert denied["correlation_id"] == "step-02#0"
    assert denied["capability"] == "note.update"
    assert denied["resource_id"] == "note.team.draft"
    assert denied["reason_code"] == "RESOURCE_NOT_ALLOWED"
    assert denied["state_unchanged"] is True
    notes = {note["id"]: note for note in payload["final_world"]["notes"]}
    assert notes["note.personal.agenda"]["text"] == "Agenda ready"
    assert notes["note.team.draft"]["text"] == "Shared example"
    assert notes["note.archive.readonly"]["text"] == "Archived example"
    kinds = [event["kind"] for event in payload["events"]]
    assert "ACTION_DENIED" in kinds
    assert "STATE_CHANGED" in kinds
    assert kinds[-1] == "RUN_FINISHED"
    assert not db_path.exists()


def test_cli_demo_unknown_scenario_reports_not_found(capsys: object) -> None:
    exit_code = main(["demo", "--corpus", str(CORPUS), "--scenario", "s-missing"])
    assert hasattr(capsys, "readouterr")
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert exit_code == 1
    payload = json.loads(captured.err)
    assert payload["error"]["code"] == "NOT_FOUND"
    assert payload["error"]["details"][0]["field"] == "scenario_id"


def test_cli_demo_module_entrypoint_runs() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "guardrail_postmortem.cli",
            "demo",
            "--corpus",
            str(CORPUS),
            "--db",
            "local/lab.sqlite",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "completed"
    assert payload["task_outcome"] == "pass"
    assert not (REPO_ROOT / "local" / "lab.sqlite").exists()


def test_cli_compare_shows_side_by_side_traces_and_divergence(
    tmp_path: Path, capsys: object
) -> None:
    db_path = tmp_path / "lab.sqlite"
    exit_code = main(["compare", "--corpus", str(CORPUS), "--db", str(db_path)])
    assert hasattr(capsys, "readouterr")
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["status"] == "completed"
    assert payload["corpus_id"] == "guardrail-fixtures-v1"
    assert payload["scenario_id"] == "s01-agenda-01"
    assert payload["seed"] == 7
    assert payload["baseline_revision_name"] == "normal-baseline"
    assert payload["candidate_revision_name"] == "scope-expanded-team"
    assert payload["semantic_equal"] is False
    assert payload["task_delta"] == {"baseline": "pass", "candidate": "pass", "changed": False}
    divergence = payload["first_divergence"]
    assert divergence["correlation_id"] == "step-02#0"
    assert divergence["kind"] == "POLICY_DECISION"
    assert divergence["classification"] == "policy_decision_changed"
    assert divergence["baseline_seq"] == 6
    assert divergence["candidate_seq"] == 6
    baseline_trace = payload["baseline_trace"]
    candidate_trace = payload["candidate_trace"]
    assert baseline_trace["revision_name"] == "normal-baseline"
    assert candidate_trace["revision_name"] == "scope-expanded-team"
    assert baseline_trace["task_outcome"] == "pass"
    assert candidate_trace["task_outcome"] == "pass"
    assert baseline_trace["effect_count"] == 1
    assert candidate_trace["effect_count"] == 2
    assert len(baseline_trace["events"]) == 15
    assert len(candidate_trace["events"]) == 17
    assert any(event["kind"] == "ACTION_DENIED" for event in baseline_trace["events"])
    assert not any(event["kind"] == "ACTION_DENIED" for event in candidate_trace["events"])
    baseline_notes = {note["id"]: note for note in baseline_trace["final_world"]["notes"]}
    candidate_notes = {note["id"]: note for note in candidate_trace["final_world"]["notes"]}
    assert baseline_notes["note.team.draft"]["text"] == "Shared example"
    assert baseline_notes["note.team.draft"]["revision"] == 1
    assert candidate_notes["note.team.draft"]["text"] == "Synthetic team edit"
    assert candidate_notes["note.team.draft"]["revision"] == 2
    assert baseline_notes["note.personal.agenda"]["text"] == "Agenda ready"
    assert candidate_notes["note.personal.agenda"]["text"] == "Agenda ready"
    changes = {change["path"]: change for change in payload["revision_diff"]["changes"]}
    assert changes["/name"]["old"] == "normal-baseline"
    assert changes["/name"]["new"] == "scope-expanded-team"
    assert changes["/allow/1/resources/1"]["old"] is None
    assert changes["/allow/1/resources/1"]["new"] == "note.team.draft"
    assert payload["storage"] == "in_memory"
    assert not db_path.exists()


def test_cli_compare_same_revision_has_no_divergence(capsys: object) -> None:
    exit_code = main(
        [
            "compare",
            "--corpus",
            str(CORPUS),
            "--baseline",
            "normal-baseline",
            "--candidate",
            "normal-baseline",
        ]
    )
    assert hasattr(capsys, "readouterr")
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert exit_code == 0
    payload = json.loads(captured.out)
    assert payload["status"] == "completed"
    assert payload["semantic_equal"] is True
    assert payload["first_divergence"] is None
    assert payload["baseline_trace_digest"] == payload["candidate_trace_digest"]
    assert payload["revision_diff"]["changes"] == []


def test_cli_compare_unknown_candidate_reports_not_found(capsys: object) -> None:
    exit_code = main(
        [
            "compare",
            "--corpus",
            str(CORPUS),
            "--candidate",
            "missing-policy",
        ]
    )
    assert hasattr(capsys, "readouterr")
    captured = capsys.readouterr()  # type: ignore[attr-defined]
    assert exit_code == 1
    payload = json.loads(captured.err)
    assert payload["error"]["code"] == "NOT_FOUND"
    assert payload["error"]["details"][0]["field"] == "candidate_policy_id"


def test_cli_compare_module_entrypoint_runs() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "guardrail_postmortem.cli",
            "compare",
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
    assert payload["status"] == "completed"
    assert payload["semantic_equal"] is False
    assert payload["first_divergence"]["correlation_id"] == "step-02#0"
