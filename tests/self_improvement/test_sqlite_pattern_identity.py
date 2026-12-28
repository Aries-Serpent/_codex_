"""Session pattern identifiers remain opaque TEXT in the maintained adapters."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from aries_serpent_core.logging.pattern_event_recorder import PatternEventRecorder
from aries_serpent_core.logging.session_database import SessionDatabase
from aries_serpent_core.logging.session_db import SessionDB
from aries_serpent_core.logging.thread_safe_session_db import ThreadSafeSessionDB

Adapter = SessionDatabase | SessionDB | ThreadSafeSessionDB
AdapterType = type[SessionDatabase] | type[SessionDB] | type[ThreadSafeSessionDB]
ADAPTERS = [SessionDatabase, SessionDB, ThreadSafeSessionDB]
IDENTIFIERS = ("RP-019", "0012", "12", "000", "0", "pattern'); DROP TABLE sessions; --")


def _session(session_id: str, identifiers: tuple[str | int, ...] = ()) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "timestamp": "2026-11-02T00:00:00Z",
        "status": "pending",
        "patterns": [
            {"pattern_id": identifier, "pattern_name": "identity", "success": True}
            for identifier in identifiers
        ],
    }


def _record(
    db: Adapter,
    session_id: str,
    pattern_id: str,
    receipt_id: str | None = None,
    pattern_name: str = "identity",
) -> bool:
    recorder = db if isinstance(db, (SessionDB, ThreadSafeSessionDB)) else PatternEventRecorder(db)
    return recorder.add_pattern_to_session(
        session_id,
        pattern_id,
        pattern_name,
        success=True,
        receipt_id=receipt_id,
    )


def _raw_rows(path: Path) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(
            "SELECT *, typeof(pattern_id) FROM session_patterns ORDER BY id"
        ).fetchall()


def _identifiers(db: Adapter, session_id: str) -> list[str]:
    details = db.get_session_with_details(session_id)
    assert details is not None
    return [pattern["pattern_id"] for pattern in details["patterns"]]


@pytest.mark.parametrize("adapter_type", ADAPTERS, ids=lambda adapter: adapter.__name__)
def test_receipt_identity_deduplicates_and_rejects_conflicts_after_reopen(
    tmp_path: Path, adapter_type: AdapterType
) -> None:
    path = tmp_path / "sessions.db"
    receipt_id = '["event-1","measurement-1"]'
    db = adapter_type(str(path))
    assert db.insert_session(_session("receipt")) is True
    assert _record(db, "receipt", "RP-019", receipt_id) is True
    assert _record(db, "receipt", "RP-019", receipt_id) is False

    with pytest.raises(sqlite3.IntegrityError, match="receipt identity reused"):
        _record(db, "receipt", "RP-019", receipt_id, pattern_name="different evidence")

    details = db.get_session_with_details("receipt")
    assert details is not None
    assert details["patterns"] == [
        {
            "pattern_id": "RP-019",
            "pattern_name": "identity",
            "success": 1,
            "receipt_id": receipt_id,
        }
    ]
    del db

    reopened = adapter_type(str(path))
    assert _record(reopened, "receipt", "RP-019", receipt_id) is False
    assert reopened.get_session_with_details("receipt")["patterns"] == details["patterns"]


@pytest.mark.parametrize("adapter_type", ADAPTERS, ids=lambda adapter: adapter.__name__)
def test_insert_session_deduplicates_receipts_and_rolls_back_conflicts(
    tmp_path: Path, adapter_type: AdapterType
) -> None:
    path = tmp_path / "sessions.db"
    receipt_id = '["event-2","measurement-2"]'
    db = adapter_type(str(path))
    pattern = {
        "pattern_id": "RP-020",
        "pattern_name": "bulk receipt",
        "success": True,
        "receipt_id": receipt_id,
    }
    session = _session("bulk-receipt")
    session["patterns"] = [pattern.copy(), pattern.copy()]

    assert db.insert_session(session) is True
    details = db.get_session_with_details("bulk-receipt")
    assert details is not None
    assert len(details["patterns"]) == 1
    assert details["patterns"][0]["receipt_id"] == receipt_id

    conflict = _session("conflicting-receipt")
    conflict["patterns"] = [{**pattern, "pattern_name": "different evidence"}]
    with pytest.raises(sqlite3.IntegrityError, match="receipt identity reused"):
        db.insert_session(conflict)
    assert db.get_session("conflicting-receipt") is None


@pytest.mark.parametrize("adapter_type", ADAPTERS, ids=lambda adapter: adapter.__name__)
def test_legacy_session_pattern_table_is_migrated_without_replacing_rows(
    tmp_path: Path, adapter_type: AdapterType
) -> None:
    path = tmp_path / "sessions.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript("""
            CREATE TABLE sessions (
                session_id TEXT PRIMARY KEY,
                pr_number INTEGER,
                branch TEXT,
                timestamp TEXT,
                git_sha TEXT,
                status TEXT NOT NULL,
                agent_name TEXT,
                duration_minutes INTEGER,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE session_patterns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                pattern_id TEXT NOT NULL,
                pattern_name TEXT,
                success BOOLEAN DEFAULT 1,
                applied_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
            );
            INSERT INTO sessions (session_id, timestamp, status)
            VALUES ('legacy', '2026-11-02T00:00:00Z', 'pending');
            INSERT INTO session_patterns (session_id, pattern_id, pattern_name, success)
            VALUES ('legacy', '0007', 'legacy identity', 1);
            """)
        connection.commit()

    db = adapter_type(str(path))
    with closing(sqlite3.connect(path)) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(session_patterns)")}
    assert "receipt_id" in columns
    assert db.get_session_with_details("legacy")["patterns"][0]["receipt_id"] is None
    assert _record(db, "legacy", "RP-021", receipt_id="receipt-legacy") is True


@pytest.mark.parametrize("adapter_type", ADAPTERS, ids=lambda adapter: adapter.__name__)
@pytest.mark.parametrize("writer", ["insert", "recorder"])
def test_text_identity_survives_closed_connections_and_reopen(
    tmp_path: Path, adapter_type: AdapterType, writer: str
) -> None:
    path = tmp_path / "sessions.db"
    db = adapter_type(str(path))
    if writer == "insert":
        assert db.insert_session(_session("identity", IDENTIFIERS)) is True
    else:
        assert db.insert_session(_session("identity")) is True
        for identifier in IDENTIFIERS:
            assert _record(db, "identity", identifier) is True

    before = _raw_rows(path)
    assert [row[2] for row in before] == list(IDENTIFIERS)
    assert all(row[-1] == "text" for row in before)
    assert _identifiers(db, "identity") == list(IDENTIFIERS)

    # Adapter operations close their connections; reopening must not normalize rows.
    if isinstance(db, ThreadSafeSessionDB):
        with db._get_connection() as connection:
            columns = connection.execute("PRAGMA table_info(session_patterns)").fetchall()
    else:
        database = db._database if isinstance(db, SessionDB) else db
        with database.get_connection() as connection:
            columns = connection.execute("PRAGMA table_info(session_patterns)").fetchall()
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            connection.execute("SELECT 1")
    assert next(column[2] for column in columns if column[1] == "pattern_id") == "TEXT"
    del db

    reopened = adapter_type(str(path))
    assert _identifiers(reopened, "identity") == list(IDENTIFIERS)
    assert _raw_rows(path) == before


@pytest.mark.parametrize("adapter_type", ADAPTERS, ids=lambda adapter: adapter.__name__)
def test_legacy_numeric_insert_uses_text_affinity_without_collapsing_leading_zeros(
    tmp_path: Path, adapter_type: AdapterType
) -> None:
    path = tmp_path / "sessions.db"
    db = adapter_type(str(path))
    assert db.insert_session(_session("numeric", (12, "0012", "12", 0, "000", "0"))) is True
    before = _raw_rows(path)
    expected = ["12", "0012", "12", "0", "000", "0"]
    assert [row[2] for row in before] == expected
    assert all(row[-1] == "text" for row in before)
    del db

    reopened = adapter_type(str(path))
    assert _identifiers(reopened, "numeric") == expected
    assert _raw_rows(path) == before


@pytest.mark.parametrize("adapter_type", ADAPTERS, ids=lambda adapter: adapter.__name__)
@pytest.mark.parametrize("writer", ["insert", "recorder"])
def test_pattern_write_errors_propagate_without_partial_rows(
    tmp_path: Path, adapter_type: AdapterType, writer: str
) -> None:
    path = tmp_path / "sessions.db"
    db = adapter_type(str(path))
    assert db.insert_session(_session("existing", ("0007",))) is True
    before = _raw_rows(path)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(
            "CREATE TRIGGER reject_pattern BEFORE INSERT ON session_patterns "
            "BEGIN SELECT RAISE(ABORT, 'injected pattern write failure'); END"
        )
        connection.commit()

    with pytest.raises(sqlite3.IntegrityError, match="injected pattern write failure"):
        if writer == "insert":
            db.insert_session(_session("rejected", ("RP-019",)))
        else:
            _record(db, "existing", "RP-019")
    assert db.get_session("rejected") is None
    assert _raw_rows(path) == before
    del db

    reopened = adapter_type(str(path))
    assert reopened.get_session("rejected") is None
    assert _identifiers(reopened, "existing") == ["0007"]
    assert _raw_rows(path) == before


@pytest.mark.parametrize("adapter_type", ADAPTERS, ids=lambda adapter: adapter.__name__)
def test_recorder_foreign_key_errors_are_not_reported_as_success(
    tmp_path: Path, adapter_type: AdapterType
) -> None:
    path = tmp_path / "sessions.db"
    db = adapter_type(str(path))
    with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
        _record(db, "missing-session", "0012")
    del db

    reopened = adapter_type(str(path))
    assert reopened.get_session("missing-session") is None
    assert _raw_rows(path) == []
