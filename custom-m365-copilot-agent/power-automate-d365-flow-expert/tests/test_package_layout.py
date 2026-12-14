from __future__ import annotations

import json
import shutil
import struct
import tempfile
import zipfile
from pathlib import Path

import pytest

from tools.build_package import build_app_package, build_standalone_skill
from tools.resolve_manifest_paths import resolve_app_manifest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_PACKAGE = PROJECT_ROOT / "appPackage"
FIXED_GUID = "8cb03b18-6e8d-4d8a-b5e6-9130f47d7c24"
EXPECTED_SKILLS = {
    "zip-solution-inspector",
    "flow-definition-parser",
    "mermaid-flow-designer",
    "d365-customer-service-advisor",
    "connection-and-environment-mapper",
    "solution-dependency-reviewer",
    "flow-improvement-reviewer",
    "deployment-validation-guide",
}


@pytest.fixture(autouse=True)
def clean_python_caches() -> None:
    for cache_dir in PROJECT_ROOT.rglob("__pycache__"):
        shutil.rmtree(cache_dir, ignore_errors=True)
    for bytecode in PROJECT_ROOT.rglob("*.pyc"):
        bytecode.unlink(missing_ok=True)


def png_dimensions(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_exactly_eight_skill_directories() -> None:
    skill_root = APP_PACKAGE / "agents" / "skills"
    names = {path.name for path in skill_root.iterdir() if path.is_dir()}

    assert names == EXPECTED_SKILLS
    assert len(names) == 8
    for name in names:
        assert (skill_root / name / "SKILL.md").is_file()


def test_manifest_guid_assets_and_resolved_paths() -> None:
    manifest = json.loads((APP_PACKAGE / "manifest.json").read_text(encoding="utf-8"))
    declarative = json.loads(
        (APP_PACKAGE / "agents" / "power-automate-d365-flow-expert.json").read_text(
            encoding="utf-8"
        )
    )

    assert manifest["id"] == FIXED_GUID
    assert declarative["id"] == FIXED_GUID
    assert declarative["version"] == "v1.9"
    assert len(declarative["name"]) <= 30
    assert len(declarative["description"]) <= 1000
    assert len(declarative["instructions"]) <= 8000
    assert len(declarative["conversation_starters"]) <= 6
    assert declarative["capabilities"] == [{"name": "CodeInterpreter"}]
    assert declarative["behavior_overrides"]["default_response_mode"] == "Auto"
    assert declarative["behavior_overrides"]["suggestions"]["disabled"] is False
    assert (
        declarative["behavior_overrides"]["special_instructions"]["discourage_model_knowledge"]
        is True
    )
    assert not declarative.get("actions")
    assert len(declarative["agent_skills"]) == 8
    assert all(
        isinstance(skill.get("folder"), str) and skill["folder"].startswith("skills/")
        for skill in declarative["agent_skills"]
    )
    assert all(
        isinstance(starter.get("title"), str) and isinstance(starter.get("text"), str)
        for starter in declarative["conversation_starters"]
    )
    assert png_dimensions(APP_PACKAGE / "assets" / "color.png") == (192, 192)
    assert png_dimensions(APP_PACKAGE / "assets" / "outline.png") == (32, 32)

    resolved = resolve_app_manifest(APP_PACKAGE / "manifest.json")
    missing = [entry for entries in resolved.values() for entry in entries if not entry["exists"]]
    assert not missing


def test_declarative_name_schema_matches_package_limit() -> None:
    schema_path = PROJECT_ROOT / "schemas" / "declarative-agent.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert schema["properties"]["name"]["maxLength"] == 30


def test_power_automate_build_requirements_and_docs_are_aligned() -> None:
    pyproject = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'requires = ["setuptools>=68"]' in pyproject

    architecture = (PROJECT_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    assert "adaptive card" not in architecture.lower()
    assert "plugin placeholders" not in architecture.lower()

    zip_formats = (PROJECT_ROOT / "docs" / "zip-formats.md").read_text(encoding="utf-8")
    assert "Maximum 350 files" in zip_formats
    assert "Maximum 25 MB decompressed size per entry" in zip_formats
    assert "Maximum 50 MB ZIP file size" in zip_formats


def test_dedicated_validator_stages_missing_artifacts_before_pytest() -> None:
    validator = (PROJECT_ROOT / "ci" / "validate.sh").read_text(encoding="utf-8")
    assert "BASELINE_MISSING" in validator
    assert "rebuilt_app = build_app_package" in validator
    assert "rebuilt_skill = build_standalone_skill" in validator
    assert validator.index("rebuilt_app") < validator.index("python3 -m pytest -q")


def test_aggregate_validator_fails_missing_baselines_without_mutating_in_place() -> None:
    aggregate = (PROJECT_ROOT.parent / "ci" / "validate.sh").read_text(encoding="utf-8")
    assert "BASELINE_MISSING" in aggregate
    assert "TemporaryDirectory" in aggregate
    assert "read_bytes() != Path" in aggregate
    assert "python3 tools/build_package.py" not in aggregate
    assert "build_skill_packages.py build" not in aggregate


def test_package_has_no_plugin_or_knowledge_runtime() -> None:
    assert not (APP_PACKAGE / "agents" / "plugins").exists()
    assert not (APP_PACKAGE / "agents" / "knowledge").exists()
    assert not (APP_PACKAGE / "agents" / "adaptive-cards").exists()


def test_build_app_and_standalone_skill_zips() -> None:
    checked_app = APP_PACKAGE / "build" / "power-automate-d365-flow-expert.zip"
    checked_skill = PROJECT_ROOT / "dist" / "power-automate-d365-flow-expert.skill.zip"
    with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as temp:
        temp_root = Path(temp)
        app_output = temp_root / "power-automate-d365-flow-expert.zip"
        skill_output = temp_root / "power-automate-d365-flow-expert.skill.zip"
        app_result = build_app_package(APP_PACKAGE, app_output)
        skill_result = build_standalone_skill(
            APP_PACKAGE / "agents" / "skills" / "zip-solution-inspector",
            skill_output,
        )

        assert app_result["entries"] > 0
        assert skill_result["entries"] >= 1
        assert app_output.read_bytes() == checked_app.read_bytes()
        assert skill_output.read_bytes() == checked_skill.read_bytes()
        with zipfile.ZipFile(app_output, "r") as archive:
            assert archive.testzip() is None
            assert "manifest.json" in archive.namelist()
            declarative = json.loads(
                archive.read("agents/power-automate-d365-flow-expert.json").decode("utf-8")
            )
            assert "$[file(" not in declarative["instructions"]
        with zipfile.ZipFile(skill_output, "r") as archive:
            assert archive.testzip() is None
            assert "SKILL.md" in archive.namelist()
