---
name: easm-validator
description: Validate EASM package structure, required response sections, confidence totals, and basic cross-field consistency. Use for structural pre-publication checks or generated-artifact quality gates.
---

# EASM Validator

## Objective

Report structural pass/fail status without overstating semantic validation.

## Procedure

1. Load the EASM instance and schema when supplied.
2. Confirm required top-level fields and declared types.
3. Confirm canonical ID, version, status, sections, response contract, source
   authority policy, and validation summary exist.
4. Check confidence signal percentages total 100 when present.
5. Detect duplicate stable IDs and contradictory active/superseded status.
6. Report errors separately from warnings.
7. Do not claim full semantic validation when only structural checks ran.

## Script

Use `scripts/main.py INPUT.json` for standard-library structural validation.

## Output

Return PASS only when zero errors exist. Include checks executed, errors,
warnings, and checks not executed.
