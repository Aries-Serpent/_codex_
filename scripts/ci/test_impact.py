#!/usr/bin/env python3
"""Map changed repository files to a small high-confidence validation set."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]

COMPONENT_MAP = (
    ("src/codex_ml/", "python_ml", ("tests/codex_ml", "tests/test_*")),
    ("src/codex/", "python_core", ("tests/codex", "tests/test_*")),
    ("src/cognitive_brain/", "cognitive_brain", ("tests/cognitive_brain", "tests/cognitive")),
    ("src/aries_serpent_core/", "core", ("tests",)),
    ("scripts/ci/", "ci_tooling", ("tests/ci",)),
    (".github/workflows/", "workflow", ("tests/ci",)),
    (".github/agents/", "agents", ("tests/ci", ".github/agents/**/tests")),
    ("cognitive_app/", "frontend", ("cognitive_app/tests", "frontend typecheck")),
    ("copilot/extension/", "extension", ("copilot/extension/tests", "copilot/extension npm test")),
    ("tests/", "tests", ("same changed test module",)),
    ("packages/cognitive_sdk/", "cognitive_sdk", ("packages/cognitive_sdk/tests",)),
    ("scripts/archive/", "archive", ("tests/archive",)),
)


def changed_files(base: str | None = None, head: str | None = None, explicit: Iterable[str] | None = None) -> list[str]:
    if explicit:
        return sorted({path.strip().replace("\\", "/") for path in explicit if path.strip()})
    if base and head:
        result = subprocess.run(
            ["git", "diff", "--name-only", base, head],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            return sorted({line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip()})
    result = subprocess.run(
        ["git", "diff", "--name-only", "HEAD"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        staged = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "HEAD"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        names = set(line.strip().replace("\\", "/") for line in result.stdout.splitlines() if line.strip())
        if staged.returncode == 0:
            names.update(line.strip().replace("\\", "/") for line in staged.stdout.splitlines() if line.strip())
        return sorted(names)
    return []


def route_files(files: Iterable[str]) -> dict[str, object]:
    primary_tests: list[str] = []
    lint: list[str] = ["python compileall for changed Python files", "git diff --check"]
    typecheck: list[str] = []
    security: list[str] = []
    workflow: list[str] = []
    frontend: list[str] = []
    package: list[str] = []
    components: set[str] = set()

    for path in files:
        matched = False
        for prefix, component, tests in COMPONENT_MAP:
            if path.startswith(prefix) or (prefix.endswith("/") and prefix in path):
                matched = True
                components.add(component)
                for test in tests:
                    if test not in primary_tests:
                        primary_tests.append(test)
                break
        if not matched:
            components.add("unknown")

    if "python_ml" in components:
        lint.append("ruff check src/codex_ml tests/codex_ml")
        typecheck.append("mypy src/codex_ml -config-file mypy.ini")
        security.append("bandit -q -r src/codex_ml")
    if "python_core" in components:
        lint.append("ruff check src/codex")
        typecheck.append("mypy src/codex -config-file mypy.ini")
    if "cognitive_brain" in components:
        lint.append("ruff check src/cognitive_brain")
        primary_tests.append("tests/cognitive_brain")
    if "core" in components:
        lint.append("ruff check src/aries_serpent_core")
        primary_tests.append("tests/aries_serpent_core")
    if "ci_tooling" in components:
        lint.append("ruff check scripts/ci tests/ci")
        primary_tests.append("tests/ci")
        security.append("python scripts/ci/github_auth_preflight.py --help")
    if "workflow" in components:
        workflow.append("yamllint -c .yamllint.yml <changed-workflows>")
        workflow.append("actionlint <changed-workflows>")
        workflow.append("python scripts/ci/workflow_compliance_scan.py")
    if "frontend" in components:
        frontend.append("npm test or typecheck in cognitive_app")
        frontend.append("node cognitive_app/node_modules/typescript/bin/tsc --noEmit")
    if "extension" in components:
        package.append("npm lockfile validation in copilot/extension")
    if "cognitive_sdk" in components:
        package.append("python -m pytest packages/cognitive_sdk/tests")
    if "archive" in components:
        primary_tests.append("tests/archive")
    if "tests" in components:
        for path in files:
            if path.endswith(".py"):
                primary_tests.append(path)

    if not primary_tests:
        primary_tests = ["pytest -q --tb=short tests/ci/test_mission_preflight.py tests/ci/test_merge_campaign.py tests/ci/test_copilot_merge_gate.py"]

    broad_suite = not files or "unknown" in components
    cost_class = "low" if len(files) <= 5 and primary_tests else "medium" if len(files) <= 20 else "high"

    return {
        "changed_files": sorted(files),
        "components": sorted(components),
        "primary_tests": sorted(set(primary_tests)),
        "lint": sorted(set(lint)),
        "typecheck": sorted(set(typecheck)),
        "security": sorted(set(security)),
        "workflow": sorted(set(workflow)),
        "frontend": sorted(set(frontend)),
        "package": sorted(set(package)),
        "broad_suite_recommended": broad_suite,
        "cost_class": cost_class,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument("--changed-file", action="append", dest="changed_files")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    files = changed_files(args.base, args.head, args.changed_files)
    report = route_files(files)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
