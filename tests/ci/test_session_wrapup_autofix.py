import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.ci import session_event_store as ses
from scripts.ci import session_wrapup_autofix as swa


def _configure_event_store_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(ses, "SESSIONS_DIR", tmp_path / "sessions")
    monkeypatch.setattr(ses, "COMPATIBILITY_DIR", tmp_path / "compatibility")
    monkeypatch.setattr(
        ses, "PDA_COMPATIBILITY", tmp_path / "compatibility" / "pda_iterations.jsonl"
    )
    monkeypatch.setattr(
        ses, "ACCOUNTABILITY_COMPATIBILITY", tmp_path / "compatibility" / "accountability.md"
    )
    monkeypatch.setattr(ses, "CHANGELOG_COMPATIBILITY", tmp_path / "compatibility" / "CHANGELOG.md")
    monkeypatch.setattr(ses, "LEGACY_PDA", tmp_path / "legacy_pda.jsonl")


def test_accountability_report_targets_active_report():
    assert swa.ACCOUNTABILITY_REPORT == (
        _REPO_ROOT / "docs" / "accountability" / "AGENT_ACCOUNTABILITY_REPORT.md"
    )


def test_human_grants_require_verified_maintainer_actor(tmp_path, monkeypatch):
    state_file = tmp_path / "wec_state.json"
    state_file.write_text('{"schema_version":"2","pr_entries":{}}', encoding="utf-8")
    monkeypatch.setattr(swa, "_WEC_STATE_FILE", state_file)

    monkeypatch.setenv("GITHUB_ACTOR", "someone-else")
    monkeypatch.delenv("GITHUB_TRIGGERING_ACTOR", raising=False)
    assert swa._detect_human_grants("5919", {"workflow.yml": True}) == {}

    monkeypatch.setenv("GITHUB_ACTOR", "mbaetiong")
    monkeypatch.setenv("GITHUB_TRIGGERING_ACTOR", "mbaetiong")
    grants = swa._detect_human_grants("5919", {"workflow.yml": True})
    assert grants["workflow.yml"]["status"] == "active"


def test_accountability_report_is_current_when_recent_entry_is_at_top(tmp_path, monkeypatch):
    report = tmp_path / "AGENT_ACCOUNTABILITY_REPORT.md"
    today = swa.datetime.now(tz=swa.timezone.utc).strftime("%Y-%m-%d")
    report.write_text(f"## Session: {today} — current session\n" + "older\n" * 200)
    monkeypatch.setattr(swa, "ACCOUNTABILITY_REPORT", report)

    assert swa._accountability_report_is_current()


def test_accountability_report_requires_recent_date_on_session_heading(tmp_path, monkeypatch):
    report = tmp_path / "AGENT_ACCOUNTABILITY_REPORT.md"
    today = swa.datetime.now(tz=swa.timezone.utc).strftime("%Y-%m-%d")
    report.write_text(f"## Session: 2020-01-01 — old session\nToday is {today}.\n")
    monkeypatch.setattr(swa, "ACCOUNTABILITY_REPORT", report)

    assert not swa._accountability_report_is_current()


def test_accountability_report_must_match_pr_context(tmp_path, monkeypatch):
    report = tmp_path / "AGENT_ACCOUNTABILITY_REPORT.md"
    today = swa.datetime.now(tz=swa.timezone.utc).strftime("%Y-%m-%d")
    report.write_text(
        f"## Session: PR #5919 repair — {today}\n"
        "- Work: PR #5919\n"
        "- SHA: `787d21efb479d2d85615b33016561005f903a3dc`\n"
    )
    monkeypatch.setattr(swa, "ACCOUNTABILITY_REPORT", report)
    monkeypatch.setattr(
        swa,
        "_read_evidence_file",
        lambda path, head_sha="": report.read_text(encoding="utf-8"),
    )

    assert swa._accountability_report_is_current(
        "5919", "787d21efb479d2d85615b33016561005f903a3dc"  # pragma: allowlist secret
    )  # pragma: allowlist secret
    assert not swa._accountability_report_is_current(
        "5918", "787d21efb479d2d85615b33016561005f903a3dc"  # pragma: allowlist secret
    )
    assert swa._accountability_report_is_current("5919", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")


def test_changelog_is_current_only_in_unreleased_and_for_pr(tmp_path, monkeypatch):
    changelog = tmp_path / "CHANGELOG.md"
    today = swa.datetime.now(tz=swa.timezone.utc).strftime("%Y-%m-%d")
    changelog.write_text(
        "# Changelog\n\n"
        "## [Unreleased]\n"
        f"- Auto-fix for PR #5919 (SHA `787d21ef`) at {today}\n\n"
        "## [1.0.0] - 2026-12-12\n"
        "- Auto-fix for PR #5918 (SHA `aaaaaaaa`) at 2026-12-12\n"
    )
    monkeypatch.setattr(swa, "CHANGELOG", changelog)
    monkeypatch.setattr(
        swa,
        "_read_evidence_file",
        lambda path, head_sha="": changelog.read_text(encoding="utf-8"),
    )

    assert swa._changelog_is_current(
        "5919", "787d21efb479d2d85615b33016561005f903a3dc"  # pragma: allowlist secret
    )  # pragma: allowlist secret
    assert not swa._changelog_is_current(
        "5918", "787d21efb479d2d85615b33016561005f903a3dc"  # pragma: allowlist secret
    )  # pragma: allowlist secret
    assert swa._changelog_is_current("5919", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")


def test_fix_pda_entry_today_is_pr_specific(tmp_path, monkeypatch):
    _configure_event_store_tmp(tmp_path, monkeypatch)
    pda_file = tmp_path / "pda_iterations.jsonl"
    monkeypatch.setattr(swa, "PDA_FILE", pda_file)
    monkeypatch.setattr(swa, "_short_sha", lambda: "0de7d5bc")

    assert swa.fix_pda_entry_today(
        pr_number="5919",
        sha="0de7d5bcebd4025466e228d7f7e092de934c3d48",  # pragma: allowlist secret
    )
    events = ses.load_events("5919")
    assert len(events) == 1
    assert events[0]["pr_number"] == 5919
    compatibility = ses.PDA_COMPATIBILITY.read_text(encoding="utf-8")
    assert '"pr_number": 5919' in compatibility
    assert not pda_file.exists()


def test_pre_conclusion_guard_includes_pda_readiness(tmp_path, monkeypatch):
    _configure_event_store_tmp(tmp_path, monkeypatch)
    pda_file = tmp_path / "pda_iterations.jsonl"
    monkeypatch.setattr(swa, "PDA_FILE", pda_file)
    monkeypatch.setattr(swa, "_accountability_report_is_current", lambda *args, **kwargs: True)
    monkeypatch.setattr(swa, "_changelog_is_current", lambda *args, **kwargs: True)
    monkeypatch.setattr(swa, "_changelog_has_unreleased", lambda: True)
    monkeypatch.setattr(swa, "fix_pda_entry_today", lambda **kwargs: False)
    monkeypatch.setattr(swa, "check_req14_agents_used", lambda: True)

    ses.seal_event(
        repository="Aries-Serpent/_codex_",
        pr_number="5919",
        branch="0D_base_",
        base_sha="unknown",
        head_sha="0de7d5bcebd4025466e228d7f7e092de934c3d48",  # pragma: allowlist secret
        kind="closeout",
        outcome="completed",
        summary="PDA readiness test",
    )
    guard = swa.pre_conclusion_required_docs(
        pr_number="5919",
        sha="0de7d5bcebd4025466e228d7f7e092de934c3d48",  # pragma: allowlist secret
        direct_execution=True,
    )
    assert guard["pda_ready"] is True


def test_pda_entry_is_pr_specific(tmp_path, monkeypatch):
    _configure_event_store_tmp(tmp_path, monkeypatch)
    pda_file = tmp_path / "pda_iterations.jsonl"
    monkeypatch.setattr(swa, "PDA_FILE", pda_file)
    assert swa.fix_pda_entry_today(
        pr_number="5919",
        sha="0de7d5bcebd4025466e228d7f7e092de934c3d48",  # pragma: allowlist secret
        run_url="https://example.invalid/run",
    )
    events = ses.load_events("5919")
    assert events[0]["pr_number"] == 5919
    assert '"pr_number": 5919' in ses.PDA_COMPATIBILITY.read_text(encoding="utf-8")
    assert not pda_file.exists()


def test_pre_conclusion_guard_requires_pda_readiness(tmp_path, monkeypatch):
    _configure_event_store_tmp(tmp_path, monkeypatch)
    monkeypatch.setattr(swa, "PDA_FILE", tmp_path / "pda_iterations.jsonl")
    monkeypatch.setattr(swa, "_accountability_report_is_current", lambda *args, **kwargs: True)
    monkeypatch.setattr(swa, "_changelog_is_current", lambda *args, **kwargs: True)
    monkeypatch.setattr(swa, "_changelog_has_unreleased", lambda: True)
    monkeypatch.setattr(swa, "fix_pda_entry_today", lambda **kwargs: False)
    monkeypatch.setattr(swa, "check_req14_agents_used", lambda: True)

    guard = swa.pre_conclusion_required_docs(
        pr_number="5919",
        sha="0de7d5bcebd4025466e228d7f7e092de934c3d48",  # pragma: allowlist secret
        direct_execution=True,
    )
    assert guard["accountability_ready"] is True
    assert guard["changelog_ready"] is True
    assert guard["req14_ready"] is True
    assert guard["pda_ready"] is False


def test_direct_execution_is_valid_without_registry_or_delegates(monkeypatch):
    monkeypatch.setattr(swa, "_load_registered_agent_ids", lambda: frozenset())
    declaration = swa._DIRECT_EXECUTION_DECLARATION
    assert swa.check_pr_body_agents_used(f"## 🤖 Agents Used\n{declaration}\n") == (True, "")


@pytest.mark.parametrize(
    "declaration",
    [
        "Delegation: not recorded.",
        "- [ ] `real-agent`",
        "- `unknown-agent`",
        "- `real-agent`\n- `made-up-agent`",
        f"{swa._DIRECT_EXECUTION_DECLARATION}\n- `real-agent`",
    ],
)
def test_templates_unknown_agents_and_conflicting_claims_are_not_evidence(monkeypatch, declaration):
    monkeypatch.setattr(swa, "_load_registered_agent_ids", lambda: frozenset({"real-agent"}))
    assert not swa.check_pr_body_agents_used(f"## 🤖 Agents Used\n{declaration}\n")[0]


def test_checked_actual_agent_ids_are_valid(monkeypatch):
    monkeypatch.setattr(swa, "_load_registered_agent_ids", lambda: frozenset({"real-agent"}))
    assert swa.check_pr_body_agents_used("## 🤖 Agents Used\n- [x] `real-agent`\n")[0]


def test_missing_registry_does_not_validate_arbitrary_agent_ids(monkeypatch):
    monkeypatch.setattr(swa, "_load_registered_agent_ids", lambda: frozenset())
    assert not swa.check_pr_body_agents_used("## 🤖 Agents Used\n- `made-up-agent`\n")[0]


def test_pre_push_required_docs_accepts_latest_commit_with_both_files(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(command)
        if "rev-parse" in command:
            return swa.subprocess.CompletedProcess(command, 0, stdout="origin-sha\n")
        if "rev-list" in command:
            return swa.subprocess.CompletedProcess(command, 0, stdout="latest-sha\n")
        if "diff-tree" in command:
            stdout = "docs/accountability/AGENT_ACCOUNTABILITY_REPORT.md\nCHANGELOG.md\n"
            return swa.subprocess.CompletedProcess(command, 0, stdout=stdout)
        raise AssertionError(command)

    monkeypatch.setattr(swa.subprocess, "run", fake_run)
    report = swa.pre_push_required_docs("main")
    assert report["ok"] is True
    assert report["accountability_ready"] is True
    assert report["changelog_ready"] is True
    assert report["latest_commit"] == "latest-sha"


def test_pre_push_required_docs_rejects_missing_changelog(monkeypatch):
    monkeypatch.setattr(swa, "load_events", lambda *args, **kwargs: [])

    def fake_run(command, **kwargs):
        if "rev-parse" in command:
            return swa.subprocess.CompletedProcess(command, 0, stdout="origin-sha\n")
        if "rev-list" in command:
            return swa.subprocess.CompletedProcess(command, 0, stdout="latest-sha\n")
        if "diff-tree" in command:
            return swa.subprocess.CompletedProcess(
                command, 0, stdout="docs/accountability/AGENT_ACCOUNTABILITY_REPORT.md\n"
            )
        raise AssertionError(command)

    monkeypatch.setattr(swa.subprocess, "run", fake_run)
    report = swa.pre_push_required_docs("main")
    assert report["ok"] is False
    assert report["changelog_ready"] is False


def test_req14_does_not_invent_fallback_agents(tmp_path, monkeypatch):
    report = tmp_path / "report.md"
    content = "# Session\nNo delegation recorded.\n"
    report.write_text(content)
    monkeypatch.setattr(swa, "ACCOUNTABILITY_REPORT", report)
    assert not swa.fix_req14_agents_used()
    assert report.read_text() == content
    assert "session-analysis-agent" not in report.read_text()


def test_explicit_direct_fix_replaces_invalid_section_and_preserves_other_content(
    tmp_path, monkeypatch
):
    report = tmp_path / "report.md"
    report.write_text("# Session\n### Agents Used\n- `unknown-agent`\n### Checks\nKept.\n")
    monkeypatch.setattr(swa, "ACCOUNTABILITY_REPORT", report)
    assert swa.fix_req14_agents_used(direct_execution=True)
    assert swa.check_req14_agents_used()
    assert "### Checks\nKept." in report.read_text()
    assert "unknown-agent" not in report.read_text()
    assert not swa.fix_req14_agents_used(direct_execution=True)


@pytest.mark.parametrize(
    "arguments", [[], ["--check"], ["--check", "--no-pr", "--direct-execution"]]
)
def test_local_no_pr_mode_does_not_require_or_mutate_pr_bookkeeping(
    tmp_path, monkeypatch, arguments
):
    monkeypatch.setattr(swa, "_short_sha", lambda: "local")

    def unexpected(*args, **kwargs):
        pytest.fail("Local/no-PR mode must not invoke PR bookkeeping or remote operations")

    for name in (
        "_accountability_report_is_current",
        "_changelog_is_current",
        "check_req14_agents_used",
        "fix_req14_agents_used",
        "fix_manifest_baseline",
        "fix_pr_body_checkboxes",
    ):
        monkeypatch.setattr(swa, name, unexpected)
    monkeypatch.setattr(swa.subprocess, "run", unexpected)
    assert swa.main(arguments) == 0


def test_no_pr_rejects_remote_mutation_mode_before_calling_it(monkeypatch):
    with pytest.raises(SystemExit) as error:
        swa.main(["--no-pr", "--fix-pr-body"])
    assert error.value.code == 2


def test_wec_template_does_not_claim_any_delegated_agent():
    assert not swa.check_pr_body_agents_used(swa._REQUIRED_PR_CHECKBOXES)[0]
    assert "- [ ] `ci-testing-agent`" not in swa._REQUIRED_PR_CHECKBOXES


def test_wec_repair_preserves_existing_actual_agent_attestation(monkeypatch):
    body = "## Work\nPrepared patch.\n\n## 🤖 Agents Used\n- `real-agent`\n"
    edited = []

    def fake_run(command, **kwargs):
        if command[:3] == ["gh", "pr", "view"]:
            return swa.subprocess.CompletedProcess(command, 0, stdout=body)
        assert command[:3] == ["gh", "pr", "edit"]
        edited.append(command[command.index("--body") + 1])
        return swa.subprocess.CompletedProcess(command, 0, stdout="")

    monkeypatch.setattr(swa.subprocess, "run", fake_run)
    monkeypatch.setattr(swa, "_detect_human_grants", lambda *args: {})
    monkeypatch.setattr(swa, "_record_agent_wec_write", lambda *args, **kwargs: None)
    monkeypatch.setattr(swa, "_load_registered_agent_ids", lambda: frozenset({"real-agent"}))
    assert swa.fix_pr_body_checkboxes("42")
    assert edited and swa.check_pr_body_agents_used(edited[0])[0]
    assert edited[0].count("- `real-agent`") == 1


def test_wec_repair_keeps_template_sections_after_checklist(monkeypatch):
    body = (
        "## Description\nScoped repair.\n"
        + swa._REQUIRED_PR_CHECKBOXES.replace("Delegation: not recorded.", "- `real-agent`")
        .replace("deferral-language-gate.yml", "old-gate.yml")
        .replace("- [ ] auth-tests.yml", "- [x] auth-tests.yml")
        + "\n\n## Type of Change\n- [x] Bug fix\n"
        "## Testing\nExact command: passed.\n## Reviewers\nMaintainers.\n"
    )
    edits = []

    def fake_run(command, **kwargs):
        if command[:3] == ["gh", "pr", "view"]:
            return swa.subprocess.CompletedProcess(command, 0, stdout=body)
        edits.append(command[command.index("--body") + 1])
        return swa.subprocess.CompletedProcess(command, 0, stdout="")

    monkeypatch.setattr(swa.subprocess, "run", fake_run)
    monkeypatch.setattr(swa, "_detect_human_grants", lambda *args: {})
    monkeypatch.setattr(swa, "_record_agent_wec_write", lambda *args, **kwargs: None)
    monkeypatch.setattr(swa, "_load_registered_agent_ids", lambda: frozenset({"real-agent"}))
    assert swa.fix_pr_body_checkboxes("42")
    body = edits[0]
    assert "Exact command: passed." in body
    headings = [
        body.index(name)
        for name in (
            "## Description",
            swa._WEC_MARKER,
            "## Type of Change",
            "## Testing",
            "## Reviewers",
        )
    ]
    assert headings == sorted(headings)
    assert body.count("- `real-agent`") == 1
    assert "- [x] auth-tests.yml" in body
    assert swa.check_pr_body_agents_used(body)[0]
    assert not swa.fix_pr_body_checkboxes("42")
    assert len(edits) == 1


@pytest.mark.parametrize("ok", [True, False])
def test_generated_handoff_does_not_ping_or_invent_workflow_tasks(ok):
    handoff = swa._build_followup_prompt_md({"dimensions": [("local lint", 1, "result", ok)]})
    assert "@copilot" not in handoff
    assert "--fix-all" not in handoff
    assert "--activate-workflows" not in handoff
    assert "create .github/workflows" not in handoff
    assert ("local lint" in handoff) is not ok


def test_pr_generator_keeps_recorded_direct_execution(monkeypatch):
    monkeypatch.setattr(swa, "_compute_merge_readiness_score", lambda: {"dimensions": []})
    monkeypatch.setattr(swa, "_build_recent_changes_md", lambda: "Local patch")
    monkeypatch.setattr(swa, "_build_scorecard_md", lambda data: "Diagnostic only")
    body = f"## 🤖 Agents Used\n{swa._DIRECT_EXECUTION_DECLARATION}\n"
    generated = swa._build_meaningful_pr_body("42", {}, body)
    assert swa.check_pr_body_agents_used(generated)[0]


@pytest.mark.parametrize("with_wec", [False, True])
def test_description_refresh_preserves_review_evidence_and_is_repeatable(monkeypatch, with_wec):
    monkeypatch.setattr(swa, "_compute_merge_readiness_score", lambda: {"dimensions": []})
    monkeypatch.setattr(swa, "_build_recent_changes_md", lambda: "Latest repair")
    monkeypatch.setattr(
        swa, "_build_scorecard_md", lambda data: swa._SCORECARD_MARKER + "\nLocal only."
    )
    monkeypatch.setattr(
        swa, "_build_followup_prompt_md", lambda data: "## 🔄 Follow-Up Prompt\nNo new authority."
    )
    monkeypatch.setattr(swa, "_short_sha", lambda: "current")
    monkeypatch.setattr(swa, "_now_iso", lambda: "2026-11-14T00:00:00Z")
    wec = swa._build_wec_block({"auth-tests.yml": True}) if with_wec else ""
    body = (
        "## Description\nMaintainer scope.\n\n" + wec + "\n## Type of Change\n- [x] Bug fix\n"
        "## Testing\nExact command: passed; real adapter unavailable.\n"
        "<!-- Keep reviewer instructions. -->\n"
        "## Reviewers\nMaintainer.\n"
    )

    refreshed = swa._build_meaningful_pr_body("42", {"auth-tests.yml": True}, body)

    assert body in refreshed
    assert refreshed.count(swa._WEC_MARKER) == 1
    assert "- [x] auth-tests.yml" in refreshed
    assert swa._build_meaningful_pr_body("42", {"auth-tests.yml": True}, refreshed) == refreshed


@pytest.mark.parametrize(
    "suffix",
    ["", "\n---", "\n \t--- \t\n\n---", "\n---" + "\n\n---" * 10000],
)
def test_agent_attestation_strips_only_trailing_separator_lines(suffix):
    attestation = "## 🤖 Agents Used\n- `real-agent`"
    body = attestation + suffix + "\n\n" + swa._WEC_MARKER
    generated = swa._preserve_agent_attestation(swa._REQUIRED_PR_CHECKBOXES, body)
    assert attestation + "\n\n---\n\n" + swa._WEC_MARKER in generated
    assert generated.count("- `real-agent`") == 1


@pytest.mark.parametrize(
    "suffix",
    ["inline---", "\n---" + "\n\n---" * 10000 + "\nnot-a-separator"],
)
def test_agent_attestation_preserves_non_separator_content(suffix):
    attestation = "## 🤖 Agents Used\n- `real-agent`\n" + suffix
    generated = swa._preserve_agent_attestation(swa._REQUIRED_PR_CHECKBOXES, attestation)
    assert attestation + "\n\n---\n\n" + swa._WEC_MARKER in generated


@pytest.mark.parametrize("concurrent_edit", [False, True])
def test_description_refresh_revalidates_body_before_edit(monkeypatch, concurrent_edit, capsys):
    original = "## Description\nOriginal scope."
    current = original + ("\n\n## Testing\nNew maintainer evidence." if concurrent_edit else "")
    snapshots = iter([original, current])
    edits = []

    def fake_run(command, **kwargs):
        if command[:3] == ["gh", "pr", "view"]:
            return swa.subprocess.CompletedProcess(command, 0, stdout=next(snapshots))
        edits.append(command)
        return swa.subprocess.CompletedProcess(command, 0, stdout="")

    monkeypatch.setattr(swa.subprocess, "run", fake_run)
    monkeypatch.setattr(swa, "_build_meaningful_pr_body", lambda *args: "Generated body")

    assert swa.update_pr_description("42") is not concurrent_edit
    assert bool(edits) is not concurrent_edit
    if concurrent_edit:
        assert "changed" in capsys.readouterr().out
