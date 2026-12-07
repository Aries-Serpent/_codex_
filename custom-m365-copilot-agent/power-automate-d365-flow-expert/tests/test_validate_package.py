from __future__ import annotations

from pathlib import Path

from tools.build_package import build_app_package, build_standalone_skill
from tools.validate_package import validate_package

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_validate_source_layout() -> None:
    result = validate_package(PROJECT_ROOT / "appPackage")

    assert result["ok"] is True, result["findings"]


def test_validate_built_app_and_standalone_packages() -> None:
    app_result = build_app_package(
        PROJECT_ROOT / "appPackage",
        PROJECT_ROOT / "appPackage" / "build" / "power-automate-d365-flow-expert.zip",
    )
    skill_result = build_standalone_skill(
        PROJECT_ROOT / "appPackage" / "agents" / "skills" / "zip-solution-inspector",
        PROJECT_ROOT / "dist" / "power-automate-d365-flow-expert.skill.zip",
    )
    assert app_result["entries"] > 0
    assert skill_result["entries"] >= 1

    result = validate_package(
        PROJECT_ROOT / "appPackage" / "build" / "power-automate-d365-flow-expert.zip"
    )
    assert result["ok"] is True, result["findings"]
