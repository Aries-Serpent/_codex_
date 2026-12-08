from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from tools.resolve_manifest_paths import resolve_app_manifest


def temp_root() -> Path:
    root = PROJECT_ROOT / "tests" / ".tmp"
    root.mkdir(parents=True, exist_ok=True)
    return root


def test_resolve_real_app_manifest() -> None:
    result = resolve_app_manifest(PROJECT_ROOT / "appPackage" / "manifest.json")
    assert len(result["icons"]) == 2
    assert len(result["declarative_agents"]) == 1
    assert len(result["skills"]) == 8
    assert all(entry["exists"] for entries in result.values() for entry in entries)


def test_resolve_rejects_malformed_copilot_agents() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        source = Path(temp)
        app = source / "appPackage"
        app.mkdir()
        (app / "manifest.json").write_text(
            json.dumps(
                {
                    "icons": {"color": "missing.png", "outline": "missing-outline.png"},
                    "copilotAgents": ["not-a-mapping"],
                }
            ),
            encoding="utf-8",
        )
        result = resolve_app_manifest(app / "manifest.json")
        assert result["declarative_agents"] == []


def test_resolve_reports_missing_reference() -> None:
    with tempfile.TemporaryDirectory(dir=temp_root()) as temp:
        source = Path(temp)
        app = source / "appPackage"
        app.mkdir()
        (app / "manifest.json").write_text(
            json.dumps(
                {
                    "icons": {"color": "missing.png", "outline": "missing-outline.png"},
                    "localizationInfo": {"additionalLanguages": []},
                    "copilotAgents": {"declarativeAgents": []},
                }
            ),
            encoding="utf-8",
        )
        result = resolve_app_manifest(app / "manifest.json")
        assert all(not entry["exists"] for entry in result["icons"])
