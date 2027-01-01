"""Unified incremental SQLite state and episodic-learning engine."""

from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
import os
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Mapping, Sequence

from .control_plane import (
    GovernanceControlPlane,
    normalized_absolute_path,
    scrub_subprocess_environment,
    validate_git_revision,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    language TEXT,
    reindexed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS symbols (
    id INTEGER PRIMARY KEY,
    file_path TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    line_start INTEGER NOT NULL,
    line_end INTEGER NOT NULL,
    signature TEXT,
    qualified_name TEXT NOT NULL,
    FOREIGN KEY(file_path) REFERENCES files(path) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS edges (
    caller_id INTEGER NOT NULL,
    callee_name TEXT NOT NULL,
    kind TEXT NOT NULL,
    FOREIGN KEY(caller_id) REFERENCES symbols(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    file_path TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    text TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    FOREIGN KEY(file_path) REFERENCES files(path) ON DELETE CASCADE
);

CREATE VIRTUAL TABLE IF NOT EXISTS fts_chunks USING fts5(
    text,
    file_path UNINDEXED,
    start_line UNINDEXED,
    end_line UNINDEXED,
    content='chunks',
    content_rowid='id'
);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    lease_owner TEXT,
    lease_until TEXT,
    base_sha TEXT,
    retries INTEGER NOT NULL DEFAULT 0,
    counters_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    task_id TEXT,
    gate TEXT NOT NULL,
    passed INTEGER NOT NULL CHECK(passed IN (0,1)),
    exit_code INTEGER NOT NULL,
    evidence_path TEXT,
    changed_files_json TEXT NOT NULL DEFAULT '[]',
    hashes_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS episodes (
    id TEXT PRIMARY KEY,
    task_id TEXT,
    traceback_signature TEXT,
    diff_hash TEXT,
    outcome TEXT NOT NULL,
    gate_verified INTEGER NOT NULL CHECK(gate_verified IN (0,1)),
    success INTEGER NOT NULL CHECK(success IN (0,1)),
    summary TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS patterns (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    signature TEXT NOT NULL,
    fix_template TEXT,
    rank INTEGER NOT NULL DEFAULT 0,
    episode_count INTEGER NOT NULL DEFAULT 0,
    anti_pattern INTEGER NOT NULL CHECK(anti_pattern IN (0,1)),
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_symbols_file ON symbols(file_path);
CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name);
CREATE INDEX IF NOT EXISTS idx_edges_caller ON edges(caller_id);
CREATE INDEX IF NOT EXISTS idx_chunks_file ON chunks(file_path);
CREATE INDEX IF NOT EXISTS idx_tasks_state ON tasks(state);
CREATE INDEX IF NOT EXISTS idx_runs_task_gate ON runs(task_id, gate);
CREATE INDEX IF NOT EXISTS idx_episodes_verified ON episodes(gate_verified, success);
CREATE INDEX IF NOT EXISTS idx_patterns_rank ON patterns(rank DESC);

CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO fts_chunks(rowid, text, file_path, start_line, end_line)
    VALUES (new.id, new.text, new.file_path, new.start_line, new.end_line);
END;

CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO fts_chunks(fts_chunks, rowid, text, file_path, start_line, end_line)
    VALUES ('delete', old.id, old.text, old.file_path, old.start_line, old.end_line);
END;

CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON chunks BEGIN
    INSERT INTO fts_chunks(fts_chunks, rowid, text, file_path, start_line, end_line)
    VALUES ('delete', old.id, old.text, old.file_path, old.start_line, old.end_line);
    INSERT INTO fts_chunks(rowid, text, file_path, start_line, end_line)
    VALUES (new.id, new.text, new.file_path, new.start_line, new.end_line);
END;
"""


def _utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_codexignore(repo_root: Path) -> tuple[str, ...]:
    path = repo_root / ".codexignore"
    if path.is_symlink() or not path.is_file():
        return ()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ()
    return tuple(
        line.strip().lstrip("/")
        for line in lines
        if line.strip() and not line.lstrip().startswith("#")
    )


def _matches_codexignore(normalized: str, patterns: Sequence[str]) -> bool:
    for pattern in patterns:
        if pattern.endswith("/**"):
            base = pattern[:-3].rstrip("/")
            if normalized == base or normalized.startswith(f"{base}/"):
                return True
        elif normalized == pattern.rstrip("/") or normalized.startswith(f"{pattern.rstrip('/')}/"):
            return True
        elif fnmatch.fnmatchcase(normalized, pattern):
            return True
    return False


def _migrate_fts_schema(connection: sqlite3.Connection) -> None:
    columns = {
        str(row["name"]) for row in connection.execute("PRAGMA table_info(fts_chunks)").fetchall()
    }
    if "text" in columns:
        return
    connection.executescript("""
        DROP TRIGGER IF EXISTS chunks_ai;
        DROP TRIGGER IF EXISTS chunks_ad;
        DROP TRIGGER IF EXISTS chunks_au;
        DROP TABLE IF EXISTS fts_chunks;
        """)
    connection.executescript(SCHEMA_SQL)
    connection.execute("INSERT INTO fts_chunks(fts_chunks) VALUES ('rebuild')")


class UnifiedStateDB:
    """WAL + FTS5 durable state, run evidence, and repair episode store."""

    def __init__(self, repo_root: str | Path, db_path: str | Path | None = None) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.ignore_patterns = _load_codexignore(self.repo_root)
        self.control_plane = GovernanceControlPlane(self.repo_root)
        candidate = (
            Path(db_path) if db_path is not None else self.repo_root / ".codex" / "codex.sqlite"
        )
        if not candidate.is_absolute():
            candidate = self.repo_root / candidate
        candidate = normalized_absolute_path(candidate, base=self.repo_root)
        runtime_root = normalized_absolute_path(self.repo_root / ".codex")
        if candidate == runtime_root or runtime_root not in candidate.parents:
            raise RuntimeError("unified state path must remain inside .codex")
        for path in (candidate, *candidate.parents):
            if path == self.repo_root:
                break
            if path.is_symlink():
                raise RuntimeError("unified state path must not contain a symlink")
        self.db_path = candidate
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(self.db_path), timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA journal_mode = WAL")
        self.connection.execute("PRAGMA synchronous = NORMAL")
        self.connection.executescript(SCHEMA_SQL)
        _migrate_fts_schema(self.connection)
        self.connection.commit()
        try:
            self.connection.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS fts_probe USING fts5(text)"
            ).fetchone()
            self.connection.execute("DROP TABLE IF EXISTS fts_probe")
        except sqlite3.Error as exc:
            raise RuntimeError("SQLite FTS5 is required for the unified state engine") from exc

    def __enter__(self) -> "UnifiedStateDB":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self.connection.close()

    def checkpoint(self) -> None:
        self.connection.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
        self.connection.commit()

    def _should_index(self, relative: str) -> bool:
        normalized = relative if os.sep == "/" else relative.replace("\\", "/")
        normalized = normalized.lower()
        denied_parts = {
            ".git",
            ".venv",
            ".venv_ci",
            "node_modules",
            "target",
            "dist",
            "build",
            "models",
            "datasets",
            "runs",
            "artifacts",
            "mlruns",
            "wandb",
        }
        parts = set(normalized.split("/"))
        if parts & denied_parts:
            return False
        if _matches_codexignore(normalized, self.ignore_patterns):
            return False
        if normalized.startswith(
            (
                ".codex/archive/",
                ".codex/evidence/",
                ".codex/reports/",
                ".codex/runtime/",
                ".codex/sessions/",
                ".codex/monitor/",
                ".codex/logs/",
                ".codex/auth/",
                ".codex/compatibility/",
            )
        ):
            return False
        if normalized in {
            ".codex/config.toml",
            ".codex/next_continuation_prompt.md",
            ".codex/session_handoff.json",
            ".codex/session_startup_packet.json",
        } or normalized.startswith((".codex/session_authority", ".codex/agent_auth")):
            return False
        if normalized.startswith("docs/archive/"):
            return False
        if normalized.startswith("docker/") or normalized.startswith("k8s/"):
            return False
        if normalized.startswith("custom-m365-copilot-agent/"):
            return False
        if normalized.startswith(".github/workflows/"):
            return False
        suffixes = {".py", ".pyi", ".toml", ".yaml", ".yml", ".json", ".md", ".txt", ".sh"}
        return Path(normalized).suffix.lower() in suffixes

    def changed_paths(self, base: str | None = None, head: str | None = None) -> list[str]:
        if base or head:
            command = [
                "git",
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                "--name-only",
                "-z",
                validate_git_revision(base or head or "HEAD"),
            ]
            if base:
                command.append(validate_git_revision(head or "HEAD"))
        else:
            command = ["git", "ls-files", "-z", "-co", "--exclude-standard"]
        argv = self.control_plane.validate_subprocess(command)
        self.control_plane.authorize_executor_call()
        try:
            result = subprocess.run(
                argv,
                cwd=self.repo_root,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
                env=scrub_subprocess_environment(),
            )
        except subprocess.TimeoutExpired as exc:
            self.control_plane.record_tool_failure(kind="executor", reason="state Git timeout")
            raise RuntimeError("state Git enumeration timed out") from exc
        if result.returncode != 0:
            self.control_plane.record_tool_failure(kind="executor", reason=result.stderr)
            raise RuntimeError(
                f"state Git enumeration failed: {result.stderr.strip() or 'git command failed'}"
            )
        self.control_plane.record_executor_success()
        return sorted(
            {
                value if os.sep == "/" else value.replace("\\", "/")
                for value in result.stdout.split("\0")
                if value
            }
        )

    def reindex(self, base: str | None = None, head: str | None = None) -> dict[str, int]:
        changed = self.changed_paths(base=base, head=head)
        if not base and not head:
            allowed_paths: set[str] = set()
            removed = 0
            for path in self.repo_root.rglob("*"):
                if not path.is_file() and not path.is_symlink():
                    continue
                relative = str(path.relative_to(self.repo_root))
                if os.sep != "/":
                    relative = relative.replace("\\", "/")
                if path.is_symlink():
                    removed += self._remove_file(relative)
                    continue
                try:
                    resolved = path.resolve(strict=True)
                except OSError:
                    removed += self._remove_file(relative)
                    continue
                if not resolved.is_relative_to(self.repo_root):
                    removed += self._remove_file(relative)
                    continue
                if self._should_index(relative):
                    allowed_paths.add(relative)
            stale_rows = self.connection.execute("SELECT path FROM files").fetchall()
            for row in stale_rows:
                relative = str(row["path"])
                if relative not in allowed_paths:
                    removed += self._remove_file(relative)
            changed = sorted(allowed_paths)
        candidate_paths = [path for path in changed if self._should_index(path)]
        indexed = 0
        removed = removed if not base and not head else 0
        for relative in candidate_paths:
            absolute = self.repo_root / relative
            if absolute.is_symlink():
                removed += self._remove_file(relative)
                continue
            if not absolute.is_file():
                removed += self._remove_file(relative)
                continue
            try:
                resolved = absolute.resolve(strict=True)
            except OSError:
                removed += self._remove_file(relative)
                continue
            if not resolved.is_relative_to(self.repo_root):
                removed += self._remove_file(relative)
                continue
            try:
                raw = absolute.read_bytes()
            except OSError:
                removed += self._remove_file(relative)
                continue
            if len(raw) > 1024 * 1024:
                removed += self._remove_file(relative)
                continue
            sha = hashlib.sha256(raw).hexdigest()
            stat = absolute.stat()
            row = self.connection.execute(
                "SELECT sha256 FROM files WHERE path = ?", (relative,)
            ).fetchone()
            if row is not None and row["sha256"] == sha:
                continue
            text = raw.decode("utf-8", errors="replace")
            language = absolute.suffix.lower().lstrip(".") or "text"
            self.connection.execute(
                """
                INSERT INTO files(path, sha256, size, mtime_ns, language, reindexed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    sha256=excluded.sha256,
                    size=excluded.size,
                    mtime_ns=excluded.mtime_ns,
                    language=excluded.language,
                    reindexed_at=excluded.reindexed_at
                """,
                (relative, sha, len(raw), stat.st_mtime_ns, language, _utcnow()),
            )
            self._remove_index_children(relative)
            self._index_symbols(relative, text)
            self._index_chunks(relative, text)
            indexed += 1
        self.connection.commit()
        self.checkpoint()
        return {"indexed": indexed, "removed": removed, "candidates": len(candidate_paths)}

    def _remove_index_children(self, relative: str) -> None:
        for row in self.connection.execute(
            "SELECT id FROM symbols WHERE file_path = ?", (relative,)
        ):
            symbol_id = int(row["id"])
            self.connection.execute("DELETE FROM edges WHERE caller_id = ?", (symbol_id,))
        self.connection.execute("DELETE FROM chunks WHERE file_path = ?", (relative,))
        self.connection.execute("DELETE FROM symbols WHERE file_path = ?", (relative,))

    def _remove_file(self, relative: str) -> int:
        row = self.connection.execute("SELECT 1 FROM files WHERE path = ?", (relative,)).fetchone()
        if row is None:
            return 0
        self._remove_index_children(relative)
        self.connection.execute("DELETE FROM files WHERE path = ?", (relative,))
        return 1

    def _index_symbols(self, relative: str, text: str) -> None:
        if not relative.lower().endswith(".py"):
            return
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return
        scope: list[str] = []

        def qualified(name: str) -> str:
            return ".".join([*scope, name])

        db_self = self

        class Visitor(ast.NodeVisitor):
            def __init__(self) -> None:
                self.symbol_ids: dict[str, int] = {}

            def visit_ClassDef(self, node: ast.ClassDef) -> None:
                scope.append(node.name)
                qname = qualified(node.name)
                segment = ast.get_source_segment(text, node)
                cursor = db_self.connection.execute(
                    """
                    INSERT INTO symbols(file_path,name,kind,line_start,line_end,signature,qualified_name)
                    VALUES (?, ?, 'class', ?, ?, ?, ?)
                    """,
                    (
                        relative,
                        node.name,
                        node.lineno,
                        getattr(node, "end_lineno", node.lineno),
                        segment[:300] if segment else None,
                        qname,
                    ),
                )
                symbol_id = cursor.lastrowid
                if symbol_id is None:
                    raise RuntimeError("SQLite did not assign a class symbol id")
                self.symbol_ids[qname] = symbol_id
                self.generic_visit(node)
                scope.pop()

            def visit_function(
                self,
                node: ast.FunctionDef | ast.AsyncFunctionDef,
            ) -> None:
                scope.append(node.name)
                qname = qualified(node.name)
                segment = ast.get_source_segment(text, node)
                cursor = db_self.connection.execute(
                    """
                    INSERT INTO symbols(file_path,name,kind,line_start,line_end,signature,qualified_name)
                    VALUES (?, ?, 'function', ?, ?, ?, ?)
                    """,
                    (
                        relative,
                        node.name,
                        node.lineno,
                        getattr(node, "end_lineno", node.lineno),
                        segment[:300] if segment else None,
                        qname,
                    ),
                )
                symbol_id = cursor.lastrowid
                if symbol_id is None:
                    raise RuntimeError("SQLite did not assign a function symbol id")
                self.symbol_ids[qname] = symbol_id
                for child in ast.walk(node):
                    if not isinstance(child, ast.Call):
                        continue
                    if isinstance(child.func, ast.Name):
                        callee = child.func.id
                    elif isinstance(child.func, ast.Attribute):
                        callee = child.func.attr
                    else:
                        continue
                    db_self.connection.execute(
                        "INSERT INTO edges(caller_id,callee_name,kind) VALUES (?, ?, 'call')",
                        (symbol_id, callee),
                    )
                scope.pop()

            def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
                self.visit_function(node)

            def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
                self.visit_function(node)

        Visitor().visit(tree)

    def _index_chunks(self, relative: str, text: str) -> None:
        lines = text.splitlines(keepends=True)
        for start in range(0, len(lines), 100):
            chunk_lines = lines[start : start + 100]
            chunk = "".join(chunk_lines)
            if not chunk:
                continue
            sha = hashlib.sha256(chunk.encode("utf-8")).hexdigest()
            self.connection.execute(
                """
                INSERT INTO chunks(file_path,start_line,end_line,text,sha256)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    relative,
                    start + 1,
                    min(start + len(chunk_lines), len(lines)),
                    chunk,
                    sha,
                ),
            )

    def create_task(
        self,
        task_id: str,
        *,
        state: str = "pending",
        lease_owner: str | None = None,
        lease_until: str | None = None,
        base_sha: str | None = None,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO tasks(id,state,lease_owner,lease_until,base_sha,retries,counters_json,updated_at)
            VALUES (?, ?, ?, ?, ?, 0, '{}', ?)
            ON CONFLICT(id) DO UPDATE SET
                state=excluded.state,
                lease_owner=excluded.lease_owner,
                lease_until=excluded.lease_until,
                base_sha=excluded.base_sha,
                updated_at=excluded.updated_at
            """,
            (task_id, state, lease_owner, lease_until, base_sha, _utcnow()),
        )
        self.connection.commit()

    def update_task(
        self,
        task_id: str,
        *,
        state: str,
        counters: Mapping[str, int] | None = None,
        retries: int | None = None,
        lease_owner: str | None = None,
        lease_until: str | None = None,
    ) -> None:
        values: list[object] = [state]
        clauses = ["state = ?"]
        if counters is not None:
            clauses.append("counters_json = ?")
            values.append(json.dumps(counters, sort_keys=True))
        if retries is not None:
            clauses.append("retries = ?")
            values.append(retries)
        if lease_owner is not None:
            clauses.append("lease_owner = ?")
            values.append(lease_owner)
        if lease_until is not None:
            clauses.append("lease_until = ?")
            values.append(lease_until)
        clauses.append("updated_at = ?")
        values.append(_utcnow())
        values.append(task_id)
        self.connection.execute(
            f"UPDATE tasks SET {', '.join(clauses)} WHERE id = ?",
            tuple(values),
        )
        self.connection.commit()

    def acquire_task(
        self,
        task_id: str,
        *,
        lease_owner: str,
        lease_seconds: int = 300,
        base_sha: str | None = None,
    ) -> bool:
        """Acquire or renew a durable task lease for exactly one worker."""

        if not lease_owner or lease_seconds < 1:
            raise ValueError("lease owner and positive lease duration are required")
        now = datetime.now(timezone.utc)
        now_text = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        lease_until = (now + timedelta(seconds=lease_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            row = self.connection.execute(
                "SELECT lease_owner, lease_until FROM tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            if row is None:
                self.connection.execute(
                    """
                    INSERT INTO tasks(
                        id,state,lease_owner,lease_until,base_sha,retries,counters_json,updated_at
                    ) VALUES (?, 'running', ?, ?, ?, 0, '{}', ?)
                    """,
                    (task_id, lease_owner, lease_until, base_sha, now_text),
                )
            else:
                current_owner = row["lease_owner"]
                current_until = row["lease_until"]
                if current_owner not in (None, "", lease_owner):
                    try:
                        expires = datetime.strptime(
                            current_until or "",
                            "%Y-%m-%dT%H:%M:%SZ",
                        ).replace(tzinfo=timezone.utc)
                    except (TypeError, ValueError):
                        self.connection.rollback()
                        return False
                    if expires > now:
                        self.connection.rollback()
                        return False
                self.connection.execute(
                    """
                    UPDATE tasks
                    SET state='running',
                        lease_owner=?,
                        lease_until=?,
                        base_sha=COALESCE(?, base_sha),
                        updated_at=?
                    WHERE id=?
                    """,
                    (lease_owner, lease_until, base_sha, now_text, task_id),
                )
            self.connection.commit()
            return True
        except Exception:
            self.connection.rollback()
            raise

    def release_task(
        self,
        task_id: str,
        *,
        lease_owner: str,
        state: str = "released",
    ) -> bool:
        """Release a lease atomically only if the caller still owns it."""

        cursor = self.connection.execute(
            """
            UPDATE tasks
            SET state=?, lease_owner=NULL, lease_until=NULL, updated_at=?
            WHERE id=? AND lease_owner=?
            """,
            (
                state,
                datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                task_id,
                lease_owner,
            ),
        )
        self.connection.commit()
        return cursor.rowcount == 1

    def record_run(
        self,
        *,
        run_id: str,
        task_id: str,
        gate: str,
        passed: bool,
        exit_code: int,
        evidence_path: str | None,
        changed_files: Sequence[str] = (),
        hashes: Mapping[str, str] | None = None,
        started_at: str | None = None,
        finished_at: str | None = None,
    ) -> None:
        now = _utcnow()
        self.connection.execute(
            """
            INSERT INTO runs(
                id,task_id,gate,passed,exit_code,evidence_path,
                changed_files_json,hashes_json,started_at,finished_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                task_id,
                gate,
                1 if passed else 0,
                exit_code,
                evidence_path,
                json.dumps(sorted(set(changed_files))),
                json.dumps(hashes or {}, sort_keys=True),
                started_at or now,
                finished_at or now,
            ),
        )
        self.connection.commit()

    def record_episode(
        self,
        *,
        episode_id: str,
        task_id: str,
        traceback_signature: str,
        diff_hash: str,
        outcome: str,
        gate_verified: bool,
        success: bool,
        summary: str = "",
    ) -> None:
        if not gate_verified:
            raise ValueError("learning episodes must be gate-verified")
        self.connection.execute(
            """
            INSERT INTO episodes(
                id,task_id,traceback_signature,diff_hash,outcome,
                gate_verified,success,summary,created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                episode_id,
                task_id,
                traceback_signature,
                diff_hash,
                outcome,
                1 if gate_verified else 0,
                1 if success else 0,
                summary,
                _utcnow(),
            ),
        )
        self.connection.commit()

    def consolidate_patterns(self) -> dict[str, int]:
        """Promote only gate-verified episodes into repair patterns/anti-patterns."""

        promoted = 0
        anti = 0
        rows = self.connection.execute("""
            SELECT diff_hash, outcome, success, COUNT(*) AS episode_count
            FROM episodes
            WHERE gate_verified = 1
            GROUP BY diff_hash, outcome, success
            """).fetchall()
        now = _utcnow()
        for row in rows:
            diff_hash = row["diff_hash"] or "unknown"
            success = bool(row["success"])
            count = int(row["episode_count"])
            pattern_id = hashlib.sha256(
                f"{diff_hash}:{row['outcome']}:{int(success)}".encode()
            ).hexdigest()
            kind = "repair" if success else "anti-pattern"
            rank = count * (100 if success else 80)
            self.connection.execute(
                """
                INSERT INTO patterns(
                    id,kind,signature,fix_template,rank,episode_count,anti_pattern,updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    rank=excluded.rank,
                    episode_count=excluded.episode_count,
                    updated_at=excluded.updated_at
                """,
                (
                    pattern_id,
                    kind,
                    diff_hash,
                    diff_hash if success else None,
                    rank,
                    count,
                    0 if success else 1,
                    now,
                ),
            )
            if success:
                promoted += 1
            else:
                anti += 1
        self.connection.commit()
        return {"repair_patterns": promoted, "anti_patterns": anti}

    def bounded_retrieval(
        self,
        query: str,
        *,
        max_tokens: int = 6000,
        symbol_limit: int = 8,
        neighbor_limit: int = 4,
        fts_limit: int = 4,
        episode_limit: int = 3,
        paths: Sequence[str] = (),
        symbols: Sequence[str] = (),
    ) -> dict[str, object]:
        """Return at most 6,000 estimated tokens of ranked repository context."""

        if max_tokens < 1 or max_tokens > 6000:
            raise ValueError("bounded retrieval must be between 1 and 6,000 tokens")
        char_budget = max_tokens * 4
        included: dict[str, list[object]] = {
            "symbols": [],
            "neighbors": [],
            "fts": [],
            "episodes": [],
            "patterns": [],
        }
        chars = 0

        def fit(item: str, payload: object) -> bool:
            nonlocal chars
            estimate = len(json.dumps(payload, sort_keys=True))
            if chars + estimate > char_budget:
                return False
            included[item].append(payload)
            chars += estimate
            return True

        symbol_conditions = ["(name LIKE ? OR qualified_name LIKE ?)"]
        symbol_params: list[object] = [f"%{query}%", f"%{query}%"]
        if paths:
            symbol_conditions.append("(" + " OR ".join("file_path GLOB ?" for _ in paths) + ")")
            symbol_params.extend(paths)
        if symbols:
            symbol_conditions.append(
                "(" + " OR ".join("(name LIKE ? OR qualified_name LIKE ?)" for _ in symbols) + ")"
            )
            for symbol in symbols:
                symbol_params.extend((f"%{symbol}%", f"%{symbol}%"))
        symbol_params.append(max(0, symbol_limit))
        symbol_rows = self.connection.execute(
            f"""
            SELECT id,file_path,name,kind,line_start,line_end,signature,qualified_name
            FROM symbols
            WHERE {' AND '.join(symbol_conditions)}
            ORDER BY qualified_name
            LIMIT ?
            """,
            symbol_params,
        ).fetchall()
        selected_ids: set[int] = set()
        for row in symbol_rows:
            payload = dict(row)
            if fit("symbols", payload):
                selected_ids.add(int(row["id"]))
        neighbor_count = 0
        for symbol_id in selected_ids:
            if neighbor_count >= neighbor_limit:
                break
            rows = self.connection.execute(
                """
                SELECT callee_name, kind
                FROM edges
                WHERE caller_id = ?
                LIMIT ?
                """,
                (symbol_id, neighbor_limit),
            ).fetchall()
            for row in rows:
                if neighbor_count >= neighbor_limit:
                    break
                payload = dict(row)
                if fit("neighbors", payload):
                    neighbor_count += 1

        if query:
            fts_conditions = ["fts_chunks MATCH ?"]
            fts_params: list[object] = [query]
            if paths:
                fts_conditions.append("(" + " OR ".join("file_path GLOB ?" for _ in paths) + ")")
                fts_params.extend(paths)
            if symbols:
                fts_conditions.append("(" + " OR ".join("text LIKE ?" for _ in symbols) + ")")
                fts_params.extend(f"%{symbol}%" for symbol in symbols)
            fts_params.append(max(0, fts_limit))
            try:
                fts_rows = self.connection.execute(
                    f"""
                    SELECT file_path,start_line,end_line,text AS content
                    FROM fts_chunks
                    WHERE {' AND '.join(fts_conditions)}
                    LIMIT ?
                    """,
                    fts_params,
                ).fetchall()
            except sqlite3.Error:
                fts_rows = []
            for row in fts_rows:
                fit("fts", dict(row))

        episode_rows = self.connection.execute(
            """
            SELECT id,task_id,traceback_signature,diff_hash,outcome,summary
            FROM episodes
            WHERE gate_verified = 1
            ORDER BY success DESC, created_at DESC
            LIMIT ?
            """,
            (max(0, episode_limit),),
        ).fetchall()
        for row in episode_rows:
            fit("episodes", dict(row))

        pattern_rows = self.connection.execute("""
            SELECT id,kind,signature,rank,episode_count,anti_pattern
            FROM patterns
            ORDER BY rank DESC, episode_count DESC
            LIMIT 8
            """).fetchall()
        for row in pattern_rows:
            fit("patterns", dict(row))

        estimated_tokens = (chars + 3) // 4
        if estimated_tokens > max_tokens:
            raise RuntimeError("bounded retrieval exceeded 6,000-token ceiling")
        return {
            "query": query,
            "estimated_tokens": estimated_tokens,
            "symbol_matches": included["symbols"],
            "call_graph_neighbors": included["neighbors"],
            "fts_matches": included["fts"],
            "episodic_matches": included["episodes"],
            "patterns": included["patterns"],
        }
