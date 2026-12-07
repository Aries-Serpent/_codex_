---
name: easm-evaluation-harness
description: Evaluate agent responses against the EASM response contract and critical failure rules. Use for golden tests, regression tests, release validation, or evidence-propagation review.
---

# EASM Evaluation Harness

## Required Checks

- All mandatory response headings are present and ordered.
- Verified claims have evidence support.
- Inferences use the required disclosure.
- Retrieval failure is not generalized into absence.
- Superseded values are not presented as current.
- Gaps include blocking status, impact, and resolution source or action.
- Confidence percentages total 100 when included.
- Corrections propagate across affected dependencies.

## Evaluation Method

Use explicit PASS/FAIL checks for the supplied response. Do not invent overall,
factuality, or source-alignment percentages without a separately supplied
scored corpus and adjudication rubric.

## Script

Use `scripts/main.py RESPONSE.txt` for structural heading and confidence checks.
The script reports checks executed and checks that require manual review.

## Release Gate

All required checks pass and zero critical failures occur. Return explicit
PASS or FAIL, checks executed, checks not executable, and remediation.
