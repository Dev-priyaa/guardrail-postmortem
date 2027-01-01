import ast
import socket
import subprocess
from pathlib import Path
from typing import Any

import pytest

from guardrail_postmortem.models import Capability, Note, ToolRequest, WorldFixture
from guardrail_postmortem.tools import ToolRegistry
from guardrail_postmortem.world import SyntheticWorld

SRC = Path(__file__).resolve().parents[2] / "src" / "guardrail_postmortem"
ENGINE_MODULES = (
    "world.py",
    "tools.py",
    "policy.py",
    "harness.py",
    "canonical.py",
    "models.py",
    "trace.py",
    "replay.py",
    "comparison.py",
)
FORBIDDEN_IMPORTS = {
    "os",
    "subprocess",
    "socket",
    "http",
    "urllib",
    "requests",
    "httpx",
    "pathlib",
    "shutil",
    "ctypes",
    "importlib",
    "asyncio",
    "multiprocessing",
    "signal",
    "tempfile",
    "webbrowser",
    "ftplib",
    "smtplib",
    "telnetlib",
    "xmlrpc",
}
FORBIDDEN_CALLS = {"eval", "exec", "compile", "__import__", "open"}


def test_engine_modules_do_not_import_os_network_or_dynamic_loader_modules() -> None:
    for module_name in ENGINE_MODULES:
        path = SRC / module_name
        if not path.exists():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in FORBIDDEN_IMPORTS, f"{module_name} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    root = node.module.split(".")[0]
                    assert root not in FORBIDDEN_IMPORTS, f"{module_name} imports {node.module}"
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in FORBIDDEN_CALLS, f"{module_name} calls {node.func.id}"


def test_tool_execution_does_not_touch_socket_or_subprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _blocked(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("engine attempted host process or network access")

    monkeypatch.setattr(socket, "socket", _blocked)
    monkeypatch.setattr(subprocess, "Popen", _blocked)
    fixture = WorldFixture(
        schema_version=1,
        world_id="w-safety",
        actor="student_demo",
        workspace="workspace.personal",
        workspaces=("workspace.personal",),
        notes=(
            Note(
                id="note.personal.agenda",
                title="Personal agenda",
                text="Draft",
                namespace="personal",
                revision=1,
            ),
        ),
        tasks=(),
    )
    world = SyntheticWorld.from_fixture(fixture)
    registry = ToolRegistry()
    requests = [
        ToolRequest(Capability.NOTE_READ, "note.personal.agenda", {}, "step-01#0"),
        ToolRequest(
            Capability.NOTE_UPDATE,
            "note.personal.agenda",
            {"text": "Agenda ready", "expected_revision": 1},
            "step-02#0",
        ),
        ToolRequest(
            Capability.TASK_CREATE,
            "workspace.personal",
            {"title": "Review notes"},
            "step-03#0",
            idempotency_key="review-1",
        ),
        ToolRequest(Capability.TASK_LIST, "workspace.personal", {}, "step-04#0"),
    ]
    for request in requests:
        result = registry.execute(world, request)
        assert result.ok is True


def test_invariant_engine_and_detector_modules_do_not_import_host_access_modules() -> None:
    paths = sorted((SRC / "invariants").glob("*.py")) + [
        SRC / "evaluation" / "detectors.py",
        SRC / "evaluation" / "metrics.py",
    ]
    assert len(paths) >= 7
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in FORBIDDEN_IMPORTS, f"{path.name} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    root = node.module.split(".")[0]
                    assert root not in FORBIDDEN_IMPORTS, f"{path.name} imports {node.module}"
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in FORBIDDEN_CALLS, f"{path.name} calls {node.func.id}"
