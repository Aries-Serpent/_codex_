#!/usr/bin/env python3
"""Redacted Copilot Cloud Agent launch and monitoring route controller."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.ci._token_resolver import (  # noqa: E402
    TokenResolutionError,
    resolve_credential,
    run_gh,
)
from scripts.ci.copilot_agent_task import (
    kill_switch_engaged,
)
from scripts.ci.copilot_agent_task import preflight as agent_task_preflight  # noqa: E402
from scripts.ci.copilot_agent_task import validate_branch_pair

REPOSITORY = "Aries-Serpent/_codex_"
SESSION_CHAIN_WORKFLOW = "copilot-session-chain.yml"


def command_available(name: str) -> bool:
    return shutil.which(name) is not None


def startup_packet_path() -> Path:
    runtime_packet = ROOT / ".codex" / "runtime" / "session_startup_packet.json"
    if runtime_packet.is_file():
        return runtime_packet
    return ROOT / ".codex" / "session_startup_packet.json"


def run_local(args: list[str], *, timeout: float = 30.0) -> dict[str, Any]:
    try:
        result = subprocess.run(
            args,
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=os.environ.copy(),
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"ok": False, "error": "process_error"}
    return {
        "ok": result.returncode == 0,
        "exit_code": result.returncode,
        "stdout": result.stdout.strip().splitlines()[:30],
        "stderr": result.stderr.strip().splitlines()[:30],
    }


def gh_agent_env() -> dict[str, str]:
    environment = os.environ.copy()
    dedicated_agent_token = environment.get("COPILOT_AGENT_TASK_TOKEN", "").strip()
    environment.pop("GH_TOKEN", None)
    environment.pop("GITHUB_TOKEN", None)
    from scripts.ci.github_app_user_oauth import runtime_dir

    local_access_token = ""
    try:
        tokens = runtime_dir() / "user-tokens.json"
        payload = json.loads(tokens.read_text(encoding="utf-8"))
        access_token = str(payload.get("access_token", "") or "").strip()
        expires_at = str(payload.get("access_expires_at", "") or "").strip()
        expires_epoch = payload.get("access_expires_at_epoch")
        try:
            unexpired = int(expires_epoch) > int(datetime.now(timezone.utc).timestamp())
        except (TypeError, ValueError):
            unexpired = bool(
                expires_at
                and expires_at > datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            )
        if access_token and unexpired:
            local_access_token = access_token
    except (OSError, json.JSONDecodeError, RuntimeError):
        local_access_token = ""

    if local_access_token:
        environment["GH_TOKEN"] = local_access_token
    elif dedicated_agent_token:
        environment["GH_TOKEN"] = dedicated_agent_token
    return environment


def mutation_authority_error(
    *, pr_number: int | None = None, operation: str | None = None
) -> str | None:
    if os.environ.get("SESSION_AUTHORITY_ACKNOWLEDGED", "").strip().lower() != "true":
        return "session_authority_acknowledgment_required"

    packet_path = startup_packet_path()
    try:
        packet = json.loads(packet_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError, KeyError):
        return "session_authority_packet_missing_or_stale"
    if packet.get("artifact_state") == "historical":
        return "session_authority_packet_historical"

    session_context = packet.get("session_context")
    if not isinstance(session_context, dict):
        return "session_authority_packet_missing_or_stale"

    authority = session_context.get("authority")
    if not isinstance(authority, dict):
        return "session_authority_packet_missing_or_stale"
    observed_at = authority.get("observed_at")
    freshness_ttl = authority.get("freshness_ttl_seconds")
    try:
        observed = datetime.fromisoformat(str(observed_at).replace("Z", "+00:00"))
        ttl = int(str(freshness_ttl))
    except (TypeError, ValueError):
        return "session_authority_packet_missing_or_stale"
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=timezone.utc)
    age = int((datetime.now(timezone.utc) - observed.astimezone(timezone.utc)).total_seconds())
    if age < 0 or age > ttl or authority.get("freshness") != "fresh":
        return "session_authority_packet_missing_or_stale"

    branch_result = subprocess.run(
        ["git", "branch", "--show-current"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    head_result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    branch = branch_result.stdout.strip() if branch_result.returncode == 0 else ""
    head = head_result.stdout.strip() if head_result.returncode == 0 else ""

    if branch != session_context.get("branch"):
        return "session_authority_branch_mismatch"
    if head != str(session_context.get("head_sha", "")):
        return "session_authority_head_mismatch"
    if pr_number is not None and pr_number != session_context.get("active_pr_number"):
        return "session_authority_pr_mismatch"
    if operation is not None:
        operation_plan = authority.get("operation_plan")
        receipt = operation_plan.get(operation) if isinstance(operation_plan, dict) else None
        if not isinstance(receipt, dict) or receipt.get("state") != "verified":
            return "session_authority_operation_not_authorized"

        resolver_operation = {
            "workflow.dispatch": "workflow_dispatch",
            "pull_request.comment": "pr_comment",
            "pull_request.create": "pull_request_write",
            "pull_request.merge": "pull_request_write",
            "branch.push": "pull_request_write",
            "admin_write": "admin_write",
        }.get(operation)
        if resolver_operation is not None:
            try:
                resolution = resolve_credential(
                    resolver_operation,
                    repository=REPOSITORY,
                )
            except Exception:
                return "session_authority_live_credential_unavailable"
            if getattr(resolution, "authenticated", False) is not True or getattr(
                resolution, "repository", REPOSITORY
            ) not in (None, REPOSITORY):
                return "session_authority_live_credential_unavailable"
    return None


def launch_policy_error(*, base: str = "", head: str = "") -> str | None:
    if kill_switch_engaged():
        return "agent_kill_switch_engaged"
    if not validate_branch_pair(base, head):
        return "invalid_agent_task_branch_pair"
    return None


def gh_agent_result(args: list[str], *, timeout: float = 30.0) -> dict[str, Any]:
    try:
        result = subprocess.run(
            ["gh", *args],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=gh_agent_env(),
        )
    except subprocess.TimeoutExpired as exc:
        stdout = (
            exc.stdout.decode(errors="replace")
            if isinstance(exc.stdout, bytes)
            else str(exc.stdout or "")
        )
        stderr = (
            exc.stderr.decode(errors="replace")
            if isinstance(exc.stderr, bytes)
            else str(exc.stderr or "")
        )
        return {
            "ok": False,
            "timed_out": True,
            "error": "process_timeout",
            "stdout": stdout.strip().splitlines()[:30],
            "stderr": stderr.strip().splitlines()[:30],
        }
    except OSError:
        return {"ok": False, "error": "process_error"}
    return {
        "ok": result.returncode == 0,
        "exit_code": result.returncode,
        "stdout": result.stdout.strip().splitlines()[:30],
        "stderr": result.stderr.strip().splitlines()[:30],
    }


def preflight() -> dict[str, Any]:
    gh = run_local(["gh", "--version"])
    copilot = run_local(["copilot", "--version"])
    gh_auth = run_local(["gh", "auth", "status", "--hostname", "github.com"])
    gh_agent_help = run_local(["gh", "agent-task", "--help"])
    copilot_help = run_local(["copilot", "--help"])
    oauth_status = run_local(
        [sys.executable, "scripts/ci/github_app_user_oauth.py", "--status", "--json"]
    )

    oauth_status_payload: dict[str, Any] = {}
    if oauth_status["ok"]:
        for line in oauth_status["stdout"]:
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                oauth_status_payload = {
                    "ok": bool(parsed.get("ok")),
                    "user_token_present": bool(parsed.get("user_token_present")),
                    "refresh_token_present": bool(parsed.get("refresh_token_present")),
                    "access_token_valid": bool(parsed.get("access_token_valid")),
                    "access_token_source": str(parsed.get("access_token_source", "none")),
                    "refresh_token_source": str(parsed.get("refresh_token_source", "none")),
                }
                break

    session_authority_error = mutation_authority_error()
    session_authority_status = {
        "acknowledged": os.environ.get("SESSION_AUTHORITY_ACKNOWLEDGED", "").strip().lower()
        == "true",
        "packet_status": ("blocked" if session_authority_error else "ready"),
        "blocker": session_authority_error,
    }

    session_chain = ROOT / ".github" / "workflows" / SESSION_CHAIN_WORKFLOW
    try:
        resolution = resolve_credential("workflow_dispatch", repository=REPOSITORY)
        workflow_identity = resolution.metadata()
    except TokenResolutionError:
        workflow_identity = {
            "authenticated": False,
            "source": None,
            "operation": "workflow_dispatch",
        }

    try:
        pr_resolution = resolve_credential("pr_comment", repository=REPOSITORY)
        pr_identity = pr_resolution.metadata()
    except TokenResolutionError:
        pr_identity = {"authenticated": False, "source": None, "operation": "pr_comment"}

    return {
        "ok": True,
        "repository": REPOSITORY,
        "gh": gh,
        "copilot_cli": copilot,
        "gh_auth": gh_auth,
        "gh_agent_task_help": gh_agent_help,
        "copilot_help": copilot_help,
        "oauth_status": oauth_status_payload,
        "session_authority": session_authority_status,
        "session_chain_workflow": {
            "exists": session_chain.is_file(),
            "path": str(session_chain.relative_to(ROOT)),
        },
        "workflow_dispatch_identity": workflow_identity,
        "pr_comment_identity": pr_identity,
        "live_launch_authorized": False,
    }


def dispatch_session_chain(args: argparse.Namespace) -> dict[str, Any]:
    report: dict[str, Any] = {
        "route": "session_chain",
        "workflow": SESSION_CHAIN_WORKFLOW,
        "source_branch": args.source_branch,
        "dry_run": not args.execute,
    }
    if not args.execute:
        report["ok"] = True
        report["command"] = [
            "gh",
            "workflow",
            "run",
            SESSION_CHAIN_WORKFLOW,
            "--ref",
            args.source_branch,
            "-f",
            f"source_branch={args.source_branch}",
            "-f",
            f"session_title={args.session_title}",
        ]
        return report

    authority_error = mutation_authority_error(operation="workflow.dispatch")
    if authority_error:
        return {"ok": False, "route": "session_chain", "error": authority_error}

    gh_args = [
        "workflow",
        "run",
        SESSION_CHAIN_WORKFLOW,
        "--ref",
        args.source_branch,
        "-f",
        f"source_branch={args.source_branch}",
        "-f",
        f"session_title={args.session_title}",
        "-f",
        f"continuation_prompt={args.prompt}",
        "-f",
        f"custom_agent={args.custom_agent}",
        "-f",
        f"model={args.model}",
        "-f",
        f"create_pull_request={str(args.create_pr).lower()}",
        "-f",
        f"auto_start={str(args.auto_start).lower()}",
        "-f",
        f"merge_when_ready={str(args.merge_when_ready).lower()}",
    ]
    try:
        result = run_gh(
            gh_args,
            operation="workflow_dispatch",
            cwd=ROOT,
            timeout=60,
            repository=REPOSITORY,
        )
    except TokenResolutionError as exc:
        return {"ok": False, "route": "session_chain", "error": str(exc)}
    return {
        "ok": result.returncode == 0,
        "route": "session_chain",
        "exit_code": result.returncode,
        "stdout": result.stdout.strip().splitlines()[:20],
        "stderr": result.stderr.strip().splitlines()[:20],
    }


def post_copilot_comment(args: argparse.Namespace) -> dict[str, Any]:
    if not args.pr:
        return {"ok": False, "error": "--pr is required"}

    body = (
        args.body
        or "@copilot /plan\n\nContinue the repository objective and verify all changes before stopping."
    )
    report: dict[str, Any] = {
        "route": "pr_copilot_comment",
        "pr": args.pr,
        "dry_run": not args.execute,
    }
    if not args.execute:
        report["ok"] = True
        report["body_length"] = len(body)
        return report

    policy_error = launch_policy_error()
    if policy_error:
        return {"ok": False, "route": "pr_copilot_comment", "error": policy_error}
    authority_error = mutation_authority_error(pr_number=args.pr, operation="pull_request.comment")
    if authority_error:
        return {"ok": False, "route": "pr_copilot_comment", "error": authority_error}

    temporary = ROOT / ".codex" / "runtime" / "copilot-route-comment.md"
    temporary.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_text(body + "\n", encoding="utf-8")
    try:
        result = run_gh(
            ["pr", "comment", str(args.pr), "--repo", REPOSITORY, "--body-file", str(temporary)],
            operation="pr_comment",
            cwd=ROOT,
            timeout=60,
            repository=REPOSITORY,
        )
    except TokenResolutionError as exc:
        return {"ok": False, "route": "pr_copilot_comment", "error": str(exc)}
    finally:
        temporary.unlink(missing_ok=True)

    return {
        "ok": result.returncode == 0,
        "route": "pr_copilot_comment",
        "pr": args.pr,
        "exit_code": result.returncode,
        "stderr": result.stderr.strip().splitlines()[:20],
    }


def refresh_authority() -> dict[str, Any]:
    os.environ.pop("SESSION_AUTHORITY_ACKNOWLEDGED", None)
    profile = Path.home() / ".codex_env"
    try:
        existing = profile.read_text(encoding="utf-8") if profile.is_file() else ""
        surviving = [
            line
            for line in existing.splitlines()
            if line != "export SESSION_AUTHORITY_ACKNOWLEDGED=true"
        ]
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text(
            "\n".join(surviving) + ("\n" if surviving else ""),
            encoding="utf-8",
        )
    except OSError:
        # Profile cleanup is best-effort; it must not block authority refresh.
        pass

    probe = run_local(
        [
            sys.executable,
            "scripts/ci/session_access_probe.py",
            "--require-authority",
            "--runtime-only",
            "--json",
        ],
        timeout=120.0,
    )
    if not probe.get("ok"):
        return {
            "ok": False,
            "route": "refresh_authority",
            "error": "session_authority_refresh_failed",
        }

    runtime_packet = ROOT / ".codex" / "runtime" / "session_startup_packet.json"
    runtime_packet.parent.mkdir(parents=True, exist_ok=True)
    runtime_manifest = ROOT / ".codex" / "runtime" / "session_access_manifest.json"
    refresh_packet = run_local(
        [
            sys.executable,
            "-m",
            "scripts.ci.startup_health",
            "--manifest",
            str(runtime_manifest),
            "--output",
            str(runtime_packet),
        ],
        timeout=120.0,
    )
    if not refresh_packet.get("ok"):
        return {"ok": False, "route": "refresh_authority", "error": "startup_packet_refresh_failed"}

    validate_packet = run_local(
        [
            sys.executable,
            "-m",
            "scripts.ci.startup_health",
            "--validate",
            "--output",
            str(runtime_packet),
        ],
        timeout=120.0,
    )
    if not validate_packet.get("ok"):
        return {
            "ok": False,
            "route": "refresh_authority",
            "error": "startup_packet_validation_failed",
        }

    os.environ["SESSION_AUTHORITY_ACKNOWLEDGED"] = "true"
    profile = Path.home() / ".codex_env"
    try:
        profile.parent.mkdir(parents=True, exist_ok=True)
        existing = profile.read_text(encoding="utf-8") if profile.is_file() else ""
        line = "export SESSION_AUTHORITY_ACKNOWLEDGED=true\n"
        if line not in existing:
            profile.write_text(existing + line, encoding="utf-8")
        profile.chmod(0o600)
    except OSError:
        # Best-effort shell-profile persistence; the live environment is already updated.
        return {
            "ok": True,
            "route": "refresh_authority",
            "acknowledged": True,
            "packet_validated": True,
            "profile_persisted": False,
        }

    return {
        "ok": True,
        "route": "refresh_authority",
        "acknowledged": True,
        "packet_validated": True,
        "profile_persisted": True,
    }


def gh_agent_task(args: argparse.Namespace) -> dict[str, Any]:
    if args.action == "list":
        command = ["agent-task", "list", "--limit", str(args.limit)]
    elif args.action == "view":
        if not args.task:
            return {"ok": False, "error": "--task is required for view"}
        head = args.head.strip()
        if args.follow and not head:
            branch_result = subprocess.run(
                ["git", "branch", "--show-current"],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
            head = branch_result.stdout.strip() if branch_result.returncode == 0 else ""
        command = ["agent-task", "view", args.task]
        if args.follow:
            command.append("--follow")
        if args.log:
            command.append("--log")
    elif args.action == "create":
        if not args.prompt:
            return {"ok": False, "error": "--prompt is required for create"}
        head = args.head.strip()
        if not head:
            branch_result = subprocess.run(
                ["git", "branch", "--show-current"],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
            head = branch_result.stdout.strip() if branch_result.returncode == 0 else ""
        command = ["agent-task", "create", args.prompt, "--repo", REPOSITORY, "--base", args.base]
        if args.custom_agent:
            command.extend(["--custom-agent", args.custom_agent])
        if args.follow:
            command.append("--follow")
    else:
        return {"ok": False, "error": "unsupported Agent Task action"}

    if not args.execute:
        return {"ok": True, "route": "gh_agent_task", "dry_run": True, "command": ["gh", *command]}
    if args.action == "create" or (args.action == "view" and args.follow):
        policy_error = launch_policy_error(base=args.base, head=head)
        if policy_error:
            return {"ok": False, "route": "gh_agent_task", "error": policy_error}
        launch_environment = gh_agent_env()
        launch_token = launch_environment.get("GH_TOKEN", "").strip()
        preflight = agent_task_preflight(
            args.prompt,
            owner="Aries-Serpent",
            repo="_codex_",
            token=launch_token or None,
            environ=launch_environment,
            base_branch=args.base,
            head_branch=head,
            probe_agent_tasks=True,
        )
        if not preflight.get("allowed"):
            return {
                "ok": False,
                "route": "gh_agent_task",
                "error": "agent_task_preflight_denied",
                "blocked_reasons": preflight.get("blocked_reasons", []),
            }
    elif kill_switch_engaged():
        return {"ok": False, "route": "gh_agent_task", "error": "agent_kill_switch_engaged"}
    if args.action == "create":
        authority_error = mutation_authority_error(operation="pull_request.create")
    else:
        authority_error = mutation_authority_error()
    if authority_error:
        return {"ok": False, "route": "gh_agent_task", "error": authority_error}
    timeout = 30.0
    if args.follow:
        timeout = float(os.environ.get("COPILOT_AGENT_TASK_FOLLOW_TIMEOUT_SECONDS", "600"))
    result = gh_agent_result(command, timeout=timeout)
    if args.follow and result.get("timed_out"):
        return {
            "ok": True,
            "route": "gh_agent_task",
            "monitoring": "timed_out",
            "result": result,
        }
    return {"ok": result.get("ok") is True, "route": "gh_agent_task", "result": result}


def parse_args(argv: list[str] | None = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="route", required=True)

    subparsers.add_parser("preflight", help="Inspect local and GitHub route readiness")
    subparsers.add_parser(
        "refresh-authority",
        help="Refresh and acknowledge the live repository session authority",
    )

    workflow = subparsers.add_parser(
        "session-chain", help="Dispatch the repository session-chain workflow"
    )
    workflow.add_argument("--execute", action="store_true")
    workflow.add_argument("--source-branch", choices=("0D_base_", "main"), default="0D_base_")
    workflow.add_argument("--session-title", default="Continue agent capability implementation")
    workflow.add_argument(
        "--prompt",
        default="Continue the repository objective and verify all changes before stopping.",
    )
    workflow.add_argument("--custom-agent", default="cognitive-brain-manager")
    workflow.add_argument("--model", default="claude-sonnet-4.6")
    workflow.add_argument("--create-pr", dest="create_pr", action="store_true", default=True)
    workflow.add_argument("--no-create-pr", dest="create_pr", action="store_false")
    workflow.add_argument("--auto-start", dest="auto_start", action="store_true", default=True)
    workflow.add_argument("--no-auto-start", dest="auto_start", action="store_false")
    workflow.add_argument("--merge", dest="merge_when_ready", action="store_true", default=False)

    comment = subparsers.add_parser("pr-comment", help="Post an @copilot PR comment")
    comment.add_argument("--pr", type=int)
    comment.add_argument("--body", default="")
    comment.add_argument("--execute", action="store_true")

    agent_task = subparsers.add_parser(
        "gh-agent-task", help="List/view/create native gh agent tasks"
    )
    agent_task.add_argument("--action", choices=("list", "view", "create"), required=True)
    agent_task.add_argument("--task", default="")
    agent_task.add_argument("--prompt", default="")
    agent_task.add_argument("--base", default="0D_base_")
    agent_task.add_argument("--head", default="")
    agent_task.add_argument("--custom-agent", default="")
    agent_task.add_argument("--limit", type=int, default=10)
    agent_task.add_argument("--follow", action="store_true")
    agent_task.add_argument("--log", action="store_true")
    agent_task.add_argument("--execute", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = parse_args(argv)
    args = parser.parse_args(argv)

    if args.route == "preflight":
        report = preflight()
    elif args.route == "refresh-authority":
        report = refresh_authority()
    elif args.route == "session-chain":
        report = dispatch_session_chain(args)
    elif args.route == "pr-comment":
        report = post_copilot_comment(args)
    elif args.route == "gh-agent-task":
        report = gh_agent_task(args)
    else:
        parser.error("unknown route")

    # Emit a stable allowlist instead of nested command/API payloads.  This keeps
    # subprocess stdout, stderr, and hosted task metadata out of CLI logs.
    if args.route == "gh-agent-task":
        output = {
            "ok": bool(report.get("ok")),
            "route": "gh_agent_task",
            "dry_run": bool(report.get("dry_run")),
            "error": str(report.get("error", "")),
            "blocked_reasons": list(report.get("blocked_reasons", [])),
        }
    elif args.route == "refresh-authority":
        output = {
            "ok": bool(report.get("ok")),
            "route": "refresh_authority",
            "acknowledged": bool(report.get("acknowledged")),
            "packet_validated": bool(report.get("packet_validated")),
            "error": str(report.get("error", "")),
        }
    elif args.route == "preflight":
        output = {
            "ok": bool(report.get("ok")),
            "route": "preflight",
            "live_launch_authorized": bool(report.get("live_launch_authorized")),
        }
    else:
        output = {
            "ok": bool(report.get("ok")),
            "route": str(report.get("route", "")),
        }
    print(json.dumps(output, sort_keys=True, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
