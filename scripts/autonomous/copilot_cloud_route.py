#!/usr/bin/env python3
"""Redacted Copilot Cloud Agent launch and monitoring route controller."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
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

REPOSITORY = "Aries-Serpent/_codex_"
SESSION_CHAIN_WORKFLOW = "copilot-session-chain.yml"


def command_available(name: str) -> bool:
    return shutil.which(name) is not None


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
    for name in (
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "COPILOT_GITHUB_TOKEN",
        "CODEX_MASTER_KEY",
        "CODEX_BACKUP_KEY",
    ):
        environment.pop(name, None)
    return environment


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
    except (OSError, subprocess.TimeoutExpired):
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


def gh_agent_task(args: argparse.Namespace) -> dict[str, Any]:
    if args.action == "list":
        command = ["agent-task", "list", "--limit", str(args.limit)]
    elif args.action == "view":
        if not args.task:
            return {"ok": False, "error": "--task is required for view"}
        command = ["agent-task", "view", args.task]
        if args.follow:
            command.append("--follow")
        if args.log:
            command.append("--log")
    elif args.action == "create":
        if not args.prompt:
            return {"ok": False, "error": "--prompt is required for create"}
        command = ["agent-task", "create", args.prompt, "--repo", REPOSITORY, "--base", args.base]
        if args.custom_agent:
            command.extend(["--custom-agent", args.custom_agent])
        if args.follow:
            command.append("--follow")
    else:
        return {"ok": False, "error": "unsupported Agent Task action"}

    if not args.execute:
        return {"ok": True, "route": "gh_agent_task", "dry_run": True, "command": ["gh", *command]}
    result = gh_agent_result(command)
    return {"ok": result.get("ok") is True, "route": "gh_agent_task", "result": result}


def parse_args(argv: list[str] | None = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="route", required=True)

    subparsers.add_parser("preflight", help="Inspect local and GitHub route readiness")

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
    elif args.route == "session-chain":
        report = dispatch_session_chain(args)
    elif args.route == "pr-comment":
        report = post_copilot_comment(args)
    elif args.route == "gh-agent-task":
        report = gh_agent_task(args)
    else:
        parser.error("unknown route")

    print(json.dumps(report, sort_keys=True, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
