#!/usr/bin/env python3
"""Standalone entry point for deterministic living-document synchronization."""

from __future__ import annotations

import argparse
import sys
from importlib import import_module
from pathlib import Path

if __package__:
    updater = import_module(".update_cognitive_brain", __package__)
else:
    # Allow direct execution from the repository root without requiring installation.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    updater = import_module("update_cognitive_brain")
living_doc_sync = updater.living_doc_sync


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=".codex/session_logs.db")
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--check-freshness-only",
        action="store_true",
        help="Check living-document freshness without synchronizing session events",
    )
    args = parser.parse_args()
    if args.check_freshness_only:
        try:
            from scripts.ci import startup_health
        except ImportError:
            sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
            from scripts.ci import startup_health
        repo_root = args.repo_root.resolve()
        db_path = Path(args.db).expanduser()
        if not db_path.is_absolute():
            db_path = (repo_root / db_path).resolve()
        document_paths = tuple(
            repo_root / path.relative_to(startup_health.ROOT)
            for path in startup_health.LIVING_DOC_PATHS
        )
        stale = startup_health._living_docs_stale(
            db_path=db_path,
            paths=document_paths,
        )
        print("living-doc-freshness: stale" if stale else "living-doc-freshness: fresh")
        return 1 if stale else 0
    return living_doc_sync(Path(args.db), args.repo_root, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
