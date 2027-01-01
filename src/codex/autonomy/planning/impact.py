"""Conservative changed-file routing for focused autonomous verification."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Iterable, Sequence

COMPONENT_MAP: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("src/codex/autonomy/doctor.py", "autonomy_doctor", ("tests/autonomy/test_dual_mode_doctor_cli.py",)),
    ("src/codex/autonomy/gates.py", "autonomy_gates", ("tests/autonomy/test_dual_mode_gates.py",)),
    ("src/codex/autonomy/state_db.py", "autonomy_memory", ("tests/autonomy/test_dual_mode_state_db.py",)),
    ("src/codex/autonomy/worktree.py", "autonomy_execution", ("tests/autonomy/test_dual_mode_worktree.py",)),
    ("src/codex/autonomy/patch_engine.py", "autonomy_execution", ("tests/autonomy/test_dual_mode_worktree.py",)),
    ("src/codex/autonomy/provider.py", "autonomy_provider", ("tests/autonomy/test_dual_mode_provider.py",)),
    ("src/codex/autonomy/control_plane.py", "autonomy_governance", ("tests/autonomy/test_dual_mode_control_plane.py",)),
    ("src/codex/autonomy/planning/candidates.py", "autonomy_planning", ("tests/autonomy/test_candidate_pool.py", "tests/autonomy/test_dual_mode_control_plane.py")),
    ("src/codex/autonomy/cli.py", "autonomy_cli", ("tests/autonomy/test_dual_mode_doctor_cli.py", "tests/autonomy/test_engine.py")),
    ("src/codex/autonomy/", "autonomy", ("tests/autonomy/test_dual_mode_control_plane.py", "tests/autonomy/test_engine.py")),
    ("src/codex_ml/", "python_ml", ("tests/codex_ml",)),
    ("src/codex/", "python_core", ("tests/codex",)),
    ("src/cognitive_brain/", "cognitive_brain", ("tests/cognitive_brain", "tests/cognitive")),
    ("src/aries_serpent_core/", "core", ("tests/aries_serpent_core",)),
    ("scripts/ci/", "ci_tooling", ("tests/ci",)),
    (".github/workflows/", "workflow", ("tests/ci",)),
    (".github/agents/", "agents", ("tests/ci",)),
    ("cognitive_app/", "frontend", ("cognitive_app/tests",)),
    ("copilot/extension/", "extension", ("copilot/extension/tests",)),
    ("tests/", "tests", ()),
    ("packages/cognitive_sdk/", "cognitive_sdk", ("packages/cognitive_sdk/tests",)),
    ("scripts/archive/", "archive", ("tests/archive",)),
    ("scripts/cognitive/", "cognitive_tooling", ("tests/autonomy",)),
)

FALLBACK_TESTS = (
    "tests/autonomy/test_dual_mode_control_plane.py",
    "tests/autonomy/test_dual_mode_state_db.py",
)


def _run_git(repo_root: Path, arguments: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *arguments],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )


def changed_files(
    repo_root: str | Path,
    base: str | None = None,
    head: str | None = None,
    explicit: Iterable[str] | None = None,
) -> list[str]:
    """Return normalized changed paths without reading generated session state."""

    if explicit:
        return sorted({path.strip().replace("\\", "/") for path in explicit if path.strip()})
    root = Path(repo_root).resolve()
    if base and head:
        result = _run_git(root, ["diff", "--name-only", base, head])
        if result.returncode == 0:
            return sorted(
                {line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()}
            )
    result = _run_git(root, ["diff", "--name-only", "HEAD"])
    if result.returncode != 0:
        return []
    staged = _run_git(root, ["diff", "--cached", "--name-only", "HEAD"])
    untracked = _run_git(root, ["ls-files", "--others", "--exclude-standard"])
    values = {
        line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()
    }
    if staged.returncode == 0:
        values.update(
            line.strip().replace("\\", "/")
            for line in staged.stdout.splitlines()
            if line.strip()
        )
    if untracked.returncode == 0:
        values.update(
            line.strip().replace("\\", "/")
            for line in untracked.stdout.splitlines()
            if line.strip()
        )
    return sorted(values)


def route_files(files: Iterable[str]) -> dict[str, object]:
    """Route changed files to a bounded package/component validation set."""

    normalized = sorted({path.strip().replace("\\", "/") for path in files if path.strip()})
    primary_tests: list[str] = []
    lint: list[str] = ["git diff --check"]
    typecheck: list[str] = []
    security: list[str] = []
    workflow: list[str] = []
    frontend: list[str] = []
    package: list[str] = []
    components: set[str] = set()
    python_files = [path for path in normalized if path.endswith(".py")]
    if python_files:
        lint.extend(("python compileall for changed Python files", "ruff check changed Python files"))

    for path in normalized:
        matched = False
        for prefix, component, tests in COMPONENT_MAP:
            if path == prefix or path.startswith(prefix):
                matched = True
                components.add(component)
                if component == "tests" and path.endswith(".py"):
                    primary_tests.append(path)
                else:
                    primary_tests.extend(tests)
                break
        if not matched:
            components.add("unknown")

    if "python_ml" in components:
        typecheck.append("mypy src/codex_ml -config-file mypy.ini")
        security.append("bandit -q -r src/codex_ml")
    if any(component in components for component in ("python_core", "autonomy", "autonomy_cli", "autonomy_gates", "autonomy_memory", "autonomy_execution", "autonomy_provider", "autonomy_governance", "autonomy_doctor")):
        typecheck.append("mypy changed autonomy modules")
    if "core" in components:
        lint.append("ruff check changed aries_serpent_core files")
    if "ci_tooling" in components or "workflow" in components:
        lint.append("ruff check changed CI files")
        security.append("python scripts/ci/github_auth_preflight.py --help")
    if "workflow" in components:
        workflow.extend(("yamllint changed workflows", "actionlint changed workflows"))
    if "frontend" in components:
        frontend.extend((
            "frontend typecheck: node cognitive_app/node_modules/typescript/bin/tsc --noEmit",
            "npm run build",
        ))
    if "extension" in components:
        package.append("npm lockfile validation in copilot/extension")
    if "cognitive_sdk" in components:
        package.append("python -m pytest packages/cognitive_sdk/tests")
    if "archive" in components:
        primary_tests.append("tests/archive")

    routed = list(dict.fromkeys(primary_tests))
    if not routed or "unknown" in components:
        routed = sorted(set(routed) | set(FALLBACK_TESTS))
    return {
        "changed_files": normalized,
        "components": sorted(components),
        "primary_tests": sorted(set(routed)),
        "lint": sorted(set(lint)),
        "typecheck": sorted(set(typecheck)),
        "security": sorted(set(security)),
        "workflow": sorted(set(workflow)),
        "frontend": sorted(set(frontend)),
        "package": sorted(set(package)),
        "broad_suite_recommended": False,
        "cost_class": "low" if len(normalized) <= 5 else "medium" if len(normalized) <= 20 else "high",
    }
