#!/usr/bin/env python3
"""Canonicalize bounded session evidence into the local Chronicle/session SQLite store."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from aries_serpent_core.logging.session_database import SessionDatabase

SECRET_KEY_PARTS = ("token", "secret", "password", "private_key", "credential", "authorization")


def sanitize_payload(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(part in lowered for part in SECRET_KEY_PARTS):
                continue
            sanitized[str(key)] = sanitize_payload(item)
        return sanitized
    if isinstance(value, list):
        return [sanitize_payload(item) for item in value]
    return value


def read_records(path: str | None) -> list[dict[str, Any]]:
    if not path:
        data = sys.stdin.read()
    else:
        data = Path(path).read_text(encoding="utf-8")
    if not data.strip():
        return []
    records: list[dict[str, Any]] = []
    try:
        parsed = json.loads(data)
        if isinstance(parsed, dict):
            records.append(parsed)
        elif isinstance(parsed, list):
            records.extend(item for item in parsed if isinstance(item, dict))
    except json.JSONDecodeError:
        for line in data.splitlines():
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            if isinstance(item, dict):
                records.append(item)
    return [sanitize_payload(record) for record in records]


def import_records(records: Iterable[dict[str, Any]], db_path: str, defaults: dict[str, Any]) -> dict[str, Any]:
    database = SessionDatabase(db_path)
    imported = 0
    duplicate = 0
    for record in records:
        session_id = str(record.get("session_id") or defaults.get("session_id") or "")
        if not session_id:
            continue
        payload = dict(defaults)
        payload.update(record)
        payload["session_id"] = session_id
        payload["status"] = str(payload.get("status") or "complete")
        if payload["status"] not in {"pending", "in-progress", "complete", "failed"}:
            payload["status"] = "complete"
        payload.setdefault("timestamp", __import__("datetime").datetime.now(__import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        try:
            database.insert_session(payload)
            imported += 1
        except sqlite3.IntegrityError:
            duplicate += 1
    return {"database": db_path, "imported": imported, "duplicates": duplicate, "records": imported + duplicate}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input")
    parser.add_argument("--db", default=".codex/sessions.db")
    parser.add_argument("--session-id")
    parser.add_argument("--pr-number", type=int)
    parser.add_argument("--sha")
    parser.add_argument("--branch")
    parser.add_argument("--lane")
    parser.add_argument("--status", choices=("pending", "in-progress", "complete", "failed"), default="complete")
    parser.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        records = read_records(args.input)
        defaults = {
            "session_id": args.session_id,
            "pr_number": args.pr_number,
            "git_sha": args.sha,
            "branch": args.branch,
            "lane_bucket": args.lane,
            "status": args.status,
        }
        report = import_records(records, args.db, defaults)
    except (OSError, sqlite3.Error, json.JSONDecodeError, ValueError) as exc:
        report = {"database": args.db, "imported": 0, "duplicates": 0, "records": 0, "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(report, indent=2, sort_keys=True))
        return 3
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
