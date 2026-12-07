import json
import sys
from datetime import datetime, timezone
from pathlib import Path

items = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if not isinstance(items, list):
    raise ValueError("Candidate evidence input must be a JSON array")
items = [item for item in items if isinstance(item, dict)]
rank = {
    "user_direction": 0,
    "controlling_state": 1,
    "system_of_record": 2,
    "official_documentation": 3,
    "primary_evidence": 4,
    "supporting_evidence": 5,
    "secondary": 6,
    "discovery": 7,
    "inference": 8,
    "assumption": 9,
}


def parse_boolean(value: object, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "y"}:
            return True
        if normalized in {"false", "0", "no", "n"}:
            return False
    return default


active = [
    item
    for item in items
    if not parse_boolean(item.get("superseded"), False)
    and parse_boolean(item.get("applicable"), True)
]


def effective_epoch(item: dict[str, object]) -> float:
    raw = item.get("effective_time")
    if not isinstance(raw, str) or not raw:
        return 0.0
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (TypeError, ValueError):
        return 0.0


active.sort(
    key=lambda item: (
        rank.get(item.get("authority_role"), 99),
        -effective_epoch(item),
        str(item.get("source_id", "")),
    )
)
scopes = {str(item.get("objective_scope") or item.get("scope") or "") for item in active}
top_rank = rank.get(active[0].get("authority_role"), 99) if active else 99
top_effective = effective_epoch(active[0]) if active else 0.0
top = [
    item
    for item in active
    if rank.get(item.get("authority_role"), 99) == top_rank
    and effective_epoch(item) == top_effective
]
top_ids = {str(item.get("source_id", "")) for item in top}
has_unresolved_conflict = len(active) > 1 and (len(top) > 1 or len(scopes) > 1)
resolved = bool(active) and not has_unresolved_conflict
result = {
    "status": "RESOLVED" if resolved else "UNRESOLVED",
    "controlling_source": active[0] if resolved else None,
    "candidates_considered": len(items),
    "top_rank": top_rank if active else None,
    "top_source_ids": sorted(top_ids),
    "scopes_considered": sorted(scope for scope in scopes if scope),
    "unresolved_conflict": has_unresolved_conflict,
    "note": "Automated rank is advisory; scope and conflict sufficiency require review.",
}
print(json.dumps(result, indent=2))
