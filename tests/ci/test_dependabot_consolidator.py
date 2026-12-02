"""Tests for scripts/ci/dependabot_consolidator.py.

All external subprocess and HTTP calls are mocked so the tests run offline.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Generator
from unittest.mock import MagicMock, patch

import pytest

import scripts.ci.dependabot_consolidator as dc
from scripts.ci._token_resolver import CredentialResolution


@pytest.fixture
def token_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Provide validated canonical auth without performing a live token probe."""
    monkeypatch.setenv("GH_TOKEN", "ghp_test_token")
    monkeypatch.setattr(
        dc,
        "resolve_auth",
        MagicMock(
            return_value=CredentialResolution(
                token="ghp_test_token",
                source="GH_TOKEN",
                operation="pull_request_write",
                scopes=("repo",),
            )
        ),
    )


@pytest.fixture
def mock_gh_auth() -> Generator[MagicMock, None, None]:
    """Mock gh auth status to succeed."""
    with patch("scripts.ci.dependabot_consolidator.verify_gh_auth") as m:
        yield m


@pytest.fixture
def mock_subprocess() -> Generator[MagicMock, None, None]:
    """Mock subprocess.run for git operations."""
    with patch("scripts.ci.dependabot_consolidator.subprocess.run") as m:
        yield m


@pytest.fixture
def mock_gh_api() -> Generator[MagicMock, None, None]:
    """Mock gh_api helper."""
    with patch("scripts.ci.dependabot_consolidator.gh_api") as m:
        m.return_value = {"number": 99}
        yield m


@pytest.fixture
def mock_paginated() -> Generator[MagicMock, None, None]:
    """Mock gh_api_paginated helper."""
    with patch("scripts.ci.dependabot_consolidator.gh_api_paginated") as m:
        yield m


@pytest.fixture
def mock_tempdir(tmp_path: Path) -> Generator[Path, None, None]:
    """Provide a temporary directory that the consolidation git commands can use."""
    with patch("scripts.ci.dependabot_consolidator.tempfile.TemporaryDirectory") as tmp:
        tmp.return_value.__enter__ = MagicMock(return_value=str(tmp_path))
        tmp.return_value.__exit__ = MagicMock(return_value=False)
        yield tmp_path


def make_pr(
    number: int,
    title: str,
    ref: str,
    login: str = "dependabot[bot]",
    labels: list[str] | None = None,
    merge_state_status: str = "CLEAN",
) -> dict[str, Any]:
    """Build a minimal PR dictionary."""
    return {
        "number": number,
        "title": title,
        "user": {"login": login},
        "head": {"ref": ref},
        "labels": [{"name": name} for name in (labels or [])],
        "merge_state_status": merge_state_status,
    }


def configure_subprocess_for_clean_merge(
    mock_run: MagicMock,
    tmp_path: Path,
) -> None:
    """Set subprocess.run return values for a successful clone/merge/push path."""

    def side_effect(
        cmd: list[str],
        **kwargs: Any,
    ) -> subprocess.CompletedProcess[str]:
        # Clone needs a git repo in tmp_path
        if cmd[1] == "clone":
            (tmp_path / ".git").mkdir(exist_ok=True)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    mock_run.side_effect = side_effect


def test_no_prs_exits_cleanly(
    token_env: None,
    mock_gh_auth: MagicMock,
    mock_paginated: MagicMock,
) -> None:
    """Empty PR list returns 0."""
    mock_paginated.return_value = []
    args = ["--base-branch", "main", "--dry-run"]
    assert dc.main(args) == 0


def test_resolve_token_delegates_to_operation_specific_auth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The compatibility token helper must not scan ambient variables itself."""
    credential = CredentialResolution(
        token="validated-token",
        source="CODEX_BACKUP_KEY",
        operation="pull_request_write",
        scopes=("repo", "workflow"),
    )
    resolver = MagicMock(return_value=credential)
    monkeypatch.setattr(dc, "resolve_auth", resolver)

    assert dc.resolve_token() == "validated-token"
    resolver.assert_called_once_with("pull_request_write")


def test_verify_gh_auth_uses_safe_resolver_wrapper() -> None:
    """CLI auth checks must go through the safe gh wrapper with resolved auth."""
    credential = CredentialResolution(
        token="validated-token",
        source="GH_TOKEN",
        operation="pull_request_write",
        scopes=("repo",),
    )
    completed = subprocess.CompletedProcess(["gh", "auth", "status"], 0, "", "")
    with patch("scripts.ci.dependabot_consolidator.run_gh", return_value=completed) as run_gh:
        dc.verify_gh_auth(credential)

    run_gh.assert_called_once_with(
        ["auth", "status"],
        operation="pull_request_write",
        credential=credential,
        repository="Aries-Serpent/_codex_",
        timeout=30,
    )


def test_direct_script_help_works() -> None:
    script = Path(dc.__file__)
    result = subprocess.run(
        [sys.executable, str(script), "--help"],
        cwd=Path(dc.__file__).resolve().parents[2],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_single_pr_exits_cleanly(
    token_env: None,
    mock_gh_auth: MagicMock,
    mock_paginated: MagicMock,
) -> None:
    """Single Dependabot PR needs no consolidation."""
    mock_paginated.side_effect = [
        [make_pr(1, "Bump foo", "dependabot/foo")],  # pulls
        [],  # issues search for existing consolidation PR
    ]
    args = ["--base-branch", "main", "--dry-run"]
    assert dc.main(args) == 0


def test_merge_clean_pr(
    token_env: None,
    mock_gh_auth: MagicMock,
    mock_paginated: MagicMock,
    mock_gh_api: MagicMock,
    mock_subprocess: MagicMock,
    mock_tempdir: Path,
) -> None:
    """Clean Dependabot branches are merged and a consolidation PR is created."""
    mock_paginated.side_effect = [
        [
            make_pr(1, "Bump foo", "dependabot/foo"),
            make_pr(2, "Bump bar", "dependabot/bar"),
        ],
        [],  # no existing consolidation issue
    ]
    configure_subprocess_for_clean_merge(mock_subprocess, mock_tempdir)
    mock_gh_api.return_value = {"number": 99}

    args = ["--base-branch", "main"]
    assert dc.main(args) == 0

    # PR creation call
    calls = mock_gh_api.call_args_list
    create_call = [c for c in calls if c.args[0] == "POST" and "/pulls" in c.args[1]]
    assert create_call, "Expected PR creation call"
    payload = json.loads(create_call[0].args[3])
    assert payload["title"].startswith("chore(deps): consolidated dependency updates")
    assert payload["head"].startswith("dependabot/consolidated-")

    comment_calls = [
        call for call in calls if call.args[0] == "POST" and "/comments" in call.args[1]
    ]
    close_calls = [
        call
        for call in calls
        if call.args[0] == "PATCH"
        and "/pulls/" in call.args[1]
        and json.loads(call.args[3]) == {"state": "closed"}
    ]
    assert [call.args[1] for call in comment_calls] == [
        "/repos/Aries-Serpent/_codex_/issues/1/comments",
        "/repos/Aries-Serpent/_codex_/issues/2/comments",
    ]
    assert [call.args[1] for call in close_calls] == [
        "/repos/Aries-Serpent/_codex_/pulls/1",
        "/repos/Aries-Serpent/_codex_/pulls/2",
    ]
    assert all(
        json.loads(call.args[3]) == {"body": "Consolidated into #99."} for call in comment_calls
    )


def test_conflict_skipped_and_reported(
    token_env: None,
    mock_gh_auth: MagicMock,
    mock_paginated: MagicMock,
    mock_gh_api: MagicMock,
    mock_subprocess: MagicMock,
    mock_tempdir: Path,
) -> None:
    """A dirty merge is aborted, excluded, and reported."""
    mock_paginated.side_effect = [
        [
            make_pr(1, "Bump foo", "dependabot/foo"),
            make_pr(2, "Bump bar", "dependabot/bar"),
        ],
        [],
    ]

    def side_effect(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if cmd[1] == "clone":
            (mock_tempdir / ".git").mkdir(exist_ok=True)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        # merge --no-ff for dependabot/bar conflicts
        if cmd[1] == "merge" and any("dependabot/bar" in str(x) for x in cmd):
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="merge conflict")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    mock_subprocess.side_effect = side_effect
    mock_gh_api.return_value = {"number": 99}

    assert dc.main(["--base-branch", "main"]) == 0

    create_call = [
        c for c in mock_gh_api.call_args_list if c.args[0] == "POST" and "/pulls" in c.args[1]
    ]
    payload = json.loads(create_call[0].args[3])
    body = payload["body"]
    assert "| #1 | Bump foo | merged cleanly |" in body
    assert "| #2 | Bump bar | merge conflict |" in body


def test_fetches_branch_to_remote_tracking_ref(
    token_env: None,
    mock_gh_auth: MagicMock,
    mock_subprocess: MagicMock,
    mock_tempdir: Path,
) -> None:
    """Dependabot heads are fetched under a remote-tracking ref so slash-containing branches merge."""

    def side_effect(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if cmd[1] == "clone":
            (mock_tempdir / ".git").mkdir(exist_ok=True)
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    mock_subprocess.side_effect = side_effect
    dc.configure_git_identity(mock_tempdir)

    ok, reason = dc.merge_dependabot_branch(
        mock_tempdir,
        "dependabot/npm_and_yarn/cognitive_app/eslint-10.8.1",
        5515,
        "Bump eslint",
        False,
    )

    assert ok and reason == ""
    config_call = next(
        call
        for call in mock_subprocess.call_args_list
        if call.args[0][:3] == ["git", "config", "user.name"]
    )
    assert config_call.args[0] == ["git", "config", "user.name", "Copilot Agent"]
    fetch_call = next(
        call for call in mock_subprocess.call_args_list if call.args[0][:2] == ["git", "fetch"]
    )
    assert fetch_call.args[0] == [
        "git",
        "fetch",
        "--no-tags",
        "origin",
        "refs/heads/dependabot/npm_and_yarn/cognitive_app/eslint-10.8.1:refs/remotes/origin/dependabot/npm_and_yarn/cognitive_app/eslint-10.8.1",
    ]
    merge_call = next(
        call for call in mock_subprocess.call_args_list if call.args[0][:2] == ["git", "merge"]
    )
    assert merge_call.args[0] == [
        "git",
        "merge",
        "--no-ff",
        "--no-commit",
        "refs/remotes/origin/dependabot/npm_and_yarn/cognitive_app/eslint-10.8.1",
    ]


def test_security_label_excluded(
    token_env: None,
    mock_gh_auth: MagicMock,
    mock_paginated: MagicMock,
    mock_gh_api: MagicMock,
    mock_subprocess: MagicMock,
    mock_tempdir: Path,
) -> None:
    """Security-labelled PRs are left out of the consolidation."""
    mock_paginated.side_effect = [
        [
            make_pr(1, "Bump safe", "dependabot/safe"),
            make_pr(2, "Bump security", "dependabot/security", labels=["security"]),
        ],
        [],
    ]
    configure_subprocess_for_clean_merge(mock_subprocess, mock_tempdir)
    mock_gh_api.return_value = {"number": 99}

    assert dc.main(["--base-branch", "main"]) == 0

    create_call = [
        c for c in mock_gh_api.call_args_list if c.args[0] == "POST" and "/pulls" in c.args[1]
    ]
    payload = json.loads(create_call[0].args[3])
    body = payload["body"]
    assert "security label" in body


def test_unknown_merge_state_is_eligible(
    token_env: None,
    mock_gh_auth: MagicMock,
    mock_paginated: MagicMock,
    mock_gh_api: MagicMock,
    mock_subprocess: MagicMock,
    mock_tempdir: Path,
) -> None:
    """UNKNOWN mergeability is treated as retryable rather than a hard exclusion."""
    mock_paginated.side_effect = [
        [
            make_pr(1, "Bump foo", "dependabot/foo", merge_state_status="UNKNOWN"),
            make_pr(2, "Bump bar", "dependabot/bar", merge_state_status="UNKNOWN"),
        ],
        [],
    ]
    configure_subprocess_for_clean_merge(mock_subprocess, mock_tempdir)
    mock_gh_api.return_value = {"number": 99}

    assert dc.main(["--base-branch", "main", "--dry-run"]) == 0

    create_call = [
        c for c in mock_gh_api.call_args_list if c.args[0] == "POST" and "/pulls" in c.args[1]
    ]
    assert not create_call, "Dry-run should not create a PR or mutate GitHub state"


def test_dry_run_no_push(
    token_env: None,
    mock_gh_auth: MagicMock,
    mock_paginated: MagicMock,
    mock_gh_api: MagicMock,
    mock_subprocess: MagicMock,
    mock_tempdir: Path,
) -> None:
    """Dry-run does not push branches or create/close PRs."""
    mock_paginated.side_effect = [
        [
            make_pr(1, "Bump foo", "dependabot/foo"),
            make_pr(2, "Bump bar", "dependabot/bar"),
        ],
        [],
    ]
    configure_subprocess_for_clean_merge(mock_subprocess, mock_tempdir)

    assert dc.main(["--base-branch", "main", "--dry-run"]) == 0

    # No PR creation/update and no comments/close calls
    for call in mock_gh_api.call_args_list:
        assert not (call.args[0] == "POST" and "/pulls" in call.args[1])
        assert not (call.args[0] == "POST" and "/comments" in call.args[1])
    # No git push
    for call in mock_subprocess.call_args_list:
        if call.args and "git" in call.args[0][0]:
            assert "push" not in call.args[0], "Unexpected push in dry-run"


def test_existing_consolidation_pr_reused(
    token_env: None,
    mock_gh_auth: MagicMock,
    mock_paginated: MagicMock,
    mock_gh_api: MagicMock,
    mock_subprocess: MagicMock,
    mock_tempdir: Path,
) -> None:
    """When a consolidation PR already exists, its body is updated."""
    mock_paginated.side_effect = [
        [
            make_pr(1, "Bump foo", "dependabot/foo"),
            make_pr(2, "Bump bar", "dependabot/bar"),
        ],
        [{"number": 42, "pull_request": {}}],
    ]
    configure_subprocess_for_clean_merge(mock_subprocess, mock_tempdir)
    mock_gh_api.return_value = {"number": 42}

    assert dc.main(["--base-branch", "main"]) == 0

    update_call = [
        c for c in mock_gh_api.call_args_list if c.args[0] == "PATCH" and "/pulls/42" in c.args[1]
    ]
    assert update_call, "Expected existing PR update call"
