"""Focused tests for changed-file test-impact routing."""

from __future__ import annotations

from scripts.ci.test_impact import route_files


def test_routes_python_ml_and_ci_files() -> None:
    report = route_files([
        "src/codex_ml/metrics/text.py",
        "scripts/ci/mission_preflight.py",
    ])

    assert "python_ml" in report["components"]
    assert "ci_tooling" in report["components"]
    assert any("tests/codex_ml" in item for item in report["primary_tests"])
    assert any("tests/ci" in item for item in report["primary_tests"])


def test_routes_frontend_and_workflow_files() -> None:
    report = route_files([
        "cognitive_app/src/App.tsx",
        ".github/workflows/ci.yml",
    ])

    assert "frontend" in report["components"]
    assert "workflow" in report["components"]
    assert any("typecheck" in item for item in report["frontend"])
    assert any("actionlint" in item for item in report["workflow"])


def test_unknown_files_recommend_broad_suite() -> None:
    report = route_files(["samples/unowned/change.bin"])

    assert report["broad_suite_recommended"] is True
    assert report["cost_class"] == "low"
