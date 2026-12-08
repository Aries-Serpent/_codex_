from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from tools.generate_eval_set import write_eval_set
from tools.new_agent import create_agent
from tools.render_documentation import render_overview


def temp_root() -> Path:
    root = PROJECT_ROOT / "tests" / ".tmp"
    root.mkdir(parents=True, exist_ok=True)
    return root


def test_new_agent_creates_workspace() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        result = create_agent(
            "Test Review Agent",
            temp,
            template="requirements-review-agent",
        )
        output = Path(result["destination"])
        assert (output / "agent.json").is_file()
        assert (output / "instruction.txt").is_file()
        manifest = json.loads((output / "agent.json").read_text(encoding="utf-8"))
        assert manifest["name"] == "Test Review Agent"
        assert manifest["instructions"] == "instruction.txt"
        assert manifest["version"] == "v1.9"
        assert manifest["behavior_overrides"]["default_response_mode"] == "Auto"
        assert all(
            isinstance(starter, dict)
            and isinstance(starter.get("title"), str)
            and isinstance(starter.get("text"), str)
            for starter in manifest["conversation_starters"]
        )


def test_new_agent_rejects_destination_outside_catalog() -> None:
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        try:
            create_agent("Outside Agent", temp)
        except ValueError as exc:
            assert "custom-m365-copilot-agent/" in str(exc)
        else:
            raise AssertionError("Outside-catalog destination was accepted")


def test_generate_eval_set_and_render_docs() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        output = Path(temp) / "eval-set.jsonl"
        result = write_eval_set(output, 3, seed=7)
        lines = output.read_text(encoding="utf-8").splitlines()
        assert result["count"] == 3
        assert len(lines) == 3
        assert all("expected_skill" in json.loads(line) for line in lines)

        overview = render_overview(PROJECT_ROOT)
        assert "## Skills" in overview
        assert "`requirements-clarifier`" in overview
