"""Packaged changed-file test-impact router."""

from __future__ import annotations

import argparse
import json
import subprocess


def get_changed_files(base: str | None, head: str | None, explicit: list[str] | None) -> list[str]:
    if explicit:
        return sorted({item.strip() for item in explicit if item.strip()})
    if base and head:
        proc = subprocess.run(["git", "diff", "--name-only", base, head], capture_output=True, text=True, check=False)
        if proc.returncode == 0:
            return sorted({line.strip() for line in proc.stdout.splitlines() if line.strip()})
    proc = subprocess.run(["git", "diff", "--name-only", "HEAD"], capture_output=True, text=True, check=False)
    if proc.returncode == 0:
        return sorted({line.strip() for line in proc.stdout.splitlines() if line.strip()})
    return []


def route(files: list[str]) -> dict[str, object]:
    primary_tests: list[str] = []
    lint: list[str] = ["git diff --check"]
    typecheck: list[str] = []
    security: list[str] = []
    workflow: list[str] = []
    frontend: list[str] = []
    package: list[str] = []
    components: set[str] = set()

    for path in files:
        matched = False
        if path.startswith("src/codex_ml/"):
            components.add("python_ml")
            primary_tests.append("tests/codex_ml")
            matched = True
        if path.startswith("src/codex/"):
            components.add("python_core")
            primary_tests.append("tests/codex")
            matched = True
        if path.startswith("src/cognitive_brain/"):
            components.add("cognitive_brain")
            primary_tests.append("tests/cognitive_brain")
            matched = True
        if path.startswith("src/aries_serpent_core/"):
            components.add("core")
            primary_tests.append("tests")
            matched = True
        if path.startswith("scripts/ci/"):
            components.add("ci_tooling")
            primary_tests.append("tests/ci")
            matched = True
        if path.startswith(".github/workflows/"):
            components.add("workflow")
            workflow.extend(["yamllint --strict <changed-workflows>", "actionlint <changed-workflows>"])
            matched = True
        if path.startswith("cognitive_app/"):
            components.add("frontend")
            frontend.append("node cognitive_app/node_modules/typescript/bin/tsc --noEmit")
            matched = True
        if path.startswith("copilot/extension/"):
            components.add("extension")
            package.append("validate copilot/extension package-lock")
            matched = True
        if path.startswith("tests/"):
            components.add("tests")
            primary_tests.append(path)
            matched = True
        if path.startswith("packages/cognitive_sdk/"):
            components.add("cognitive_sdk")
            package.append("python -m pytest packages/cognitive_sdk/tests")
            matched = True
        if not matched:
            components.add("unknown")

    if "python_ml" in components:
        lint.append("ruff check src/codex_ml tests/codex_ml")
        typecheck.append("mypy src/codex_ml -config-file mypy.ini")
        security.append("bandit -q -r src/codex_ml")
    if "ci_tooling" in components:
        lint.append("ruff check scripts/ci tests/ci")

    if not primary_tests:
        primary_tests = ["pytest -q --tb=short tests/ci/test_mission_preflight.py tests/ci/test_merge_campaign.py tests/ci/test_copilot_merge_gate.py"]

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
        "broad_suite_recommended": "unknown" in components or not files,
        "cost_class": "low" if len(files) <= 5 else "medium" if len(files) <= 20 else "high",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="codex-test-impact", description="Changed-file test impact")
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument("--changed-file", action="append", dest="changed_files")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    files = get_changed_files(args.base, args.head, args.changed_files)
    report = route(files)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
