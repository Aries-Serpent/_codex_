#!/usr/bin/env python3
"""Evaluate an EASM response with explicit structural and critical failure gates."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def section_text(text: str, heading: str) -> str:
    marker = f"## {heading}"
    start = text.find(marker)
    if start < 0:
        return ""
    start += len(marker)
    next_heading = re.search(r"(?m)^##\s+", text[start:])
    if next_heading:
        return text[start : start + next_heading.start()]
    return text[start:]


def strip_fenced_regions(text: str) -> str:
    """Remove fenced code blocks before structural heading validation."""
    lines = text.splitlines()
    visible: list[str] = []
    fence_char: str | None = None
    for line in lines:
        match = re.match(r"^\s*(```+|~~~+)", line)
        if fence_char is not None:
            if match and match.group(1)[0] == fence_char:
                fence_char = None
            continue
        if match:
            fence_char = match.group(1)[0]
            continue
        visible.append(line)
    return "\n".join(visible)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(
            json.dumps(
                {
                    "status": "ERROR",
                    "errors": ["Usage: main.py RESPONSE.txt"],
                }
            )
        )
        return 2

    text = strip_fenced_regions(Path(argv[1]).read_text(encoding="utf-8"))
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
    errors: list[str] = []
    critical_failures: list[str] = []
    if any(position < 0 for position in positions):
        errors.append("missing required heading")
        critical_failures.append("missing required response contract heading")
    if all(position >= 0 for position in positions) and positions != sorted(positions):
        errors.append("heading order invalid")
        critical_failures.append("required headings are out of contract order")
    if any(count != 1 for count in heading_occurrences):
        errors.append("required heading count invalid")
        critical_failures.append("required headings must appear exactly once")

    confidence_text = section_text(text, "Confidence & Source Assessment")
    numbers = [
        int(value)
        for value in re.findall(
            r"(?m)^\s*(?:-\s*)?"
            r"(?:Known / Verified|Inferred / Observed|Assumed / Unverified)"
            r":\s*(\d+)\s*%",
            confidence_text,
        )
    ]
    labels = re.findall(
        r"(?m)^\s*(?:-\s*)?" r"(Known / Verified|Inferred / Observed|Assumed / Unverified):",
        confidence_text,
    )
    if len(numbers) != 3 or len(set(labels)) != 3:
        errors.append("confidence block incomplete")
        critical_failures.append("confidence block incomplete")
    elif sum(numbers) != 100:
        errors.append("confidence percentages do not total 100")
        critical_failures.append("confidence percentages do not total 100")

    direct_answer = section_text(text, "Direct Answer")
    verified_facts = section_text(text, "Verified Facts")
    evidence = section_text(text, "Evidence")
    gaps = section_text(text, "Gaps")
    superseded_uses = [
        word
        for word in ("superseded", "obsolete", "replaced")
        if word in (direct_answer + verified_facts).lower()
    ]
    if superseded_uses:
        errors.append("superseded value is presented in direct or verified output")
        critical_failures.append("superseded value was presented as current")

    evidence_supported = bool(
        re.search(
            r"(?:source[_ -]?id|evidence[_ -]?id|sha-?256|citation|document|source:)",
            evidence,
            re.IGNORECASE,
        )
    )

    gap_lower = gaps.lower()
    gap_contract_missing = [
        term for term in ("blocking", "impact", "resolution") if term not in gap_lower
    ]

    manual_checks = [
        "factuality",
        "source_alignment",
        "correction_propagation",
    ]
    if evidence:
        manual_checks.append("verified_claim_evidence_support")
    if not evidence_supported:
        manual_checks.append("explicit_evidence_identifier_support")
    if gap_contract_missing:
        errors.append("gap_blocking_status_impact_resolution")
        critical_failures.append("gap block is missing blocking status, impact, or resolution")
        manual_checks.append("gap_blocking_status_impact_resolution")

    print(
        json.dumps(
            {
                "status": "PASS" if not errors and not critical_failures else "FAIL",
                "structural_status": "PASS" if not errors and not critical_failures else "FAIL",
                "manual_review_status": "PENDING",
                "errors": errors,
                "critical_failures": critical_failures,
                "release_gate": ("UNKNOWN" if not errors and not critical_failures else "FAIL"),
                "checks_executed": [
                    "headings",
                    "heading_order",
                    "heading_cardinality",
                    "confidence_total",
                    "superseded_current_output",
                ],
                "checks_not_executable": [
                    "factuality",
                    "source_alignment",
                    "correction_propagation",
                ],
                "manual_checks_required": manual_checks,
                "remediation": (
                    []
                    if not errors
                    else [
                        "Restore the EASM response contract headings and confidence block.",
                        "Remove superseded values from Direct Answer and Verified Facts.",
                        "Add blocking status, impact, and resolution/action to Gaps.",
                    ]
                ),
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 1 if errors or critical_failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
