"""Task-lease and gate-evidence coordinator for the bounded autonomy loop."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any, Sequence

from .control_plane import GovernanceDenied, validate_task_id
from .learning import record_verification_episode
from .memory import UnifiedStateDB
from .profile import CODESPACE_PROFILE


class AutonomyEngine:
    """Own one task lease and admit only evidence-backed learning episodes."""

    def __init__(
        self,
        repo_root: str | Path,
        *,
        profile: str = CODESPACE_PROFILE,
        task_id: str,
        lease_seconds: int = 300,
    ) -> None:
        self.repo_root = Path(repo_root).resolve()
        self.profile = profile
        self.task_id = validate_task_id(task_id)
        self.lease_seconds = max(1, lease_seconds)
        self.lease_owner = f"codex-{os.getpid()}-{uuid.uuid4().hex[:12]}"
        self.database = UnifiedStateDB(self.repo_root)
        self.acquired = False

    def __enter__(self) -> "AutonomyEngine":
        if not self.acquire():
            self.close()
            raise GovernanceDenied("task lease is owned by another active worker")
        return self

    def __exit__(self, exc_type: object, _exc: object, _traceback: object) -> None:
        self.release(state="failed" if exc_type is not None else "completed")
        self.close()

    def acquire(self, *, base_sha: str | None = None) -> bool:
        if self.acquired:
            return True
        acquired = self.database.acquire_task(
            self.task_id,
            lease_owner=self.lease_owner,
            lease_seconds=self.lease_seconds,
            base_sha=base_sha,
        )
        self.acquired = acquired
        return acquired

    def release(self, *, state: str = "released") -> bool:
        if not self.acquired:
            return False
        released = self.database.release_task(
            self.task_id,
            lease_owner=self.lease_owner,
            state=state,
        )
        if released:
            self.acquired = False
        return released

    def record_verification_episode(self, results: Sequence[Any]) -> bool:
        if not self.acquired:
            raise GovernanceDenied("cannot record learning without an owned task lease")
        return record_verification_episode(
            self.database,
            task_id=self.task_id,
            results=results,
        )

    def close(self) -> None:
        self.database.close()
