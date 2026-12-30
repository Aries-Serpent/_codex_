"""
Test Docs Links Audit

Test module for docs links audit.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "codex_tests_docs_links_audit",
    _ROOT / "analysis" / "tests_docs_links_audit.py",
)
if _SPEC is None or _SPEC.loader is None:
    raise RuntimeError("could not load docs links audit implementation")
_DOCS_AUDIT = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _DOCS_AUDIT
_SPEC.loader.exec_module(_DOCS_AUDIT)
run_audit = _DOCS_AUDIT.run_audit
_validate_coverage_gate = _DOCS_AUDIT._validate_coverage_gate


def _write_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_audit_flags_missing_nav_and_links(tmp_path: Path) -> None:
    repo = tmp_path
    docs = repo / "docs"

    _write_file(
        repo / "configs" / "development" / "pytest.ini", """[pytest]\naddopts = -q --cov=src\n"""
    )
    _write_file(
        repo / "mkdocs.yml",
        """
site_name: Example
nav:
  - Home: index.md
  - Guide: guide.md
""".strip(),
    )
    _write_file(
        docs / "index.md",
        """
# Home

See the [guide](guide.md) for details.

Tests reference: tests/unit/test_example.py
""".strip(),
    )
    # The guide document is intentionally missing to trigger detection.

    payload = run_audit(repo)

    assert (
        payload["pytest_ini"]
        == "replace --cov=src with --cov=src/codex_ml in configs/development/pytest.ini"
    ), "Condition must be true"
    assert "docs/index.md" in payload["mkdocs_nav"], "Condition must be true"
    assert "docs/guide.md" in payload["mkdocs_nav"], "Condition must be true"

    broken = {(item["source"], item["target"]) for item in payload["broken_links"]}
    assert ("docs/index.md", "guide.md") in broken
    assert ("mkdocs.yml", "docs/guide.md") in broken

    assert payload["missing_tests"] == ["tests/unit/test_example.py"], "Condition must be true"


def test_audit_coverage_gate_accepts_canonical_34(tmp_path: Path) -> None:
    repo = tmp_path
    _write_file(repo / "README.md", "Coverage baseline is 34%\n")
    _write_file(repo / "docs" / "governance" / "CONTRIBUTING.md", "Minimum coverage gate: 34%\n")
    _write_file(
        repo / "configs" / "development" / "pytest.ini",
        "[pytest]\naddopts = -q --cov-fail-under=34\n",
    )
    _write_file(repo / "configs" / "development" / "Makefile", "pytest --cov-fail-under=34\n")
    _write_file(repo / "configs" / "development" / "noxfile.py", 'DEFAULT_COVERAGE_FLOOR = "34"\n')

    payload = _validate_coverage_gate(repo)

    assert payload["passed"] is True


def test_audit_coverage_gate_rejects_35_prose(tmp_path: Path) -> None:
    repo = tmp_path
    _write_file(repo / "README.md", "Minimum coverage gate: 3.5%\n")

    payload = _validate_coverage_gate(repo)

    assert payload["passed"] is False


def test_audit_succeeds_when_everything_present(tmp_path: Path) -> None:
    repo = tmp_path
    docs = repo / "docs"

    _write_file(
        repo / "configs" / "development" / "pytest.ini",
        """[pytest]\naddopts = -q --cov=src/codex_ml\n""",
    )
    _write_file(
        repo / "mkdocs.yml",
        """
site_name: Example
nav:
  - Home: index.md
  - Guide: guide.md
""".strip(),
    )
    _write_file(
        docs / "index.md",
        """
# Home

See the [guide](guide.md) for details.

Tests reference: tests/unit/test_example.py
""".strip(),
    )
    _write_file(docs / "guide.md", "# Guide\n")
    _write_file(repo / "tests" / "unit" / "test_example.py", "def test_example():\n    pass\n")

    payload = run_audit(repo)

    assert payload["pytest_ini"] is None, "Condition must be true"
    assert payload["broken_links"] == [], "Condition must be true"
    assert payload["missing_tests"] == [], "Condition must be true"

    # Ensure the output can be serialised (matches CLI behaviour).
    json.dumps(payload)
