from pathlib import Path

import pytest

from scripts.ci import session_event_store as ses
from scripts.ci.wec_workflow_registry import (
    validate_registry,
    wec_items,
    wec_merge_required,
    wec_never_check,
)


def _configure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ses, "SESSIONS_DIR", tmp_path / "sessions")
    monkeypatch.setattr(ses, "COMPATIBILITY_DIR", tmp_path / "compatibility")
    monkeypatch.setattr(
        ses, "PDA_COMPATIBILITY", tmp_path / "compatibility" / "pda_iterations.jsonl"
    )
    monkeypatch.setattr(
        ses, "ACCOUNTABILITY_COMPATIBILITY", tmp_path / "compatibility" / "accountability.md"
    )
    monkeypatch.setattr(ses, "CHANGELOG_COMPATIBILITY", tmp_path / "compatibility" / "CHANGELOG.md")
    monkeypatch.setattr(ses, "ROOT_CHANGELOG", tmp_path / "CHANGELOG.md")
    monkeypatch.setattr(ses, "LEGACY_PDA", tmp_path / "legacy_pda.jsonl")


def test_event_id_is_stable_across_timestamp_variants(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    sha = "a" * 40
    event, created = ses.seal_event(
        repository="Aries-Serpent/_codex_",
        pr_number="5958",
        branch="0D_base_",
        base_sha="b" * 40,
        head_sha=sha,
        kind="closeout",
        outcome="completed",
        summary="stable identity",
        timestamp="2026-12-24T10:00:00Z",
    )
    duplicate, duplicate_created = ses.seal_event(
        repository="Aries-Serpent/_codex_",
        pr_number="5958",
        branch="0D_base_",
        base_sha="b" * 40,
        head_sha=sha,
        kind="closeout",
        outcome="completed",
        summary="stable identity",
        timestamp="2026-12-24T11:00:00Z",
    )

    assert created is True
    assert duplicate_created is False
    assert duplicate["event_id"] == event["event_id"]
    assert duplicate["timestamp"] == "2026-12-24T10:00:00Z"


def test_duplicate_sealing_does_not_overwrite_event(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    kwargs = {
        "repository": "Aries-Serpent/_codex_",
        "pr_number": "5958",
        "branch": "0D_base_",
        "base_sha": "unknown",
        "head_sha": "c" * 40,
        "kind": "validate",
        "outcome": "pass",
        "summary": "focused validation",
    }
    first, created = ses.seal_event(**kwargs)
    second, duplicate_created = ses.seal_event(**kwargs)

    assert created is True
    assert duplicate_created is False
    assert first == second
    assert len(ses.load_events("5958")) == 1


def test_migrate_legacy_pda_is_idempotent_and_pr_scoped(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    legacy = (
        '{"timestamp":"2026-12-24T10:00:00Z","pr_number":5958,"git_sha":"'
        + "d" * 40
        + '","summary":"legacy 5958"}\n'
        '{"timestamp":"2026-12-24T10:01:00Z","pr_number":5957,"git_sha":"'
        + "e" * 40
        + '","summary":"legacy 5957"}\n'
    )
    ses.LEGACY_PDA.write_text(legacy, encoding="utf-8")

    first = ses.migrate_legacy_pda("5958")
    second = ses.migrate_legacy_pda("5958")

    assert first["created"] == 1
    assert second["created"] == 0
    assert second["existing"] == 1
    assert len(ses.load_events("5958")) == 1
    assert not any(str(event.get("pr_number")) == "5957" for event in ses.load_events("5958"))


def test_changelog_renderer_updates_root_unreleased_once(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    ses.ROOT_CHANGELOG.write_text(
        "# Changelog\n\n## [Unreleased]\n\n## [1.0.0]\n- Initial release\n",
        encoding="utf-8",
    )
    ses.seal_event(
        repository="Aries-Serpent/_codex_",
        pr_number="6007",
        branch="copilot/dual-mode",
        base_sha="unknown",
        head_sha="a" * 40,
        kind="closeout",
        outcome="completed",
        summary="Rendered dual-mode closeout evidence",
        validation={"req5": True},
    )

    ses.render_compatibility_views("6007")
    ses.render_compatibility_views("6007")
    rendered = ses.ROOT_CHANGELOG.read_text(encoding="utf-8")
    accountability = ses.ACCOUNTABILITY_COMPATIBILITY.read_text(encoding="utf-8")

    assert accountability.endswith("\n") and not accountability.endswith("\n\n")
    assert rendered.count("### Fixed (canonical session evidence — PR #6007)") == 1
    assert "PR #6007" not in rendered.split("## [1.0.0]", 1)[1]
    assert "Rendered dual-mode closeout evidence" in rendered


def test_changelog_renderer_does_not_fallback_without_req5_event(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    original = "# Changelog\n\n## [Unreleased]\n\n## [1.0.0]\n- Initial release\n"
    ses.ROOT_CHANGELOG.write_text(original, encoding="utf-8")
    ses.seal_event(
        repository="Aries-Serpent/_codex_",
        pr_number="6007",
        branch="copilot/dual-mode",
        base_sha="unknown",
        head_sha="b" * 40,
        kind="validate",
        outcome="pass",
        summary="must not render without req5",
    )

    ses.render_changelog_compatibility("6007")

    assert ses.ROOT_CHANGELOG.read_text(encoding="utf-8") == original


def test_parallel_pr_events_do_not_leak_into_other_views(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    ses.seal_event(
        repository="Aries-Serpent/_codex_",
        pr_number="5958",
        branch="0D_base_",
        base_sha="unknown",
        head_sha="1" * 40,
        kind="closeout",
        outcome="completed",
        summary="PR 5958 only",
    )
    ses.seal_event(
        repository="Aries-Serpent/_codex_",
        pr_number="5957",
        branch="0D_base_",
        base_sha="unknown",
        head_sha="2" * 40,
        kind="closeout",
        outcome="completed",
        summary="PR 5957 only",
    )

    ses.render_pda_compatibility("5958")
    rendered = ses.PDA_COMPATIBILITY.read_text(encoding="utf-8")
    assert '"pr_number": 5958' in rendered
    assert '"pr_number": 5957' not in rendered


def test_closeout_status_and_verification_are_pr_scoped(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    ses.seal_event(
        repository="Aries-Serpent/_codex_",
        pr_number="5958",
        branch="0D_base_",
        base_sha="a" * 40,
        head_sha="b" * 40,
        kind="closeout",
        outcome="completed",
        summary="closeout ready",
        validation={"req4": True, "req5": True, "pda_date": "2026-12-24"},
    )

    status = ses.closeout_status("5958")
    verified = ses.verify_closeout("5958", "b" * 40)

    assert status["ok"] is True
    assert status["event_count"] == 1
    assert verified["ok"] is True
    assert verified["accountability_ready"] is True
    assert verified["changelog_ready"] is True
    assert verified["pda_ready"] is True


def test_verify_closeout_rejects_wrong_pr_and_head(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    ses.seal_event(
        repository="Aries-Serpent/_codex_",
        pr_number="5958",
        branch="0D_base_",
        base_sha="a" * 40,
        head_sha="b" * 40,
        kind="closeout",
        outcome="completed",
        summary="closeout ready",
    )

    assert ses.verify_closeout("5957", "b" * 40)["ok"] is False
    assert ses.verify_closeout("5958", "c" * 40)["ok"] is False


def test_malformed_sha_is_rejected_but_exact_sha_is_accepted(tmp_path, monkeypatch):
    _configure(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match="Invalid head_sha"):
        ses.seal_event(
            repository="Aries-Serpent/_codex_",
            pr_number="5958",
            branch="0D_base_",
            base_sha="unknown",
            head_sha="definitely-stale",
            kind="closeout",
            outcome="completed",
            summary="invalid SHA",
        )

    event, created = ses.seal_event(
        repository="Aries-Serpent/_codex_",
        pr_number="5958",
        branch="0D_base_",
        base_sha="unknown",
        head_sha="f" * 40,
        kind="closeout",
        outcome="completed",
        summary="exact SHA",
    )
    assert created is True
    assert event["head_sha"] == "f" * 40


def test_wec_registry_is_unique_and_non_empty():
    items = wec_items()
    names = [filename for filename, _, _ in items]

    assert len(items) == len(set(names))
    assert validate_registry()["valid"] is True
    assert {
        "deferral-language-gate.yml",
        "agent-auth-delegation.yml",
        "workflow-execution-gate.yml",
        "cost-gate.yml",
    }.issubset(names)
    assert wec_never_check().isdisjoint(wec_merge_required())
