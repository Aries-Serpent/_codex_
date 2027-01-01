"""Learning admission for immutable, evidence-backed verification episodes."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any, Sequence, TYPE_CHECKING

if TYPE_CHECKING:
    from ..state_db import UnifiedStateDB


def record_verification_episode(
    database: "UnifiedStateDB",
    *,
    task_id: str,
    results: Sequence[Any],
) -> bool:
    """Record and consolidate a learning episode only when every gate has evidence."""

    if not results or any(getattr(result, "evidence_path", None) is None for result in results):
        return False
    changed_files = sorted(
        {str(path) for result in results for path in getattr(result, "changed_files", ())}
    )
    status_lines = [
        f"{getattr(result, 'gate', '')}:{int(bool(getattr(result, 'passed', False)))}"
        for result in results
    ]
    diff_hash = hashlib.sha256(("\n".join(changed_files + status_lines)).encode()).hexdigest()
    success = len(results) == 6 and all(bool(getattr(result, "passed", False)) for result in results)
    final = results[-1]
    failed = next((result for result in results if not getattr(result, "passed", False)), None)
    signature = (
        str(getattr(failed, "detail", "gate failure"))
        if failed is not None
        else "G0-G5 passed"
    )
    database.record_episode(
        episode_id=f"episode-{uuid.uuid4().hex[:16]}",
        task_id=task_id,
        traceback_signature=signature[:500],
        diff_hash=diff_hash,
        outcome=f"{getattr(final, 'gate', 'unknown')}:{'passed' if success else 'failed'}",
        gate_verified=True,
        success=success,
        summary=f"verified gates={','.join(getattr(result, 'gate', '') for result in results)}",
    )
    database.consolidate_patterns()
    return True
