#!/usr/bin/env python3
"""Cognitive Brain healing-loop compatibility shim.

The legacy entry point delegates checks to the fail-closed autonomy core.
Active execution uses a detached Git worktree and never mutates the live
checkout directly.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]

from codex.autonomy.control_plane import (  # noqa: E402
    GovernanceControlPlane,
    GovernanceDenied,
    scrub_subprocess_environment,
)
from codex.autonomy.patch_engine import DeterministicPatchEngine  # noqa: E402
from codex.autonomy.planning import changed_files  # noqa: E402
from codex.autonomy.profile import CODESPACE_PROFILE  # noqa: E402
from codex.autonomy.provider import (  # noqa: E402
    GenerationRequest,
    ProfileProvider,
)
from codex.autonomy.worktree import WorktreeManager  # noqa: E402


def _extract_candidate_diff(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        lines = lines[1:] if lines else []
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict) and isinstance(payload.get("diff"), str):
        text = payload["diff"].strip()
    return text if "diff --git " in text else ""


def run_cmd(
    cmd: list[str],
    capture: bool = True,
    cwd: Path | None = None,
    *,
    control_plane: GovernanceControlPlane | None = None,
) -> tuple[int, str]:
    """Run a command and return ``(exit_code, output)``."""

    try:
        policy_root = Path(cwd).resolve() if cwd is not None else REPO_ROOT
        policy = control_plane or GovernanceControlPlane(policy_root)
        command = policy.validate_subprocess(tuple(cmd), import_root=policy_root)
        policy.authorize_executor_call()
        result = subprocess.run(
            command,
            capture_output=capture,
            text=True,
            cwd=cwd or REPO_ROOT,
            timeout=300,
            check=False,
            env=scrub_subprocess_environment(import_root=policy_root),
        )
        output = (result.stdout or "") + (result.stderr or "")
        if result.returncode == 0:
            policy.record_executor_success()
        else:
            policy.record_tool_failure(kind="executor", reason=output[:500])
        return result.returncode, output.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        policy.record_tool_failure(kind="executor", reason=str(exc))
        return 1, str(exc)


def check_lint(
    verbose: bool = False,
    fix: bool = False,
    repo_root: Path = REPO_ROOT,
    control_plane: GovernanceControlPlane | None = None,
) -> dict:
    """Run the Ruff check in read-only mode."""

    del fix
    python_files = [path for path in changed_files(repo_root) if path.endswith(".py")]
    if not python_files:
        return {
            "check": "lint",
            "status": "pass",
            "issues": 0,
            "auto_fixed": False,
            "details": "no changed Python files",
        }
    code, output = run_cmd(
        ["python", "-m", "ruff", "check", *python_files],
        cwd=repo_root,
        control_plane=control_plane,
    )
    issues = (
        len([line for line in output.splitlines() if line.strip()]) if output and code != 0 else 0
    )
    return {
        "check": "lint",
        "status": "pass" if code == 0 else "fail",
        "issues": issues,
        "auto_fixed": False,
        "details": output[:500] if verbose else "",
    }


def check_syntax(
    verbose: bool = False,
    repo_root: Path = REPO_ROOT,
    control_plane: GovernanceControlPlane | None = None,
) -> dict:
    """Compile key project scripts."""

    scripts = tuple(path for path in changed_files(repo_root) if path.endswith(".py"))
    failed: list[str] = []
    for script in scripts:
        path = repo_root / script
        if path.exists():
            code, output = run_cmd(
                ["python", "-m", "py_compile", str(path)],
                cwd=repo_root,
                control_plane=control_plane,
            )
            if code != 0:
                failed.append(f"{script}: {output[:100]}")
    return {
        "check": "syntax",
        "status": "pass" if not failed else "fail",
        "issues": len(failed),
        "details": "\n".join(failed)[:500] if verbose else "",
    }


def check_auto_fix(
    verbose: bool = False,
    repo_root: Path = REPO_ROOT,
    control_plane: GovernanceControlPlane | None = None,
) -> dict:
    """Run the common-issues check in check-only mode."""

    script = repo_root / "scripts" / "ci" / "auto_fix_common_issues.py"
    if not script.exists():
        return {
            "check": "auto_fix",
            "status": "skip",
            "issues": 0,
            "details": "script not found",
        }
    code, output = run_cmd(
        ["python", str(script), "--check-only"],
        cwd=repo_root,
        control_plane=control_plane,
    )
    return {
        "check": "auto_fix",
        "status": "pass" if code == 0 else "fail",
        "issues": 0 if code == 0 else 1,
        "details": output[:500] if verbose else "",
    }


def check_fragile_tests(
    verbose: bool = False,
    repo_root: Path = REPO_ROOT,
) -> dict:
    """Read the fragile-test inventory without running a mutating scanner."""

    del verbose
    json_file = repo_root / ".codex" / "fragile_tests.json"
    count = 0
    if json_file.exists():
        try:
            data = json.loads(json_file.read_text(encoding="utf-8"))
            count = len(data)
        except (OSError, json.JSONDecodeError):
            count = 0
    return {
        "check": "fragile_tests",
        "status": "info",
        "issues": count,
        "details": f"{count} fragile test files detected",
    }


def _run_single_iteration(
    dry_run: bool,
    verbose: bool,
    repo_root: Path = REPO_ROOT,
    control_plane: GovernanceControlPlane | None = None,
) -> dict:
    """Run one complete read-only G0-G5-adjacent diagnostic cycle."""

    del dry_run
    checks = [
        check_lint(
            verbose=verbose,
            fix=False,
            repo_root=repo_root,
            control_plane=control_plane,
        ),
        check_syntax(
            verbose=verbose,
            repo_root=repo_root,
            control_plane=control_plane,
        ),
        check_auto_fix(
            verbose=verbose,
            repo_root=repo_root,
            control_plane=control_plane,
        ),
        check_fragile_tests(verbose=verbose, repo_root=repo_root),
    ]
    failed = [check for check in checks if check["status"] == "fail"]
    return {
        "checks": checks,
        "status": "needs_attention" if failed else "healthy",
        "failed_count": len(failed),
    }


def run_healing_loop(
    dry_run: bool = False,
    verbose: bool = False,
    max_iterations: int = 1,
    *,
    task_id: str | None = None,
    base_sha: str | None = None,
    profile: str = CODESPACE_PROFILE,
    integrate: bool = False,
    generate_diff: bool = False,
    mock: bool = False,
    repo_root: Path = REPO_ROOT,
) -> dict:
    """Run bounded healing checks, isolating active execution in a worktree."""

    results: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "dry-run" if dry_run else "active",
        "max_iterations": max(1, min(max_iterations, 2)),
        "iterations": [],
        "checks": [],
        "overall_status": "healthy",
    }

    worktree: Path | None = None
    control_plane: GovernanceControlPlane | None = None
    manager: WorktreeManager | None = None
    recorded_base: str | None = None
    prepared_branch: str | None = None
    generated_commit_sha: str | None = None
    task = task_id or f"healing-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"

    control_plane = GovernanceControlPlane(
        repo_root,
        profile=profile,
        task_id=task,
    )
    if not dry_run:
        try:
            manager = WorktreeManager(repo_root, control_plane=control_plane)
            worktree, prepared_branch, recorded_base = manager.prepare(
                task,
                base_sha=base_sha,
            )
            results["worktree"] = {
                "status": "prepared",
                "task_id": task,
                "base_sha": recorded_base,
                "worktree": str(worktree),
            }
            if generate_diff:
                provider = ProfileProvider(
                    profile=profile,
                    repo_root=repo_root,
                    mock=mock,
                    context="8k",
                    control_plane=control_plane,
                )
                if not provider.health_check():
                    raise RuntimeError("generation provider is unavailable")
                response = provider.complete(
                    GenerationRequest(
                        prompt=(
                            f"Create a repair unified diff for task {task}. Return exactly "
                            "one unified diff only; use a/ and b/ paths; limit to 20 files "
                            "and 1000 changed lines."
                        ),
                        max_tokens=1200,
                        budget_name="8k",
                    )
                )
                diff_text = _extract_candidate_diff(response.content)
                if not diff_text:
                    raise RuntimeError("generation provider returned no unified diff")
                patch_engine = DeterministicPatchEngine(control_plane)
                patch_engine.apply_candidate_diff(worktree, diff_text)
                generated_commit_sha = manager.commit_worktree(worktree, task)
        except (GovernanceDenied, OSError, RuntimeError, ValueError) as exc:
            if worktree is not None and worktree.exists() and manager is not None:
                manager.cleanup_worktree(worktree)
            results["worktree"] = {"status": "refused", "reason": str(exc)}
            results["overall_status"] = "needs_attention"
            results["iterations"] = []
            results["checks"] = []
            results["converged"] = False
            results["total_iterations"] = 0
            results["summary"] = {
                "total_checks": 0,
                "passed": 0,
                "failed": 1,
                "skipped": 0,
                "info": 0,
            }
            return results

    iteration_root = worktree or repo_root
    safe_max_iterations = int(results["max_iterations"])
    for iteration_number in range(1, safe_max_iterations + 1):
        try:
            iteration = _run_single_iteration(
                dry_run=dry_run,
                verbose=verbose,
                repo_root=iteration_root,
                control_plane=control_plane,
            )
        except Exception:
            if worktree is not None and worktree.exists() and manager is not None:
                manager.cleanup_worktree(worktree)
            raise
        iteration["iteration"] = iteration_number
        results["iterations"].append(iteration)
        if iteration["status"] == "healthy" or dry_run:
            results["checks"] = iteration["checks"]
            break
        if control_plane is not None:
            try:
                control_plane.record_healing_pass()
            except GovernanceDenied as exc:
                results["worktree"] = {
                    "status": "refused",
                    "reason": str(exc),
                }
                break

    final = results["iterations"][-1]
    results["overall_status"] = final["status"]
    results["total_iterations"] = len(results["iterations"])
    results["converged"] = final["status"] == "healthy"

    if worktree is not None and manager is not None:
        if integrate and results["converged"] and recorded_base is not None:
            if generated_commit_sha is not None:
                try:
                    integration = manager.integrate(
                        task,
                        worktree,
                        generated_commit_sha,
                        recorded_base,
                        smoke_check=lambda: run_cmd(
                            ["python", "-m", "compileall", "-q", "src"],
                            cwd=worktree,
                            control_plane=control_plane,
                        )[0]
                        == 0,
                        expected_ref=(
                            f"refs/heads/{prepared_branch}" if prepared_branch is not None else None
                        ),
                    )
                    results["integration"] = integration
                except GovernanceDenied as exc:
                    results["integration"] = {
                        "status": "rollback_completed",
                        "reason": str(exc),
                    }
            else:
                code, diff_output = run_cmd(
                    ["git", "-C", str(worktree), "status", "--porcelain"],
                    cwd=repo_root,
                    control_plane=control_plane,
                )
                del diff_output
                if code == 0:
                    diff_code, diff_text = run_cmd(
                        ["git", "-C", str(worktree), "diff", "--stat"],
                        cwd=repo_root,
                        control_plane=control_plane,
                    )
                    del diff_code
                    if diff_text:
                        try:
                            commit_sha = manager.commit_worktree(worktree, task)
                            integration = manager.integrate(
                                task,
                                worktree,
                                commit_sha,
                                recorded_base,
                                smoke_check=lambda: run_cmd(
                                    ["python", "-m", "compileall", "-q", "src"],
                                    cwd=worktree,
                                    control_plane=control_plane,
                                )[0]
                                == 0,
                                expected_ref=(
                                    f"refs/heads/{prepared_branch}"
                                    if prepared_branch is not None
                                    else None
                                ),
                            )
                            results["integration"] = integration
                        except GovernanceDenied as exc:
                            results["integration"] = {
                                "status": "rollback_completed",
                                "reason": str(exc),
                            }
                    else:
                        manager.cleanup_worktree(worktree)
                else:
                    manager.cleanup_worktree(worktree)
        else:
            if integrate:
                results["integration"] = {
                    "status": "not_integrated",
                    "reason": "healing did not converge",
                }
            manager.cleanup_worktree(worktree)

    failed = [check for check in results["checks"] if check["status"] == "fail"]
    results["summary"] = {
        "total_checks": len(results["checks"]),
        "passed": len([check for check in results["checks"] if check["status"] == "pass"]),
        "failed": len(failed),
        "skipped": len([check for check in results["checks"] if check["status"] == "skip"]),
        "info": len([check for check in results["checks"] if check["status"] == "info"]),
    }
    return results


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Cognitive Brain autonomous healing-loop compatibility shim",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--max-iterations", type=int, default=1)
    parser.add_argument("--task-id")
    parser.add_argument("--base-sha")
    parser.add_argument(
        "--profile",
        choices=(CODESPACE_PROFILE, "codespace", "offline-workstation"),
        default=CODESPACE_PROFILE,
    )
    parser.add_argument(
        "--integrate",
        action="store_true",
        help="Allow G5 to fast-forward a committed worktree result",
    )
    parser.add_argument(
        "--generate-diff",
        action="store_true",
        help="Request an explicit provider-generated candidate diff",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Use an explicit mock provider only for development/tests",
    )
    args = parser.parse_args()

    results = run_healing_loop(
        dry_run=args.dry_run,
        verbose=args.verbose,
        max_iterations=args.max_iterations,
        task_id=args.task_id,
        base_sha=args.base_sha,
        profile=args.profile,
        integrate=args.integrate,
        generate_diff=args.generate_diff,
        mock=args.mock,
    )

    if args.json:
        print(json.dumps(results, indent=2, sort_keys=True))
    else:
        print(f"🧠 Cognitive Brain Healing Loop — {results['timestamp']}")
        print(f"   Iterations: {results['total_iterations']}/" f"{results['max_iterations']}")
        print(f"   Overall: {results['overall_status'].upper()}")
    return 1 if results["overall_status"] == "needs_attention" else 0


if __name__ == "__main__":
    raise SystemExit(main())
