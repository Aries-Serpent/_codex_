---
name: easm-authority-resolver
description: Resolve competing EASM evidence by objective scope, effective time, approval, provenance, integrity, and supersession. Use when two or more sources disagree about a material claim or when controlling-source authority is contested.
---

# EASM Authority Resolver

## Objective

Resolve source conflicts without silently replacing losing evidence or
reintroducing superseded values as current.

## Procedure

1. Normalize the exact claim and affected objective, scope, environment, and time.
2. Verify candidate identity and retrieval completeness.
3. Compare controlling scope, effective period, approval, system-of-record role,
   provenance, integrity, and supersession.
4. Apply the authority ladder only among sources applicable to the same
   objective, scope, and time.
5. Select a controlling source only when the evidence is sufficient.
6. Otherwise return `UNRESOLVED CONTROLLING CONFLICT` and identify the exact
   evidence or decision required.
7. Preserve losing-source lineage and its supersession effect.

## Script

Use `scripts/main.py` with a JSON array of candidate evidence. The script
returns a ranked advisory candidate and an unresolved status when no active
candidate exists. It never makes scope or conflict-sufficiency decisions.

## Output

Return claim, controlling source or unresolved status, rationale, rejected
candidates, supersession effects, confidence, and required follow-up.
