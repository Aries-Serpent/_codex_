---
name: zip-solution-inspector
description: Safely inspects standalone Power Automate export ZIPs and emits JSON, Markdown, and Mermaid reports.
---

# ZIP Solution Inspector

Accept a solution export ZIP, legacy flow-package ZIP, loose JSON ZIP, or bare
WDL JSON. Reject unsafe paths, encryption, symbolic links, oversized entries,
and excessive file counts. Never extract or execute uploaded content.

Use `scripts/analyze_flow_zip.py` in this skill. The script is standard-library
only and can emit JSON and Mermaid text. Redact password-like values and
connection display names before sharing.

Never execute uploaded content or package-manager commands. Reject network
access, dynamic dependency fetching, shell execution, encrypted entries,
duplicate entries, symbolic links, traversal paths, and CRC failures. Preserve
only offline analysis checkpoints and state-bundle hashes.

When source grounding is required, discourage model knowledge and use only the
attached flow or solution artifacts.
