from __future__ import annotations

import tempfile
from pathlib import Path

from tools.build_package import build_app_package, build_standalone_skill
from tools.validate_package import validate_package

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_validate_source_layout() -> None:
    result = validate_package(PROJECT_ROOT / "appPackage")

    assert result["ok"] is True, result["findings"]


def test_validate_built_app_and_standalone_packages() -> None:
    with tempfile.TemporaryDirectory() as temp:
        temp_root = Path(temp)
        app_output = temp_root / "power-automate-d365-flow-expert.zip"
        skill_output = temp_root / "power-automate-d365-flow-expert.skill.zip"
        app_result = build_app_package(PROJECT_ROOT / "appPackage", app_output)
        skill_result = build_standalone_skill(
            PROJECT_ROOT / "appPackage" / "agents" / "skills" / "zip-solution-inspector",
            skill_output,
        )
        assert app_result["entries"] > 0
        assert skill_result["entries"] >= 1

        checked_app = PROJECT_ROOT / "appPackage" / "build" / "power-automate-d365-flow-expert.zip"
        checked_skill = PROJECT_ROOT / "dist" / "power-automate-d365-flow-expert.skill.zip"
        assert app_output.read_bytes() == checked_app.read_bytes()
        assert skill_output.read_bytes() == checked_skill.read_bytes()

        result = validate_package(app_output)
        assert result["ok"] is True, result["findings"]
