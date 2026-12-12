from __future__ import annotations

import json
import subprocess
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
        assert manifest["instructions"] != "instruction.txt"
        assert "acceptance criteria" in manifest["instructions"]
        assert manifest["version"] == "v1.9"
        assert manifest["behavior_overrides"]["default_response_mode"] == "Auto"
        assert all(
            isinstance(starter, dict)
            and isinstance(starter.get("title"), str)
            and isinstance(starter.get("text"), str)
            for starter in manifest["conversation_starters"]
        )


def test_new_agent_truncates_name_to_v1_9_limit() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        long_name = "A" * 45
        result = create_agent(
            long_name,
            temp,
            template="basic-agent",
        )
        manifest = json.loads(
            (Path(result["destination"]) / "agent.json").read_text(encoding="utf-8")
        )
        assert manifest["name"] == "A" * 30
        assert len(manifest["name"]) <= 30


def test_new_agent_generates_unique_guid_and_accepts_explicit_override() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        first = create_agent("Unique Agent One", temp)
        with tempfile.TemporaryDirectory(dir=temp_root()) as second_temp:
            second = create_agent("Unique Agent Two", second_temp)
        assert first["guid"] != second["guid"]
        with tempfile.TemporaryDirectory(dir=temp_root()) as override_temp:
            overridden = create_agent(
                "Explicit Agent",
                override_temp,
                guid="12345678-1234-1234-1234-123456789abc",
            )
        assert overridden["guid"] == "12345678-1234-1234-1234-123456789abc"


def test_knowledge_template_copies_placeholder() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        result = create_agent(
            "Knowledge Review Agent",
            temp,
            template="knowledge-agent",
        )
        placeholder = Path(result["destination"]) / "knowledge" / "placeholder.md"
        assert placeholder.is_file()


def test_power_agent_declared_name_is_truncated(monkeypatch) -> None:
    power_root = PROJECT_ROOT.parent / "power-automate-d365-flow-expert"
    sys.path.insert(0, str(power_root / "tools"))
    try:
        import new_agent
        from new_agent import scaffold_contract

        with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
            monkeypatch.setattr(new_agent, "CATALOG_ROOT", Path(temp))
            long_name = "P" * 45
            result = new_agent.copy_scaffold(long_name, Path(temp))
            app_manifest_path = Path(result["destination"]) / "appPackage" / "manifest.json"
            declarative_path = (
                Path(result["destination"])
                / "appPackage"
                / "agents"
                / "power-automate-d365-flow-expert.json"
            )
            app_manifest = json.loads(app_manifest_path.read_text(encoding="utf-8"))
            declarative = json.loads(declarative_path.read_text(encoding="utf-8"))
            assert app_manifest["name"]["short"] == "P" * 30
            assert app_manifest["name"]["full"] == "P" * 30
            assert declarative["name"] == "P" * 30
            assert len(declarative["name"]) <= 30
            assert scaffold_contract(long_name)["code_interpreter"] is True
            localization = json.loads(
                (Path(result["destination"]) / "appPackage" / "loc" / "en-US.json").read_text(
                    encoding="utf-8"
                )
            )
            assert localization["name.short"] == "P" * 30
            assert localization["name.full"] == "P" * 30
            contract = scaffold_contract(long_name)
            assert contract["name"] == "P" * 30
            assert result["name"] == "P" * 30
            assert "instruction.txt" not in json.dumps(contract)
            assert "$[file(" not in declarative["instructions"]
            assert not (Path(result["destination"]) / "instruction.txt").exists()
    finally:
        sys.path.pop(0)


def test_power_agent_rejects_destination_inside_source_workspace() -> None:
    power_root = PROJECT_ROOT.parent / "power-automate-d365-flow-expert"
    catalog_root = PROJECT_ROOT.parent
    sys.path.insert(0, str(power_root / "tools"))
    try:
        from new_agent import copy_scaffold

        try:
            copy_scaffold("Nested Agent", power_root)
        except ValueError as exc:
            assert "direct custom-m365-copilot-agent catalog root" in str(exc)
        else:
            raise AssertionError("Source-workspace destination was accepted")

        try:
            copy_scaffold("Nested Agent", catalog_root / "generated")
        except ValueError as exc:
            assert "direct custom-m365-copilot-agent catalog root" in str(exc)
        else:
            raise AssertionError("Nested catalog destination was accepted")
    finally:
        sys.path.pop(0)


def test_checked_in_eval_set_matches_generator_default() -> None:
    sys.path.insert(0, str(PROJECT_ROOT / "tools"))
    try:
        from generate_eval_set import generate_eval_set

        cases = generate_eval_set(8, seed=0)
        expanded_cases = generate_eval_set(12, seed=0)
        eval_path = PROJECT_ROOT / "evals" / "eval-set.jsonl"
        checked_lines = eval_path.read_text(encoding="utf-8").splitlines()
        checked = [json.loads(line) for line in checked_lines if line.strip()]
        assert len(checked) == len(cases) == 8
        assert {case["name"] for case in checked} == {case["name"] for case in cases}
        assert len(expanded_cases) == 12
        assert len({case["name"] for case in expanded_cases[:8]}) == 8
    finally:
        sys.path.pop(0)


def test_new_agent_rejects_destination_outside_catalog() -> None:
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        try:
            create_agent("Outside Agent", temp)
        except ValueError as exc:
            assert "custom-m365-copilot-agent/" in str(exc)
        else:
            raise AssertionError("Outside-catalog destination was accepted")


def test_new_agent_cli_json_error_outside_catalog() -> None:
    script = PROJECT_ROOT / "tools" / "new_agent.py"
    with tempfile.TemporaryDirectory(dir="/tmp") as temp:
        result = subprocess.run(
            [
                sys.executable,
                str(script),
                "Outside CLI Agent",
                "--destination",
                temp,
                "--json",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert "custom-m365-copilot-agent/" in payload["error"]


def test_generate_eval_set_and_render_docs() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        output = Path(temp) / "eval-set.jsonl"
        result = write_eval_set(output, 3, seed=7)
        lines = output.read_text(encoding="utf-8").splitlines()
        assert result["count"] == 3
        assert len(lines) == 3
        assert all("expected_skill" in json.loads(line) for line in lines)
    overview = render_overview(PROJECT_ROOT)
    assert "- `state_bundle.py`" in overview


def test_architect_build_requirements_and_field_map_are_aligned() -> None:
    pyproject = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'requires = ["setuptools>=68"]' in pyproject

    field_map = (
        PROJECT_ROOT
        / "appPackage"
        / "agents"
        / "skills"
        / "manifest-author"
        / "references"
        / "field-map.md"
    ).read_text(encoding="utf-8")
    assert "`agent_skills`" in field_map
    assert '"folder"' in field_map
    assert "| `skills`" not in field_map

    template = json.loads(
        (
            PROJECT_ROOT
            / "appPackage"
            / "agents"
            / "skills"
            / "manifest-author"
            / "templates"
            / "declarative-agent.json"
        ).read_text(encoding="utf-8")
    )
    assert template["instructions"] != "instruction.txt"
    assert len(template["instructions"]) > 20
