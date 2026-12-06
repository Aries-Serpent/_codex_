"""Maintainer extra and entrypoint packaging tests."""

from __future__ import annotations

import tomllib
from pathlib import Path

from codex_ml import maintainer_cli


ROOT = Path(__file__).resolve().parents[2]


def test_maintainer_extra_is_declared() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    extras = data["project"]["optional-dependencies"]

    assert "maintainer" in extras
    assert any("PyGithub" in dependency for dependency in extras["maintainer"])


def test_maintainer_entrypoints_declared() -> None:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    scripts = data["project"]["scripts"]

    assert scripts["codex-maintainer"] == "codex_ml.maintainer_cli:main"
    assert scripts["codex-chronicle"] == "aries_serpent_core.cli:main"
    assert scripts["codex-exact-watch"] == "codex_ml.maintainer_exact_watch:main"
    assert scripts["codex-test-impact"] == "codex_ml.maintainer_test_impact:main"
    assert scripts["codex-mcp-health"] == "codex_ml.maintainer_mcp_health:main"


def test_maintainer_cli_help(capsys) -> None:
    try:
        maintainer_cli.main(["--help"])
    except SystemExit as exc:
        assert exc.code == 0

    output = capsys.readouterr().out
    assert "mission-preflight" in output
    assert "merge-campaign" in output
