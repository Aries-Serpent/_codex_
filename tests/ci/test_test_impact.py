"""Focused tests for changed-file test-impact routing."""

from __future__ import annotations

from scripts.ci.test_impact import route_files


def test_healing_lint_uses_changed_python_files_only(monkeypatch) -> None:
    from scripts.cognitive import healing_loop

    monkeypatch.setattr(
        healing_loop,
        "changed_files",
        lambda *_args, **_kwargs: ["src/codex/autonomy/doctor.py", "README.md"],
    )
    commands: list[list[str]] = []
    monkeypatch.setattr(
        healing_loop,
        "run_cmd",
        lambda command, **_kwargs: (commands.append(command) or 0, ""),
    )

    report = healing_loop.check_lint(repo_root=healing_loop.REPO_ROOT)

    assert report["status"] == "pass"
    assert commands == [["python", "-m", "ruff", "check", "src/codex/autonomy/doctor.py"]]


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


def test_unknown_files_route_to_small_smoke_set() -> None:
    report = route_files(["samples/unowned/change.bin"])

    assert report["components"] == ["unknown"]
    assert report["broad_suite_recommended"] is False
    assert len(report["primary_tests"]) <= 2
    assert report["primary_tests"] == [
        "tests/autonomy/test_dual_mode_control_plane.py",
        "tests/autonomy/test_dual_mode_state_db.py",
    ]
