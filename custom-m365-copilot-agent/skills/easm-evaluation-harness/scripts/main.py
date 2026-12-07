import json
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text(encoding="utf-8")
heads = [
    "Direct Answer",
    "Evidence",
    "Verified Facts",
    "Inferences",
    "Assumptions",
    "Gaps",
    "Next Actions",
    "Confidence & Source Assessment",
]
positions = [text.find("## " + heading) for heading in heads]
heading_occurrences = [
    len(re.findall(rf"(?m)^##\s+{re.escape(heading)}\s*$", text)) for heading in heads
]
errors = []
if any(position < 0 for position in positions):
    errors.append("missing required heading")
if all(position >= 0 for position in positions) and positions != sorted(positions):
    errors.append("heading order invalid")
if any(count != 1 for count in heading_occurrences):
    errors.append("required heading count invalid")
numbers = [
    int(value)
    for value in re.findall(
        r"(?m)^\s*(?:-\s*)?"
        r"(?:Known / Verified|Inferred / Observed|Assumed / Unverified)"
        r":\s*(\d+)\s*%",
        text,
    )
]
labels = re.findall(
    r"(?m)^\s*(?:-\s*)?" r"(Known / Verified|Inferred / Observed|Assumed / Unverified):",
    text,
)
if len(numbers) != 3 or len(set(labels)) != 3:
    errors.append("confidence block incomplete")
elif sum(numbers) != 100:
    errors.append("confidence percentages do not total 100")
print(
    json.dumps(
        {
            "status": "PASS" if not errors else "FAIL",
            "errors": errors,
            "checks_executed": [
                "headings",
                "heading_order",
                "confidence_total",
            ],
            "manual_checks_required": [
                "factuality",
                "source_alignment",
                "supersession",
                "correction_propagation",
            ],
        },
        indent=2,
    )
)
sys.exit(1 if errors else 0)
