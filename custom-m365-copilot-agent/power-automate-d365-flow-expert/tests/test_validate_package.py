from __future__ import annotations

import tempfile
from pathlib import Path

from tools.build_package import build_app_package, build_standalone_skill
from tools.validate_package import (
    FORBIDDEN_STANDALONE_PATTERNS,
    contains_forbidden_url,
    validate_package,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_official_documentation_urls_are_allowed_and_private_urls_are_rejected() -> None:
    for url in (
        "https://learn.microsoft.com/en-us/purview/dlp",
        "https://developer.microsoft.com/en-us/microsoft-365",
        "https://support.microsoft.com/help/example",
        "https://techcommunity.microsoft.com/t5/example",
    ):
        assert not any(pattern.search(url) for pattern in FORBIDDEN_STANDALONE_PATTERNS)

    for url in (
        "https://evil.example/exfiltrate",
        "http://insecure.example/path",
        "https://10.0.0.1/private",
        "https://learn.microsoft.com.evil.example/path",
        "https://learn.microsoft.com@evil.example/path",
    ):
        assert contains_forbidden_url(url)


def test_validate_source_layout() -> None:
    result = validate_package(PROJECT_ROOT / "appPackage")

    assert result["ok"] is True, result["findings"]


def test_validate_built_app_and_standalone_packages() -> None:
    with tempfile.TemporaryDirectory(dir=PROJECT_ROOT) as temp:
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
