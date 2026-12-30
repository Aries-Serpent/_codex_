#!/usr/bin/env python3
"""
Validate Coverage Gates

Purpose:
    Validates coverage_gates

Usage:
    python scripts/validate_coverage_gates.py [options]

    Examples:
    $ python scripts/validate_coverage_gates.py --help

Arguments:
    [To be documented]

Environment Variables:
    [To be documented]

Dependencies:
    [To be documented]

Exit Codes:
    0: Success
    1: Error

Author: Codex Team
Last Updated: 2026-01-16
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


import re
import sys
from pathlib import Path

COVERAGE_PATTERN = r"--cov-fail-under=34"
CANONICAL_COVERAGE_PATTERN = r"fail_under\s*=\s*34"
STALE_COVERAGE_PATTERN = r"(?:--cov-fail-under|fail_under\s*=)\s*=?\s*3\.5"

GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
RESET = "\033[0m"

_EXPLICIT_COV_FAIL_UNDER = re.compile(
    r"--cov-fail-under\s*=\s*[\"']?([0-9]+(?:\.[0-9]+)?)[\"']?",
)
_EXPLICIT_FAIL_UNDER = re.compile(
    r"\bfail_under\s*=\s*[\"']?([0-9]+(?:\.[0-9]+)?)[\"']?",
)
_EXPLICIT_NAMED_FLOOR = re.compile(
    r"\b(?:DEFAULT_COVERAGE_FLOOR|DEFAULT_FAIL_UNDER)\s*=[^\n]*?[\"']([0-9]+(?:\.[0-9]+)?)[\"']",
)
_PROSE_COVERAGE_35 = re.compile(
    r"(?:minimum[^\n]*coverage[^\n]*|coverage[^\n]*baseline[^\n]*|coverage[^\n]*floor[^\n]*)3\.5%?",
    re.I,
)


def _explicit_coverage_values(content: str) -> list[float]:
    content = "\n".join(line.split("#", 1)[0] for line in content.splitlines())
    values: list[float] = []
    for pattern in (
        _EXPLICIT_COV_FAIL_UNDER,
        _EXPLICIT_FAIL_UNDER,
        _EXPLICIT_NAMED_FLOOR,
    ):
        values.extend(float(match) for match in pattern.findall(content))
    return values


def _colour(message: str, colour: str) -> str:
    """Wrap ``message`` in ANSI colour codes when stdout is a TTY."""

    if not sys.stdout.isatty():  # pragma: no cover - branch depends on runtime
        return message
    return f"{colour}{message}{RESET}"


def _read_text(path: Path) -> str | None:
    """Best-effort helper that returns the file contents or ``None``."""

    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as e:
        error_type = type(e).__name__
        logger.debug("FileNotFoundError: <ERROR_TYPE>")
        logger.warning("FileNotFoundError: <ERROR_TYPE>", exc_info=True)
        return None
    except OSError as exc:  # pragma: no cover - filesystem errors are uncommon
        return f"<error: {exc}>"


def check_file(filepath: Path, pattern: str = COVERAGE_PATTERN) -> tuple[bool, str]:
    """Check if ``filepath`` contains the coverage gate pattern.

    Returns a tuple ``(found, snippet_or_error)``.  When the pattern is missing
    the second element holds either ``"<missing>"`` or an error detail if the
    file could not be read.
    """

    content = _read_text(filepath)
    if content is None:
        return False, f"File not found: {filepath.as_posix()}"
    if content.startswith("<error:"):
        return False, content

    matches = list(re.finditer(pattern, content))
    if not matches:
        return False, "<missing>"

    match = matches[0]
    start = max(0, match.start() - 40)
    end = min(len(content), match.end() + 40)
    snippet = content[start:end].strip()
    return True, snippet


def check_governed_file(filepath: Path) -> tuple[bool, str]:
    """Validate the canonical floor and reject stale 3.5 overrides."""

    content = _read_text(filepath)
    if content is None:
        return False, f"File not found: {filepath.as_posix()}"
    if content.startswith("<error:"):
        return False, content
    if re.search(STALE_COVERAGE_PATTERN, content) or _PROSE_COVERAGE_35.search(content):
        return False, "stale 3.5 coverage override"
    if re.search(r"--cov-fail-under\s*=\s*0(?:\b|\D)", content) and re.search(
        r"(?:ml-slow-aggregate|coverage shard|aggregate unit coverage)",
        content,
        re.I,
    ):
        return True, "aggregation-only reporting workflow"
    explicit_values = _explicit_coverage_values(content)
    if any(value != 34.0 for value in explicit_values):
        return False, "coverage override is not the canonical 34% floor"
    if filepath == Path("pyproject.toml"):
        return (
            bool(re.search(CANONICAL_COVERAGE_PATTERN, content)),
            "canonical fail_under=34" if explicit_values else "<missing canonical floor>",
        )
    if filepath == Path("configs/development/noxfile.py"):
        return (
            bool(explicit_values and all(value == 34.0 for value in explicit_values)),
            "noxfile coverage floor=34",
        )
    if filepath in {
        Path("configs/development/pytest.ini"),
        Path("configs/development/Makefile"),
    }:
        if re.search(COVERAGE_PATTERN, content) or re.search(CANONICAL_COVERAGE_PATTERN, content):
            return True, "explicit canonical coverage floor"
        return False, "coverage configuration is missing --cov-fail-under=34"
    if filepath.suffix.lower() == ".md":
        lower = content.lower()
        if re.search(r"(?:coverage|cov-fail|fail_under)", lower):
            if not re.search(r"(?:coverage|cov).{0,40}34|34.{0,40}(?:coverage|cov)", lower):
                return False, "markdown coverage requirement must state 34%"
    if explicit_values:
        return True, "explicit canonical coverage floor"
    return True, "no explicit override; canonical pyproject floor applies"


def _gather_workflow_files(workflow_dir: Path) -> list[Path]:
    if not workflow_dir.exists():
        return []
    files: list[Path] = []
    for pattern in ("*.yml", "*.yaml"):
        files.extend(sorted(workflow_dir.glob(pattern)))
    return files


def validate_coverage_gates() -> int:
    """Validate coverage gates in all required files.

    Returns:
        0 if all checks pass, 1 if any fail
    """

    files_to_check: list[Path] = [
        Path("pyproject.toml"),
        Path("README.md"),
        Path("docs/governance/CONTRIBUTING.md"),
        Path("configs/development/pytest.ini"),
        Path("configs/development/Makefile"),
        Path("configs/development/noxfile.py"),
    ]

    workflow_dir = Path(".github/workflows")
    files_to_check.extend(_gather_workflow_files(workflow_dir))

    results: list[dict[str, object]] = []
    failures: list[Path] = []

    for filepath in files_to_check:
        found, snippet = check_governed_file(filepath)
        results.append(
            {
                "file": filepath.as_posix(),
                "found": found,
                "snippet": snippet,
            }
        )

        if found:
            snippet_preview = snippet.replace("\n", " ")[:80]
            print(
                _colour(
                    f"✅ {filepath.as_posix()}\n   Found: {snippet_preview}",
                    GREEN,
                )
            )
        else:
            detail = snippet if snippet != "<missing>" else "Add --cov-fail-under=34"
            print(
                _colour(
                    f"❌ {filepath.as_posix()}\n   {detail}",
                    RED,
                )
            )
            failures.append(filepath)

    print("\n" + "=" * 60)
    print("Coverage Gate Validation Summary")
    print("=" * 60)
    print(f"Files checked: {len(results)}")
    print(
        _colour(
            f"✅ Passed: {len(results) - len(failures)}",
            GREEN if not failures else YELLOW,
        )
    )
    print(_colour(f"❌ Failed: {len(failures)}", RED if failures else GREEN))

    if failures:
        print("\nFailed files:")
        for missing in failures:
            print(f"  - {missing.as_posix()}")
        print(
            _colour(
                "\nTip: add '--cov-fail-under=34' to the pytest invocation in the files above.",
                YELLOW,
            )
        )
        return 1

    print(_colour("\n✅ All coverage gates validated!", GREEN))
    return 0


if __name__ == "__main__":
    sys.exit(validate_coverage_gates())
