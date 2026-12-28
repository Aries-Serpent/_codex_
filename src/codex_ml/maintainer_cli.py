"""Repository-specific maintainer CLI dispatcher."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _load_script_module(module_name: str):
    try:
        return __import__(module_name, fromlist=["main"])
    except (ImportError, AttributeError, ModuleNotFoundError) as exc:
        raise RuntimeError(
            f"Maintainer module unavailable: {module_name}: {type(exc).__name__}"
        ) from exc


def main(argv: list[str] | None = None) -> int:
    arguments = list(argv if argv is not None else sys.argv[1:])
    if arguments and arguments[0] in {"init", "doctor", "verify", "heal", "daemon"}:
        from codex.autonomy.cli import main as unified_main

        return unified_main(arguments)

    parser = argparse.ArgumentParser(
        prog="codex-maintainer", description="Repository maintainer operations"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("mission-preflight", add_help=True)
    subparsers.add_parser("merge-campaign", add_help=True)
    subparsers.add_parser("exact-watch", add_help=True)
    subparsers.add_parser("test-impact", add_help=True)
    subparsers.add_parser("mcp-health", add_help=True)
    subparsers.add_parser("chronicle-import", add_help=True)

    args, remaining = parser.parse_known_args(argv if argv is not None else arguments)
    if args.command == "mission-preflight":
        module = _load_script_module("scripts.ci.mission_preflight")
        return module.main(remaining)
    if args.command == "merge-campaign":
        module = _load_script_module("scripts.ci.merge_campaign")
        return module.main(remaining)
    if args.command == "exact-watch":
        module = _load_script_module("scripts.ci.exact_ci_watch")
        return module.main(remaining)
    if args.command == "test-impact":
        module = _load_script_module("scripts.ci.test_impact")
        return module.main(remaining)
    if args.command == "mcp-health":
        module = _load_script_module("scripts.ci.mcp_health")
        return module.main(remaining)
    if args.command == "chronicle-import":
        module = _load_script_module("scripts.ci.chronicle_session_import")
        return module.main(remaining)
    print(
        json.dumps({"error": "unknown maintainer command", "command": args.command}),
        file=sys.stderr,
    )
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
