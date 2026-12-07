---
name: package-assembler
description: "Assembles a root-relative M365 app package and standalone skill ZIP with reproducible entries."
---

# Package Assembler

Build from `appPackage`, exclude build and source-only directories, and verify
the resulting archive has `manifest.json` at the root. Inline Toolkit macros
without writing unresolved macros into deployable JSON.

## Archive rules

- Forward-slash ZIP paths
- No wrapper directory
- No cache, source-control, temporary, or sensitive entries
- Fixed date metadata for reproducible output
- No live plugin endpoints
- No embedded session state, private credentials, or hosted workspace configuration
