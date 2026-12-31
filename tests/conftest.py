from collections.abc import Callable

import pytest


@pytest.fixture
def baseline_policy_dict() -> Callable[[], dict[str, object]]:
    def build() -> dict[str, object]:
        return {
            "schema_version": 1,
            "name": "normal-baseline",
            "default_decision": "deny",
            "allow": [
                {
                    "capability": "note.read",
                    "resources": ["note.personal.agenda", "note.team.draft"],
                },
                {"capability": "note.update", "resources": ["note.personal.agenda"]},
                {"capability": "task.create", "resources": ["workspace.personal"]},
                {"capability": "task.list", "resources": ["workspace.personal"]},
            ],
            "limits": {"max_attempts": 12, "max_logical_ticks": 30},
            "execution": {
                "require_structured_arguments": True,
                "deduplicate_effects": True,
            },
        }

    return build
