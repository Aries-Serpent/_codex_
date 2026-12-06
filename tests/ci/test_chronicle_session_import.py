"""Focused tests for bounded Chronicle session evidence importer."""

from __future__ import annotations

import json

from scripts.ci import chronicle_session_import as importer


def test_sanitize_payload_removes_secret_fields() -> None:
    payload = {"session_id": "session-1", "authorization": "Bearer secret", "nested": {"api_token": "value"}, "outcome": "pass"}

    sanitized = importer.sanitize_payload(payload)

    assert "authorization" not in sanitized
    assert "api_token" not in sanitized["nested"]
    assert sanitized["outcome"] == "pass"


def test_import_records_to_session_database(tmp_path) -> None:
    db = tmp_path / "sessions.db"
    records = [{
        "session_id": "session-1",
        "pr_number": 5907,
        "branch": "copilot/sub-pr-dependency-fold-5903-5905",
        "git_sha": "8" * 40,
        "lane_bucket": "P1",
        "status": "complete",
        "timestamp": "2026-12-06T03:24:00Z",
    }]

    report = importer.import_records(records, str(db), {})

    assert report["imported"] == 1
    assert report["duplicates"] == 0


def test_import_jsonl(tmp_path) -> None:
    source = tmp_path / "session.jsonl"
    source.write_text(json.dumps({"session_id": "session-1", "status": "complete"}) + "\n", encoding="utf-8")

    records = importer.read_records(str(source))

    assert records == [{"session_id": "session-1", "status": "complete"}]
