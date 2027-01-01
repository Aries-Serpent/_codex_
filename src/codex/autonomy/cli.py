"""Portable unified CLI for the dual-mode autonomous core."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Sequence

from .cache_policy import apply_cleanup, build_cache_report, plan_cleanup
from .control_plane import GovernanceControlPlane, GovernanceDenied
from .doctor import doctor_codespace, doctor_strict_offline
from .engine import AutonomyEngine
from .gates import GateRunner
from .optional_setup import OptionalSetupError, setup_lane
from .patch_engine import DeterministicPatchEngine
from .profile import CODESPACE_PROFILE, canonical_profile_name
from .ui_service import UIServiceError, start_ui_services, stop_ui_services, ui_services_status
from .provider import GenerationRequest, ProfileProvider
from .state_db import UnifiedStateDB
from .worktree import WorktreeManager

SUCCESS = 0
GATE_FAILED = 10
CIRCUIT_OPEN = 20
ROLLBACK_COMPLETED = 30
READINESS_FAILED = 40


def _repo_root() -> Path:
    return Path.cwd().resolve()


def _task_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _json_print(payload: dict[str, object]) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def _extract_candidate_diff(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:] if lines[0].lower().startswith("```") else lines
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        candidate = payload.get("diff")
        if isinstance(candidate, str):
            text = candidate.strip()
    if "diff --git " not in text:
        return ""
    return text


def _generated_healing_prompt(worktree: Path, task_id: str) -> str:
    return (
        f"Create a repair unified diff for task {task_id} in worktree {worktree}. "
        "Return exactly one unified diff only. Use a/ and b/ paths, at most 20 changed "
        "files, and at most 1000 changed lines. Do not use shell commands, prose, "
        "credentials, governance paths, .git paths, or secret/credential files."
    )


def init_command(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="codex init")
    parser.add_argument(
        "--profile",
        choices=(CODESPACE_PROFILE, "codespace", "offline-workstation"),
        default=CODESPACE_PROFILE,
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    selected_profile = canonical_profile_name(args.profile)

    root = _repo_root()
    codex_dir = root / ".codex"
    config_path = codex_dir / "config.toml"
    if codex_dir.is_symlink() or config_path.is_symlink():
        detail = "autonomy init refuses symlinked runtime paths"
        if args.json:
            _json_print({"status": "circuit_open", "detail": detail})
        else:
            print(detail, file=sys.stderr)
        return CIRCUIT_OPEN
    codex_dir.mkdir(parents=True, exist_ok=True)
    created_config = not config_path.exists()
    if created_config:
        config_path.write_text(
            f"""profile = "{selected_profile}"\n\n"""
            "[governance]\n"
            'safe_mode = "fail_closed"\n'
            "max_patch_attempts = 3\n"
            "max_healing_passes = 2\n"
            "max_tool_failures = 5\n"
            "max_wall_seconds = 1200\n"
            "max_changed_lines = 1000\n"
            "max_changed_files = 20\n"
            "model_circuit_failures = 3\n"
            "model_circuit_recovery_seconds = 600\n"
            "executor_circuit_failures = 5\n"
            "executor_circuit_recovery_seconds = 300\n\n"
            "[profiles.github-codespace-4c]\n"
            'llm_endpoint = ""\n'
            "mock_by_default = false\n"
            "workers = 4\n"
            "agent_workers = 1\n"
            "dependency_graph_workers = 1\n"
            "pytest_workers = 2\n"
            "disk_free_min_gb = 8\n"
            "disk_free_stop_gb = 6\n"
            "ram_free_min_gb = 3\n"
            "normal_storage_ceiling_gb = 24\n"
            "warn_rss_mib = 10240\n"
            "max_rss_mib = 12288\n"
            'default_context = "8k"\n'
            'maximum_context = "16k"\n'
            'provider_context = "8k"\n'
            'local_model_policy = "unsupported-larger-machine-only"\n'
            "local_model_benchmark = false\n"
            "requires_model = false\n"
            "requires_local_gguf = false\n"
            "requires_gpu = false\n"
            "requires_cloud_credentials = false\n"
            "requires_running_services = false\n\n"
            "[profiles.offline-workstation]\n"
            'llm_endpoint = "http://127.0.0.1:8080/v1"\n'
            'unix_socket = ""\n'
            'context = "16k"\n'
            "gpu_layers = -1\n"
            "cpu_offload = 0\n"
            "vram_ceiling_gb = 14.5\n"
            "nvme_free_min_gb = 100\n"
            "ram_free_min_gb = 8\n\n"
            "measured_peak_vram_gb = 0.0\n"
            "measured_gpu_layers = 0\n"
            "measured_cpu_offload = 0\n"
            "kv_cache_fit = false\n\n"
            "network_isolation_verified = false\n"
            'network_isolation_source = ""\n'
            'network_isolation_at = ""\n\n'
            'measured_peak_vram_source = ""\n'
            'measured_peak_vram_at = ""\n'
            'measured_gpu_source = ""\n'
            'measured_gpu_at = ""\n'
            'kv_cache_fit_source = ""\n'
            'kv_cache_fit_at = ""\n\n'
            "[profiles.offline-workstation.model]\n"
            'repository = ""\n'
            'filename = ""\n'
            'sha256 = ""\n'
            'local_path = ""\n',
            encoding="utf-8",
        )
    else:
        current = config_path.read_text(encoding="utf-8")
        if re.search(r"^profile\s*=", current, flags=re.MULTILINE):
            current = re.sub(
                r"^profile\s*=.*$",
                f'profile = "{selected_profile}"',
                current,
                count=1,
                flags=re.MULTILINE,
            )
        else:
            current = f'profile = "{selected_profile}"\n\n' + current
        config_path.write_text(current, encoding="utf-8")
    db = UnifiedStateDB(root)
    db.reindex()
    db.close()
    payload = {
        "status": "initialized",
        "profile": selected_profile,
        "config": str(config_path),
        "config_created": created_config,
        "database": str(root / ".codex" / "codex.sqlite"),
        "safe_mode": "fail_closed",
    }
    if args.json:
        _json_print(payload)
    else:
        print(f"initialized {selected_profile}: {config_path}")
    return SUCCESS


def doctor_command(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="codex doctor")
    parser.add_argument(
        "--profile",
        choices=(CODESPACE_PROFILE, "codespace", "offline-workstation"),
        default=CODESPACE_PROFILE,
    )
    parser.add_argument(
        "--strict-offline",
        action="store_true",
        help="Fail closed unless all strict offline readiness checks pass",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = _repo_root()
    if args.strict_offline or args.profile == "offline-workstation":
        report = doctor_strict_offline(root)
    else:
        report = doctor_codespace(root)
    payload = report.as_dict()
    if args.json:
        _json_print(payload)
    else:
        print(
            f"doctor profile={report.profile} passed={str(report.passed).lower()} exit={report.exit_code}"
        )
        for check in report.checks:
            marker = "PASS" if check.passed else "FAIL"
            print(f"[{marker}] {check.name}: {check.detail}")
    return report.exit_code


def verify_command(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="codex verify")
    parser.add_argument(
        "--profile",
        choices=(CODESPACE_PROFILE, "codespace", "offline-workstation"),
        default=CODESPACE_PROFILE,
    )
    parser.add_argument("--base")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--task-id")
    parser.add_argument(
        "--full-suite",
        action="store_true",
        help="Explicit supervised broad pytest mode; default remains changed-file focused",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = _repo_root()
    if args.profile == "offline-workstation":
        readiness = doctor_strict_offline(root)
        if not readiness.passed:
            payload = readiness.as_dict()
            if args.json:
                _json_print(payload)
            else:
                print(
                    "offline-workstation readiness failed: strict doctor exit 40",
                    file=sys.stderr,
                )
            return READINESS_FAILED
    task_id = args.task_id or _task_id("verify")
    engine = AutonomyEngine(root, profile=args.profile, task_id=task_id)
    lease_owned = False
    release_state = "failed"
    try:
        if not engine.acquire(base_sha=args.base):
            if args.json:
                _json_print({"status": "circuit_open", "detail": "task lease unavailable"})
            else:
                print("task lease unavailable", file=sys.stderr)
            return CIRCUIT_OPEN
        lease_owned = True
        try:
            with GateRunner(
                root,
                profile=args.profile,
                task_id=task_id,
                base_sha=args.base,
                head_sha=args.head,
                full_suite=args.full_suite,
            ) as runner:
                results = runner.run()
        except GovernanceDenied as exc:
            if args.json:
                _json_print({"status": "circuit_open", "detail": str(exc)})
            else:
                print(str(exc), file=sys.stderr)
            return CIRCUIT_OPEN

        passed = all(result.passed for result in results) and len(results) == 6
        release_state = "verified" if passed else "failed"
        payload = {
            "status": "passed" if passed else "failed",
            "task_id": task_id,
            "results": [result.as_dict() for result in results],
        }
        if args.json:
            _json_print(payload)
        else:
            for result in results:
                print(
                    f"{result.gate} {'PASS' if result.passed else 'FAIL'} "
                    f"exit={result.exit_code}"
                )
        if passed:
            return SUCCESS
        if results and results[-1].gate == "G5":
            return ROLLBACK_COMPLETED
        return GATE_FAILED
    finally:
        if lease_owned:
            engine.release(state=release_state)
        engine.close()


def _heal_command_impl(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="codex heal")
    parser.add_argument(
        "--profile",
        choices=(CODESPACE_PROFILE, "codespace", "offline-workstation"),
        default=CODESPACE_PROFILE,
    )
    parser.add_argument("--task-id")
    parser.add_argument("--base-sha")
    parser.add_argument(
        "--patch-file",
        help="Unified diff proposed only by a caller; never applied by the LLM",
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
    parser.add_argument(
        "--integrate",
        action="store_true",
        help="Run G5 fast-forward integration after gates pass",
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = _repo_root()
    if args.profile == "offline-workstation":
        readiness = doctor_strict_offline(root)
        if not readiness.passed:
            payload = readiness.as_dict()
            if args.json:
                _json_print(payload)
            else:
                print(
                    "offline-workstation readiness failed: strict doctor exit 40",
                    file=sys.stderr,
                )
            return READINESS_FAILED
    task_id = args.task_id or _task_id("heal")
    control_plane = GovernanceControlPlane(
        root,
        profile=args.profile,
        task_id=task_id,
    )
    manager = WorktreeManager(root, control_plane=control_plane)
    worktree = None
    try:
        worktree, prepared_branch, base_sha = manager.prepare(
            task_id,
            base_sha=args.base_sha,
        )
    except (GovernanceDenied, OSError) as exc:
        payload = {"status": "rollback_completed", "detail": str(exc)}
        if args.json:
            _json_print(payload)
        else:
            print(str(exc), file=sys.stderr)
        if "circuit" in str(exc).lower():
            return CIRCUIT_OPEN
        return ROLLBACK_COMPLETED

    commit_sha: str | None = None
    patch_engine = DeterministicPatchEngine(control_plane)
    if args.patch_file:
        patch_path = Path(args.patch_file)
        if not patch_path.is_absolute():
            patch_path = root / patch_path
        try:
            patch_path = patch_path.resolve(strict=True)
            control_plane.validate_mutation(patch_path)
            diff_text = patch_path.read_text(encoding="utf-8")
            patch_engine.apply_candidate_diff(worktree, diff_text)
            commit_sha = manager.commit_worktree(worktree, task_id)
        except (OSError, UnicodeError, GovernanceDenied) as exc:
            artifact = manager.rollback(
                task_id,
                worktree,
                base_sha,
                reason=str(exc),
            )
            payload = {
                "status": "rollback_completed",
                "detail": str(exc),
                "artifact": str(artifact),
            }
            if args.json:
                _json_print(payload)
            else:
                print(str(exc), file=sys.stderr)
            if "circuit" in str(exc).lower():
                return CIRCUIT_OPEN
            return ROLLBACK_COMPLETED

    if args.generate_diff and not args.patch_file:
        try:
            provider = ProfileProvider(
                profile=args.profile,
                repo_root=root,
                mock=args.mock,
                context="8k",
                control_plane=control_plane,
            )
            if not provider.health_check():
                raise RuntimeError("generation provider is unavailable")
            response = provider.complete(
                GenerationRequest(
                    prompt=_generated_healing_prompt(worktree, task_id),
                    max_tokens=1200,
                    budget_name="8k",
                )
            )
            diff_text = _extract_candidate_diff(response.content)
            if not diff_text:
                raise RuntimeError("generation provider returned no unified diff")
            patch_engine.apply_candidate_diff(worktree, diff_text)
            commit_sha = manager.commit_worktree(worktree, task_id)
        except (OSError, UnicodeError, GovernanceDenied, RuntimeError, ValueError) as exc:
            artifact = manager.rollback(
                task_id,
                worktree,
                base_sha,
                reason=str(exc),
            )
            payload = {
                "status": "rollback_completed",
                "detail": str(exc),
                "artifact": str(artifact),
            }
            if args.json:
                _json_print(payload)
            else:
                print(str(exc), file=sys.stderr)
            if "circuit" in str(exc).lower():
                return CIRCUIT_OPEN
            return ROLLBACK_COMPLETED

    try:
        with GateRunner(
            root,
            profile=args.profile,
            task_id=task_id,
            base_sha=base_sha,
            head_sha=commit_sha or "HEAD",
            worktree=worktree,
            commit_sha=commit_sha if args.integrate else None,
            control_plane=control_plane,
            worktree_manager=manager,
            expected_ref=f"refs/heads/{prepared_branch}",
        ) as runner:
            results = runner.run()
    except GovernanceDenied as exc:
        manager.cleanup_worktree(worktree)
        payload = {"status": "circuit_open", "detail": str(exc)}
        if args.json:
            _json_print(payload)
        else:
            print(str(exc), file=sys.stderr)
        return CIRCUIT_OPEN
    except Exception:
        if worktree.exists():
            manager.cleanup_worktree(worktree)
        raise

    passed = all(result.passed for result in results) and len(results) == 6
    payload = {
        "status": "passed" if passed else "failed",
        "task_id": task_id,
        "worktree": str(worktree),
        "commit_sha": commit_sha,
        "results": [result.as_dict() for result in results],
    }
    if args.json:
        _json_print(payload)
    else:
        for result in results:
            print(f"{result.gate} {'PASS' if result.passed else 'FAIL'}")
    if worktree.exists() and (not args.integrate or not passed or commit_sha is None):
        manager.cleanup_worktree(worktree)
    if passed:
        return SUCCESS
    if results and results[-1].gate == "G5":
        return ROLLBACK_COMPLETED
    return GATE_FAILED


def _option_value(arguments: list[str], name: str) -> str | None:
    for index, argument in enumerate(arguments):
        if argument == name and index + 1 < len(arguments):
            return arguments[index + 1]
        if argument.startswith(f"{name}="):
            return argument.split("=", 1)[1]
    return None


def heal_command(argv: Sequence[str]) -> int:
    arguments = list(argv)
    task_id = _option_value(arguments, "--task-id") or _task_id("heal")
    if _option_value(arguments, "--task-id") is None:
        arguments.extend(("--task-id", task_id))
    profile = _option_value(arguments, "--profile") or CODESPACE_PROFILE
    base_sha = _option_value(arguments, "--base-sha")
    engine = AutonomyEngine(_repo_root(), profile=profile, task_id=task_id)
    lease_owned = False
    release_state = "failed"
    try:
        if not engine.acquire(base_sha=base_sha):
            return CIRCUIT_OPEN
        lease_owned = True
        exit_code = _heal_command_impl(arguments)
        release_state = (
            "verified" if exit_code == SUCCESS else "rolled_back" if exit_code == ROLLBACK_COMPLETED else "failed"
        )
        return exit_code
    finally:
        if lease_owned:
            engine.release(state=release_state)
        engine.close()


def daemon_command(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="codex daemon")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one sequential verification cycle and exit",
    )
    parser.add_argument("--interval", type=int, default=300)
    parser.add_argument(
        "--profile",
        choices=(CODESPACE_PROFILE, "codespace", "offline-workstation"),
        default=CODESPACE_PROFILE,
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    def one_cycle() -> int:
        root = _repo_root()
        if args.profile == "offline-workstation":
            readiness = doctor_strict_offline(root)
            if not readiness.passed:
                payload = readiness.as_dict()
                if args.json:
                    _json_print(payload)
                else:
                    print(
                        "offline-workstation readiness failed: strict doctor exit 40",
                        file=sys.stderr,
                    )
                return READINESS_FAILED
        task_id = _task_id("daemon")
        engine = AutonomyEngine(root, profile=args.profile, task_id=task_id)
        lease_owned = False
        release_state = "failed"
        try:
            if not engine.acquire():
                return CIRCUIT_OPEN
            lease_owned = True
            try:
                with GateRunner(root, profile=args.profile, task_id=task_id) as runner:
                    results = runner.run()
            except GovernanceDenied as exc:
                if args.json:
                    _json_print({"status": "circuit_open", "detail": str(exc)})
                else:
                    print(str(exc), file=sys.stderr)
                return CIRCUIT_OPEN
            passed = all(result.passed for result in results) and len(results) == 6
            release_state = "verified" if passed else "failed"
            payload = {
                "status": "passed" if passed else "failed",
                "task_id": task_id,
                "results": [result.as_dict() for result in results],
            }
            if args.json:
                _json_print(payload)
            else:
                print(f"daemon cycle={'PASS' if passed else 'FAIL'} task={task_id}")
            if passed:
                return SUCCESS
            if results and results[-1].gate == "G5":
                return ROLLBACK_COMPLETED
            return GATE_FAILED
        finally:
            if lease_owned:
                engine.release(state=release_state)
            engine.close()

    if args.once:
        return one_cycle()
    interval = max(30, args.interval)
    try:
        while True:
            one_cycle()
            time.sleep(interval)
    except KeyboardInterrupt:
        return SUCCESS


def caches_command(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="codex caches")
    parser.add_argument("action", choices=("report", "clean"))
    parser.add_argument("--heavy", action="store_true")
    parser.add_argument("--apply", action="store_true", help="Apply the protected cleanup plan")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = build_cache_report(_repo_root(), heavy=args.heavy)
    if args.action == "clean":
        plan = plan_cleanup(_repo_root(), heavy=args.heavy)
        report["cleanup"] = {
            "applied": bool(args.apply),
            "plan": plan,
            "removed": apply_cleanup(plan) if args.apply else [],
        }
    if args.json:
        _json_print(report)
    else:
        print(json.dumps(report, indent=2, sort_keys=True))
    return SUCCESS


def setup_command(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="codex setup")
    parser.add_argument("lane", choices=("ui", "rust", "embedding", "training", "browser"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        payload = setup_lane(_repo_root(), args.lane)
    except OptionalSetupError as exc:
        payload = {"ok": False, "lane": args.lane, "detail": str(exc)}
        if args.json:
            _json_print(payload)
        else:
            print(str(exc), file=sys.stderr)
        return GATE_FAILED
    if args.json:
        _json_print(payload)
    else:
        print(f"setup {args.lane}: ready")
    return SUCCESS


def ui_command(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(prog="codex ui")
    parser.add_argument("action", choices=("start", "stop", "status"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "start":
            payload = start_ui_services(_repo_root())
        elif args.action == "stop":
            payload = stop_ui_services(_repo_root())
        else:
            payload = ui_services_status(_repo_root())
    except UIServiceError as exc:
        payload = {"ok": False, "action": args.action, "detail": str(exc)}
        if args.json:
            _json_print(payload)
        else:
            print(str(exc), file=sys.stderr)
        return GATE_FAILED
    if args.json:
        _json_print(payload)
    else:
        print(f"ui {args.action}: {json.dumps(payload, sort_keys=True)}")
    return SUCCESS


def maintainer_main(argv: Sequence[str] | None = None) -> int:
    """Codex-maintainer compatibility entry point."""

    arguments = list(argv if argv is not None else sys.argv[1:])
    if arguments and arguments[0] in {
        "init",
        "doctor",
        "verify",
        "heal",
        "daemon",
        "setup",
        "ui",
        "caches",
    }:
        return main(arguments)
    from codex_ml import maintainer_cli

    return maintainer_cli.main(arguments)


def codex_main(argv: Sequence[str] | None = None) -> int:
    """`codex` compatibility shim with legacy ML CLI fallback."""

    arguments = list(argv if argv is not None else sys.argv[1:])
    if arguments and arguments[0] in {
        "init",
        "doctor",
        "verify",
        "heal",
        "daemon",
        "setup",
        "ui",
        "caches",
    }:
        return main(arguments)
    try:
        from codex_ml.cli.main import cli

        return cli(arguments)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else GATE_FAILED
        return code if code is not None else SUCCESS
    except (ImportError, AttributeError) as exc:
        print(f"legacy codex CLI unavailable: {type(exc).__name__}", file=sys.stderr)
        return GATE_FAILED


def chronicle_main(argv: Sequence[str] | None = None) -> int:
    """Chronicle compatibility shim."""

    del argv
    try:
        from aries_serpent_core.cli import cli

        cli()
        return SUCCESS
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else GATE_FAILED
        return code if code is not None else SUCCESS
    except (ImportError, AttributeError) as exc:
        print(f"chronicle CLI unavailable: {type(exc).__name__}", file=sys.stderr)
        return GATE_FAILED


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(argv if argv is not None else sys.argv[1:])
    if arguments in (["-h"], ["--help"]):
        print("usage: codex {init,doctor,verify,heal,daemon,setup,ui,caches}")
        return SUCCESS
    if not arguments:
        print(
            "usage: codex {init,doctor,verify,heal,daemon,setup,ui,caches}",
            file=sys.stderr,
        )
        return GATE_FAILED
    command, remaining = arguments[0], arguments[1:]
    if command == "init":
        return init_command(remaining)
    if command == "doctor":
        return doctor_command(remaining)
    if command == "verify":
        return verify_command(remaining)
    if command == "heal":
        return heal_command(remaining)
    if command == "daemon":
        return daemon_command(remaining)
    if command == "setup":
        return setup_command(remaining)
    if command == "ui":
        return ui_command(remaining)
    if command == "caches":
        return caches_command(remaining)
    print(f"unknown codex command: {command}", file=sys.stderr)
    return GATE_FAILED


if __name__ == "__main__":
    raise SystemExit(main())
