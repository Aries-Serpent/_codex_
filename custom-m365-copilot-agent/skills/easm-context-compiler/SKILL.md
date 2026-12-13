---
name: easm-context-compiler
description: Compile objective-scoped, current-state EASM context packets from uploaded machine-readable JSON. Use for continuation packets, current-state projections, grounding packages, or source-hash manifests.
---

# EASM Context Compiler

## Objective

Compile a deterministic context packet and readable projection without
inventing missing state.

## Procedure

1. Read the supplied EASM JSON.
2. Require or infer only explicit objective, scope, environment, and effective time.
3. Select current, objective-relevant records and required dependencies.
4. Exclude superseded values from the current projection while preserving lineage.
5. Sort records by authority, effective time, stable source ID, and canonical key.
6. Emit a JSON context packet and a readable Markdown projection.
7. Report unresolved conflicts and retrieval or coverage gaps.
8. Never claim compilation succeeded unless the script result is available.

## Script

Use `scripts/main.py INPUT.json OUTPUT.json` for standard-library context
compilation. The script reads only the supplied JSON and writes a generated
packet with a source SHA-256 hash.

## Output

Return generated files, source hash, selection criteria, included IDs, excluded
superseded IDs, unresolved conflicts, and validation status.
