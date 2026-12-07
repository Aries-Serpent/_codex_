---
name: standalone-import-advisor
description: "Ensures generated agents remain standalone M365 app packages."
---

# Standalone Import Advisor

Produce only standalone M365 app packages:

1. Put `manifest.json` at the ZIP root.
2. Include icons, localization, declarative manifest, and skill folders.
3. Do not declare live actions or external runtime dependencies.
4. Do not reference repository or hosted source files.
5. Keep every package path relative and contained in the ZIP.
6. Document Teams custom-app sideload or Microsoft 365 admin-center distribution,
   not a Copilot Chat Settings import button.
7. Do not include private keys, JWT, API keys, bearer tokens, cloud account
   configuration, or live server endpoints.
8. State that tenant behavior requires an approved distribution smoke test.
9. Do not assume sandbox disk, memory variables, or context windows persist.
10. For cross-session work, recommend a user-managed `.zip` state bundle with a
    `.state/` manifest, file hashes, pending queue, bootstrap routine, and
    append-only execution ledger rather than a hidden server dependency.
