#!/usr/bin/env python3
"""Evaluate an EASM response with explicit structural and critical failure gates."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path


def section_text(text: str, heading: str) -> str:
    heading_match = re.search(
        rf"(?m)^##[ \t]+{re.escape(heading)}[ \t]*$",
        text,
    )
    if heading_match is None:
        return ""
    start = heading_match.end()
    next_heading = re.search(r"(?m)^##[ \t]+", text[start:])
    if next_heading:
        return text[start : start + next_heading.start()]
    return text[start:]


def strip_fenced_regions(text: str) -> str:
    """Remove fenced code blocks before structural heading validation."""
    lines = text.splitlines()
    visible: list[str] = []
    fence_char: str | None = None
    fence_length = 0
    for line in lines:
        if fence_char is not None:
            close_match = re.fullmatch(r" {0,3}(`{3,}|~{3,})[ \t]*", line)
            if close_match:
                marker = close_match.group(1)
                if marker[0] == fence_char and len(marker) >= fence_length:
                    fence_char = None
                    fence_length = 0
            continue
        match = re.match(r"^ {0,3}(?P<marker>`{3,}|~{3,})(?P<tail>.*)$", line)
        if match:
            marker = match.group("marker")
            tail = match.group("tail")
            if marker.startswith("`") and "`" in tail:
                continue
            fence_char = marker[0]
            fence_length = len(marker)
            continue
        visible.append(line)
    return "\n".join(visible)


def strip_html_comments(text: str) -> str:
    """Remove paired and unterminated HTML comments before structural validation."""
    text = re.sub(r"(?is)<!--.*?-->", "", text)
    comment_start = text.find("<!--")
    if comment_start >= 0:
        text = text[:comment_start]
    return text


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

    source_path = Path(argv[1])
    text = strip_fenced_regions(source_path.read_text(encoding="utf-8"))
    text = strip_html_comments(text)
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
    positions: list[int] = []
    for heading in heads:
        heading_match = re.search(
            rf"(?m)^##[ \t]+{re.escape(heading)}[ \t]*$",
            text,
        )
        positions.append(heading_match.start() if heading_match is not None else -1)
    heading_occurrences = [
        len(
            re.findall(
                rf"(?m)^##[ \t]+{re.escape(heading)}[ \t]*$",
                text,
            )
        )
        for heading in heads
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

    evidence = section_text(text, "Evidence")
    gaps = section_text(text, "Gaps")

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
        "superseded_current_claim_semantics",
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
                ],
                "checks_not_executable": [
                    "factuality",
                    "source_alignment",
                    "correction_propagation",
                    "superseded_current_claim_semantics",
                ],
                "manual_checks_required": manual_checks,
                "remediation": (
                    []
                    if not errors
                    else [
                        "Restore the EASM response contract headings and confidence block.",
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
