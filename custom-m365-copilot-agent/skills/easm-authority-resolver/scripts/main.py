import json
import sys
from pathlib import Path

items = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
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
active = [
    item for item in items if not item.get("superseded", False) and item.get("applicable", True)
]
active.sort(
    key=lambda item: (
        rank.get(item.get("authority_role"), 99),
        item.get("effective_time", ""),
        item.get("source_id", ""),
    )
)
result = {
    "status": "RESOLVED" if active else "UNRESOLVED",
    "controlling_source": active[0] if active else None,
    "candidates_considered": len(items),
    "note": "Automated rank is advisory; scope and conflict sufficiency require review.",
}
print(json.dumps(result, indent=2))
