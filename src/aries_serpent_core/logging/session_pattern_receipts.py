from __future__ import annotations

import sqlite3
from typing import Any


def ensure_pattern_receipt_schema(connection: sqlite3.Connection) -> None:
    cursor = connection.cursor()
    table_exists = cursor.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'session_patterns'"
    ).fetchone()
    if table_exists is None:
        cursor.execute("""
            CREATE TABLE session_patterns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                pattern_id TEXT NOT NULL,
                pattern_name TEXT,
                success BOOLEAN DEFAULT 1,
                applied_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                receipt_id TEXT,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
            )
            """)
    columns = {row[1] for row in cursor.execute("PRAGMA table_info(session_patterns)").fetchall()}
    if "receipt_id" not in columns:
        cursor.execute("ALTER TABLE session_patterns ADD COLUMN receipt_id TEXT")
    cursor.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_session_pattern_receipt
        ON session_patterns(receipt_id)
        WHERE receipt_id IS NOT NULL
        """)


def insert_session_pattern(
    cursor: sqlite3.Cursor,
    *,
    session_id: str,
    pattern_id: Any,
    pattern_name: str | None,
    success: bool = True,
    receipt_id: str | None = None,
) -> bool:
    if pattern_id is None:
        raise sqlite3.IntegrityError("pattern_id is required")
    if receipt_id is not None and (not isinstance(receipt_id, str) or not receipt_id):
        raise ValueError("receipt_id must be a non-empty string when provided")

    stored_pattern_id = str(pattern_id)
    stored_success = int(bool(success))
    expected = (session_id, stored_pattern_id, pattern_name, stored_success)
    if receipt_id is not None:
        existing = cursor.execute(
            """
            SELECT session_id, pattern_id, pattern_name, success
            FROM session_patterns
            WHERE receipt_id = ?
            """,
            (receipt_id,),
        ).fetchone()
        if existing is not None:
            if tuple(existing) == expected:
                return False
            raise sqlite3.IntegrityError("receipt identity reused with different evidence")

    try:
        cursor.execute(
            """
            INSERT INTO session_patterns
            (session_id, pattern_id, pattern_name, success, receipt_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, stored_pattern_id, pattern_name, stored_success, receipt_id),
        )
    except sqlite3.IntegrityError:
        if receipt_id is not None:
            existing = cursor.execute(
                """
                SELECT session_id, pattern_id, pattern_name, success
                FROM session_patterns
                WHERE receipt_id = ?
                """,
                (receipt_id,),
            ).fetchone()
            if existing is not None:
                if tuple(existing) == expected:
                    return False
                raise sqlite3.IntegrityError(
                    "receipt identity reused with different evidence"
                ) from None
        raise
    return cursor.rowcount > 0
