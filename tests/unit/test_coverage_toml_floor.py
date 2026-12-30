"""
Test Coverage Toml Floor

Test module for coverage toml floor.

The root ``noxfile.py`` is a thin wrapper; the canonical session registry (and
``_toml_fail_under_from_str``) lives in ``configs/development/noxfile.py`` and is
exposed by the wrapper as ``noxfile._dev_noxfile``.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType


def _canonical_noxfile() -> ModuleType:
    import noxfile  # type: ignore

    return noxfile._dev_noxfile  # type: ignore[attr-defined]


def test_toml_fail_under_from_str_parses_valid_value() -> None:
    noxfile = _canonical_noxfile()

    text = """
    [tool.coverage.report]
    fail_under = 73
    """
    got = noxfile._toml_fail_under_from_str(text)  # type: ignore[attr-defined]
    assert got == "73", "got is not valid"


def test_toml_fail_under_from_str_absent_returns_none() -> None:
    noxfile = _canonical_noxfile()

    text = """
    [tool.coverage.report]
    show_missing = true
    """
    got = noxfile._toml_fail_under_from_str(text)  # type: ignore[attr-defined]
    assert got is None, "got is not valid"


def test_coverage_gate_validator_uses_canonical_floor(capsys) -> None:
    from scripts import validate_coverage_gates

    assert validate_coverage_gates.COVERAGE_PATTERN == r"--cov-fail-under=34"
    assert "3.5" not in validate_coverage_gates.COVERAGE_PATTERN
    assert validate_coverage_gates.validate_coverage_gates() == 0
    assert "Failed: 0" in capsys.readouterr().out


def test_aggregation_only_workflow_allows_zero_shard_floor(tmp_path) -> None:
    from scripts.validate_coverage_gates import check_governed_file

    workflow = tmp_path / "ml-tests.yml"
    workflow.write_text(
        "pytest tests/ --cov=src --cov-fail-under=0 --ml-slow-aggregate\n",
        encoding="utf-8",
    )

    found, detail = check_governed_file(workflow)
    assert found
    assert "aggregate" in detail.lower() or "report" in detail.lower()


def test_explicit_coverage_override_must_be_canonical(tmp_path) -> None:
    from scripts.validate_coverage_gates import check_governed_file

    lowered = tmp_path / "workflow.yml"
    lowered.write_text("--cov-fail-under=20\n", encoding="utf-8")
    found, detail = check_governed_file(lowered)
    assert not found
    assert "canonical 34%" in detail

    disabled = tmp_path / "pytest.ini"
    disabled.write_text("fail_under = 0\n", encoding="utf-8")
    found, detail = check_governed_file(disabled)
    assert not found
    assert "canonical 34%" in detail


def test_coverage_markdown_without_canonical_floor_is_rejected(tmp_path) -> None:
    from scripts.validate_coverage_gates import check_governed_file

    stale = tmp_path / "coverage.md"
    stale.write_text("Minimum coverage gate: 3.5%\n", encoding="utf-8")
    found, detail = check_governed_file(stale)
    assert not found
    assert "3.5" in detail


def test_nox_explicit_default_must_be_canonical(tmp_path) -> None:
    from scripts.validate_coverage_gates import check_governed_file

    noxfile = tmp_path / "noxfile.py"
    noxfile.write_text('DEFAULT_COVERAGE_FLOOR = float(os.getenv("CODEX_COV_FLOOR", "20"))\n')
    found, detail = check_governed_file(noxfile)
    assert not found
    assert "canonical 34%" in detail


def test_monitor_runtime_directory_is_gitignored() -> None:
    gitignore = Path(".gitignore").read_text(encoding="utf-8")
    assert ".codex/monitor/" in gitignore


def test_noxfile_default_is_canonical_floor() -> None:
    noxfile = _canonical_noxfile()
    assert float(noxfile.DEFAULT_COVERAGE_FLOOR) == 34.0


def test_toml_fail_under_from_str_non_int_returns_none() -> None:
    noxfile = _canonical_noxfile()

    text = """
    [tool.coverage.report]
    fail_under = "eighty"
    """
    got = noxfile._toml_fail_under_from_str(text)  # type: ignore[attr-defined]
    assert got is None, "got is not valid"
