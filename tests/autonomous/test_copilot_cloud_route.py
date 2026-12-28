"""Redacted regressions for Copilot Cloud route orchestration."""

from __future__ import annotations

import json
import os
import types
from typing import Any

import pytest

from scripts.autonomous import copilot_cloud_route as route


def test_refresh_authority_subcommand_is_registered() -> None:
    args = route.parse_args([]).parse_args(["refresh-authority"])

    assert args.route == "refresh-authority"


def test_startup_packet_prefers_runtime_snapshot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setattr(route, "ROOT", tmp_path)
    runtime_packet = tmp_path / ".codex" / "runtime" / "session_startup_packet.json"
    runtime_packet.parent.mkdir(parents=True)
    runtime_packet.write_text("{}", encoding="utf-8")

    assert route.startup_packet_path() == runtime_packet


def test_mutation_authority_rejects_historical_tracked_packet(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setattr(route, "ROOT", tmp_path)
    monkeypatch.setenv("SESSION_AUTHORITY_ACKNOWLEDGED", "true")
    packet = tmp_path / ".codex" / "session_startup_packet.json"
    packet.parent.mkdir(parents=True)
    packet.write_text(json.dumps({"artifact_state": "historical"}), encoding="utf-8")

    assert route.mutation_authority_error(pr_number=5936) == "session_authority_packet_historical"


@pytest.mark.parametrize(
    ("operation_plan", "expected"),
    [
        ({}, "session_authority_operation_not_authorized"),
        (
            {"pull_request.comment": {"state": "unverified"}},
            "session_authority_operation_not_authorized",
        ),
        ({"pull_request.comment": {"state": "verified"}}, None),
    ],
)
def test_mutation_authority_requires_verified_operation_receipt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
    operation_plan: dict[str, dict[str, str]],
    expected: str | None,
) -> None:
    monkeypatch.setattr(route, "ROOT", tmp_path)
    monkeypatch.setenv("SESSION_AUTHORITY_ACKNOWLEDGED", "true")
    observed_at = route.datetime.now(route.timezone.utc).isoformat()
    packet = tmp_path / ".codex" / "session_startup_packet.json"
    packet.parent.mkdir(parents=True)
    packet.write_text(
        json.dumps(
            {
                "artifact_state": "live",
                "session_context": {
                    "branch": "copilot/fixture",
                    "head_sha": "a" * 40,
                    "active_pr_number": 6003,
                    "authority": {
                        "observed_at": observed_at,
                        "freshness_ttl_seconds": 300,
                        "freshness": "fresh",
                        "operation_plan": operation_plan,
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    def fake_run(args: list[str], **_kwargs: Any) -> types.SimpleNamespace:
        stdout = "copilot/fixture" if args == ["git", "branch", "--show-current"] else "a" * 40
        return types.SimpleNamespace(returncode=0, stdout=stdout)

    monkeypatch.setattr(route.subprocess, "run", fake_run)
    monkeypatch.setattr(
        route,
        "resolve_credential",
        lambda *_args, **_kwargs: types.SimpleNamespace(
            authenticated=True,
            repository=route.REPOSITORY,
        ),
    )

    assert (
        route.mutation_authority_error(
            pr_number=6003,
            operation="pull_request.comment",
        )
        == expected
    )


def test_mutation_authority_rejects_unavailable_live_credential(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setattr(route, "ROOT", tmp_path)
    monkeypatch.setenv("SESSION_AUTHORITY_ACKNOWLEDGED", "true")
    observed_at = route.datetime.now(route.timezone.utc).isoformat()
    packet = tmp_path / ".codex" / "session_startup_packet.json"
    packet.parent.mkdir(parents=True)
    packet.write_text(
        json.dumps(
            {
                "artifact_state": "live",
                "session_context": {
                    "branch": "copilot/fixture",
                    "head_sha": "a" * 40,
                    "active_pr_number": 6003,
                    "authority": {
                        "observed_at": observed_at,
                        "freshness_ttl_seconds": 300,
                        "freshness": "fresh",
                        "operation_plan": {
                            "pull_request.comment": {"state": "verified"},
                        },
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    def fake_run(args: list[str], **_kwargs: Any) -> types.SimpleNamespace:
        stdout = "copilot/fixture" if args == ["git", "branch", "--show-current"] else "a" * 40
        return types.SimpleNamespace(returncode=0, stdout=stdout)

    monkeypatch.setattr(route.subprocess, "run", fake_run)
    monkeypatch.setattr(
        route,
        "resolve_credential",
        lambda *_args, **_kwargs: types.SimpleNamespace(
            authenticated=False,
            repository=route.REPOSITORY,
        ),
    )

    assert (
        route.mutation_authority_error(
            pr_number=6003,
            operation="pull_request.comment",
        )
        == "session_authority_live_credential_unavailable"
    )


def test_refresh_authority_targets_runtime_packet(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setattr(route, "ROOT", tmp_path)
    observed: dict[str, Any] = {}

    def fake_run(args: list[str], timeout: float = 30.0) -> dict[str, Any]:
        observed.setdefault("calls", []).append(args)
        return {"ok": True}

    monkeypatch.setattr(route, "run_local", fake_run)

    report = route.refresh_authority()

    assert report["ok"] is True
    assert report["packet_validated"] is True
    probe_call = observed["calls"][0]
    assert "--require-authority" in probe_call
    assert "--runtime-only" in probe_call
    startup_call = observed["calls"][1]
    assert "--manifest" in startup_call
    assert "session_access_manifest.json" in startup_call[startup_call.index("--manifest") + 1]


def test_refresh_authority_failure_removes_persisted_acknowledgment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setattr(route, "ROOT", tmp_path)
    monkeypatch.setattr(route.Path, "home", lambda: tmp_path)
    profile = tmp_path / ".codex_env"
    profile.write_text("export SESSION_AUTHORITY_ACKNOWLEDGED=true\n", encoding="utf-8")
    monkeypatch.setenv("SESSION_AUTHORITY_ACKNOWLEDGED", "true")
    monkeypatch.setattr(route, "run_local", lambda args, timeout=30.0: {"ok": False})

    report = route.refresh_authority()

    assert report["ok"] is False
    assert "SESSION_AUTHORITY_ACKNOWLEDGED" not in os.environ
    assert "SESSION_AUTHORITY_ACKNOWLEDGED=true" not in profile.read_text(encoding="utf-8")


def test_session_chain_dry_run_returns_command_without_dispatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        route,
        "run_gh",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("dispatched workflow")),
    )

    args = route.parse_args([]).parse_args(
        [
            "session-chain",
            "--source-branch",
            "0D_base_",
            "--prompt",
            "Complete the capability probe.",
        ]
    )
    report = route.dispatch_session_chain(args)

    assert report["ok"] is True
    assert report["dry_run"] is True
    assert report["route"] == "session_chain"
    assert "workflow_dispatch" not in json.dumps(report)


def test_pr_comment_dry_run_never_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        route,
        "run_gh",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("posted comment")),
    )

    args = route.parse_args([]).parse_args(
        ["pr-comment", "--pr", "5885", "--body", "@copilot continue without secrets"]
    )
    report = route.post_copilot_comment(args)

    assert report == {
        "route": "pr_copilot_comment",
        "pr": 5885,
        "dry_run": True,
        "ok": True,
        "body_length": 33,
    }


def test_gh_agent_env_preserves_native_agent_task_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_TOKEN", "gho_test_token")
    monkeypatch.setenv("GITHUB_TOKEN", "ghu_test_token")
    monkeypatch.setenv("COPILOT_AGENT_TASK_TOKEN", "copilot_test_token")

    environment = route.gh_agent_env()

    assert environment["GH_TOKEN"] == "copilot_test_token"
    assert "GITHUB_TOKEN" not in environment
    assert environment["COPILOT_AGENT_TASK_TOKEN"] == "copilot_test_token"


def test_gh_agent_env_prefers_valid_local_oauth_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    runtime = tmp_path / "oauth"
    runtime.mkdir()
    (runtime / "user-tokens.json").write_text(
        json.dumps(
            {
                "access_token": "ghu_local_canary",
                "access_expires_at_epoch": 4102444800,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(route, "ROOT", tmp_path)
    monkeypatch.setenv("COPILOT_AGENT_TASK_TOKEN", "copilot_dedicated")
    monkeypatch.setenv("GH_TOKEN", "gho_arbitrary")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_arbitrary")
    monkeypatch.setitem(route.os.environ, "GITHUB_APP_USER_ACCESS_TOKEN", "ghu_env_canary")
    from scripts.ci import github_app_user_oauth as oauth

    monkeypatch.setattr(oauth, "runtime_dir", lambda: runtime)

    environment = route.gh_agent_env()

    assert environment["GH_TOKEN"] == "ghu_local_canary"
    assert "GITHUB_TOKEN" not in environment


def test_gh_agent_env_rejects_expired_and_arbitrary_tokens(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    runtime = tmp_path / "oauth"
    runtime.mkdir()
    (runtime / "user-tokens.json").write_text(
        json.dumps({"access_token": "ghu_expired", "access_expires_at_epoch": 1}),
        encoding="utf-8",
    )
    monkeypatch.setenv("GH_TOKEN", "gho_arbitrary")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_arbitrary")
    monkeypatch.setenv("GITHUB_APP_USER_ACCESS_TOKEN", "ghu_env_canary")
    monkeypatch.delenv("COPILOT_AGENT_TASK_TOKEN", raising=False)
    from scripts.ci import github_app_user_oauth as oauth

    monkeypatch.setattr(oauth, "runtime_dir", lambda: runtime)

    environment = route.gh_agent_env()

    assert "GH_TOKEN" not in environment
    assert "GITHUB_TOKEN" not in environment


def test_gh_agent_task_dry_run_builds_native_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        route,
        "gh_agent_result",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("launched task")),
    )

    args = route.parse_args([]).parse_args(
        [
            "gh-agent-task",
            "--action",
            "create",
            "--prompt",
            "Audit cloud capability readiness",
            "--base",
            "0D_base_",
            "--follow",
        ]
    )
    report = route.gh_agent_task(args)

    assert report["ok"] is True
    assert report["dry_run"] is True
    command = report["command"]
    assert command[:3] == ["gh", "agent-task", "create"]
    assert "Aries-Serpent/_codex_" in command


def test_gh_agent_task_kill_switch_blocks_execution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_KILL_SWITCH", "1")
    monkeypatch.setattr(
        route,
        "gh_agent_result",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("launched task")),
    )
    args = route.parse_args([]).parse_args(
        [
            "gh-agent-task",
            "--action",
            "create",
            "--prompt",
            "Audit readiness",
            "--base",
            "0D_base_",
            "--head",
            "copilot/session-review",
            "--execute",
        ]
    )

    report = route.gh_agent_task(args)

    assert report["ok"] is False
    assert report["error"] == "agent_kill_switch_engaged"


def test_gh_agent_task_rejects_follow_view_before_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_KILL_SWITCH", raising=False)
    monkeypatch.setattr(route, "mutation_authority_error", lambda pr_number=None: None)
    args = route.parse_args([]).parse_args(
        [
            "gh-agent-task",
            "--action",
            "view",
            "--task",
            "session-id",
            "--follow",
            "--base",
            "0D_base_",
            "--head",
            "feature/invalid",
            "--execute",
        ]
    )

    report = route.gh_agent_task(args)

    assert report["ok"] is False
    assert report["error"] == "invalid_agent_task_branch_pair"


def test_gh_agent_task_rejects_direct_0d_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_KILL_SWITCH", raising=False)
    monkeypatch.setenv("SESSION_AUTHORITY_ACKNOWLEDGED", "true")
    monkeypatch.setattr(route, "mutation_authority_error", lambda: None)
    args = route.parse_args([]).parse_args(
        [
            "gh-agent-task",
            "--action",
            "create",
            "--prompt",
            "Audit readiness",
            "--base",
            "0D_base_",
            "--head",
            "feature/invalid",
            "--execute",
        ]
    )

    report = route.gh_agent_task(args)

    assert report["ok"] is False
    assert report["error"] == "invalid_agent_task_branch_pair"


def test_gh_agent_task_failure_is_returned_as_cli_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    monkeypatch.setattr(route, "gh_agent_result", lambda *_args, **_kwargs: {"ok": False})

    result = route.main(["gh-agent-task", "--action", "list", "--execute"])

    assert result == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_live_session_chain_requires_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SESSION_AUTHORITY_ACKNOWLEDGED", raising=False)

    args = route.parse_args([]).parse_args(
        ["session-chain", "--execute", "--source-branch", "0D_base_"]
    )

    report = route.dispatch_session_chain(args)

    assert report["ok"] is False
    assert report["error"] == "session_authority_acknowledgment_required"


def test_live_pr_comment_requires_exact_pr_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SESSION_AUTHORITY_ACKNOWLEDGED", "true")
    monkeypatch.setattr(
        route,
        "mutation_authority_error",
        lambda pr_number=None, operation=None: "session_authority_pr_mismatch",
    )

    args = route.parse_args([]).parse_args(
        ["pr-comment", "--execute", "--pr", "5887", "--body", "@copilot continue"]
    )

    report = route.post_copilot_comment(args)

    assert report["ok"] is False
    assert report["error"] == "session_authority_pr_mismatch"


def test_preflight_reports_route_state_without_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        route,
        "run_local",
        lambda args, timeout=30.0: {"ok": True, "exit_code": 0, "stdout": [], "stderr": []},
    )
    monkeypatch.setattr(
        route,
        "resolve_credential",
        lambda operation, repository=None: types.SimpleNamespace(
            metadata=lambda: {
                "source": "test-source",
                "operation": operation,
                "authenticated": True,
            }
        ),
    )

    report = route.preflight()
    output = route.json.dumps(report, sort_keys=True)

    assert report["repository"] == "Aries-Serpent/_codex_"
    assert "oauth_status" in report
    assert "session_authority" in report
    assert report["live_launch_authorized"] is False
    assert "ghs_" not in output
    assert "ghp_" not in output
    assert "gho_" not in output
