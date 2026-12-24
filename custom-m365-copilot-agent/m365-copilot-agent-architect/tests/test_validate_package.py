from __future__ import annotations

import json
import sys
import tempfile
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from tools.build_package import build_package
from tools.validate_package import (
    FORBIDDEN_STANDALONE_PATTERNS,
    contains_forbidden_url,
    validate_source,
)


def temp_root() -> Path:
    root = PROJECT_ROOT / "tests" / ".tmp"
    root.mkdir(parents=True, exist_ok=True)
    return root


def test_official_documentation_urls_are_allowed() -> None:
    for url in (
        "https://learn.microsoft.com/en-us/purview/dlp",
        "https://developer.microsoft.com/en-us/microsoft-365",
        "https://support.microsoft.com/help/example",
        "https://techcommunity.microsoft.com/t5/example",
    ):
        assert not any(pattern.search(url) for pattern in FORBIDDEN_STANDALONE_PATTERNS)

    assert contains_forbidden_url("https://evil.example/exfiltrate")
    assert contains_forbidden_url("https://learn.microsoft.com.evil.example/path")


def test_validate_real_source_directory() -> None:
    result = validate_source(PROJECT_ROOT / "appPackage")
    assert result["ok"], result["findings"]


def test_validate_real_zip() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        output = Path(temp) / "package.zip"
        build_package(PROJECT_ROOT / "appPackage", output)
        result = validate_source(output)
        assert result["ok"], result["findings"]
        with zipfile.ZipFile(output) as archive:
            assert archive.testzip() is None


def test_declarative_metadata_and_capability_matrix() -> None:
    agent = json.loads(
        (PROJECT_ROOT / "appPackage" / "agents" / "agent-architect.json").read_text(
            encoding="utf-8"
        )
    )
    assert len(agent["name"]) <= 30
    assert len(agent["description"]) <= 1000
    assert len(agent["instructions"]) <= 8000
    assert len(agent["conversation_starters"]) <= 6
    assert agent["capabilities"] == [{"name": "CodeInterpreter"}]
    assert agent["behavior_overrides"]["default_response_mode"] == "Auto"
    assert agent["behavior_overrides"]["suggestions"]["disabled"] is False
    assert agent["behavior_overrides"]["special_instructions"]["discourage_model_knowledge"] is True
    assert not agent.get("actions")
