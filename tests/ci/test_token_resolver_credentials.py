"""Focused regression tests for authenticated credential resolution."""

from __future__ import annotations

import os
import subprocess
from unittest.mock import Mock

import pytest

from scripts.ci._token_resolver import (
    CredentialProbe,
    CredentialResolution,
    TokenResolutionError,
    iter_token_candidates,
    resolve_credential,
    run_gh,
)


def test_candidate_inventory_uses_canonical_order_and_deduplicates_aliases():
    candidates = iter_token_candidates(
        {
            "GITHUB_TOKEN": "invalid-ambient",
            "GITHUB_COPILOT_API_TOKEN": "copilot",
            "CODEX_MASTER_KEY": "copilot",
            "GH_TOKEN": "gh",
        }
    )

    assert candidates == [
        ("copilot", "CODEX_MASTER_KEY", True),
        ("gh", "GH_TOKEN", False),
        ("invalid-ambient", "GITHUB_TOKEN", False),
    ]


def test_resolver_skips_rejected_ambient_candidate(monkeypatch):
    environ = {
        "CODEX_MASTER_KEY": "invalid-master",
        "CODEX_BACKUP_KEY": "valid-backup",
    }
    probes = Mock(
        side_effect=[
            CredentialProbe(False, error="authentication rejected"),
            CredentialProbe(True, ("repo", "workflow")),
        ]
    )

    resolved = resolve_credential("workflow_dispatch", environ=environ, validator=probes)

    assert resolved.token == "valid-backup"
    assert resolved.source == "CODEX_BACKUP_KEY"
    assert resolved.operation == "workflow_dispatch"
    assert [entry.args[0] for entry in probes.call_args_list] == [
        "invalid-master",
        "valid-backup",
    ]


def test_invalid_github_token_never_masks_valid_managed_key():
    seen: list[str] = []

    def validator(token: str):
        seen.append(token)
        return CredentialProbe(token == "valid-master", ("repo",))

    resolved = resolve_credential(
        "repository_read",
        environ={
            "GITHUB_TOKEN": "invalid-ambient",
            "CODEX_MASTER_KEY": "valid-master",
        },
        validator=validator,
    )

    assert resolved.token == "valid-master"
    assert resolved.source == "CODEX_MASTER_KEY"
    assert seen == ["valid-master"]


@pytest.mark.parametrize(
    ("winner", "expected_source"),
    [
        ("CODEX_MASTER_KEY", "CODEX_MASTER_KEY"),
        ("CODEX_BACKUP_KEY", "CODEX_BACKUP_KEY"),
        ("COPILOT_GITHUB_TOKEN", "COPILOT_GITHUB_TOKEN"),
        ("GH_TOKEN", "GH_TOKEN"),
        ("GITHUB_TOKEN", "GITHUB_TOKEN"),
    ],
)
def test_resolver_preserves_canonical_precedence(winner, expected_source):
    order = [
        "CODEX_MASTER_KEY",
        "CODEX_BACKUP_KEY",
        "COPILOT_GITHUB_TOKEN",
        "GH_TOKEN",
        "GITHUB_TOKEN",
    ]
    environ = {source: f"{source}-token" for source in order[order.index(winner) :]}

    resolved = resolve_credential(
        "repository_read",
        environ=environ,
        validator=lambda token: CredentialProbe(True, ("repo",)),
    )

    assert resolved.source == expected_source


def test_copilot_aliases_are_canonicalized_but_report_actual_source():
    resolved = resolve_credential(
        "repository_read",
        environ={"GITHUB_COPILOT_API_TOKEN": "copilot-token"},
        validator=lambda token: CredentialProbe(True, ("repo",)),
    )

    assert resolved.token == "copilot-token"
    assert resolved.source == "GITHUB_COPILOT_API_TOKEN"


def test_operation_requires_declared_and_live_scopes():
    calls = []

    def validator(token):
        calls.append(token)
        return CredentialProbe(token == "backup", ("repo",))

    with pytest.raises(TokenResolutionError, match="workflow_dispatch"):
        resolve_credential(
            "workflow_dispatch",
            environ={"GH_TOKEN": "ambient", "CODEX_BACKUP_KEY": "backup"},
            validator=validator,
        )

    assert calls == ["backup"]


def test_resolution_metadata_never_contains_token():
    resolved = CredentialResolution(
        token="never-expose-this",
        source="GH_TOKEN",
        operation="pr_comment",
        scopes=("repo",),
    )

    assert resolved.metadata() == {
        "source": "GH_TOKEN",
        "operation": "pr_comment",
        "scopes": ["repo"],
        "authenticated": True,
    }
    assert "never-expose-this" not in repr(resolved)
    assert "never-expose-this" not in repr(resolved.metadata())


def test_unsupported_operation_fails_closed():
    with pytest.raises(ValueError, match="Unsupported GitHub operation 'delete_everything'"):
        resolve_credential(
            "delete_everything",
            environ={"GH_TOKEN": "token"},
            validator=lambda token: CredentialProbe(True, ("repo",)),
        )


def test_run_gh_injects_only_selected_token(monkeypatch):
    run = Mock(return_value=subprocess.CompletedProcess(["gh"], 0, "{}", ""))
    monkeypatch.setattr(subprocess, "run", run)
    credential = CredentialResolution(
        token="selected-token",
        source="CODEX_BACKUP_KEY",
        operation="pull_request_write",
        scopes=("repo",),
    )
    ambient = {
        "PATH": os.environ.get("PATH", ""),
        "CODEX_MASTER_KEY": "ambient-master",
        "GITHUB_TOKEN": "ambient-github",
        "GH_PROMPT_DISABLED": "0",
    }

    result = run_gh(
        ["pr", "view", "1"],
        operation="pull_request_write",
        credential=credential,
        environ=ambient,
        cwd="repo",
        timeout=4,
    )

    assert result.returncode == 0
    args, kwargs = run.call_args
    assert args == (["gh", "pr", "view", "1"],)
    assert kwargs["shell"] is False
    assert kwargs["capture_output"] is True
    assert kwargs["text"] is True
    assert kwargs["cwd"] == "repo"
    assert kwargs["timeout"] == 4
    assert kwargs["env"]["GH_TOKEN"] == "selected-token"
    assert kwargs["env"]["GH_PROMPT_DISABLED"] == "1"
    assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert "CODEX_MASTER_KEY" not in kwargs["env"]
    assert "GITHUB_TOKEN" not in kwargs["env"]


@pytest.mark.parametrize("args", [[], "gh api user"])
def test_run_gh_rejects_unsafe_argv(args):
    with pytest.raises(ValueError, match="non-empty sequence"):
        run_gh(args, environ={}, validator=lambda token: CredentialProbe(True))
