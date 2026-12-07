---
name: zip-solution-inspector
description: "Safely detects solution exports, legacy flow packages, loose definitions, and bare WDL JSON."
---

# ZIP and Solution Inspector

Use this skill for the first pass over an uploaded archive.

1. Detect `Workflows/*.json` as a solution export, `Microsoft.Flow/flows/<id>/definition.json` as a legacy package, and any bare WDL or loose wrapper as a loose or bare definition.
2. Run the local parser; do not extract or execute any entry.
3. Reject absolute paths, parent traversal, backslashes, encrypted entries,
   symlinks, more than 500 files, entries larger than 32 MB, and totals larger
   than 128 MB.
4. Return source format, flow name, warnings, JSON report, Markdown report,
   and Mermaid output.
5. Redact secret-like values and connection display names before sharing.

Command:

```sh
python tools/analyze_flow_package.py --input <upload> --output-dir <safe-output> --format all
```
