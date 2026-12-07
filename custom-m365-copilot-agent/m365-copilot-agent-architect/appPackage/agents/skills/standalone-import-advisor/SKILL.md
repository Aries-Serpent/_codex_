---
name: standalone-import-advisor
description: Ensures generated agents remain standalone M365 app packages.
---

# Standalone Import Advisor

Preserve historical standalone M365 app packages and add new skill-upload artifacts:

1. Keep an existing `manifest.json` app package for historical declarative-agent
   reference. Do not present it as a general end-user app ZIP import.
2. Create the host agent through Agent Builder rather than reconstructing its
   declarative ZIP directly inside chat.
3. Configure host identity, instructions, knowledge, Work content, connectors,
   attachments, and suggested prompts in the host agent.
4. Package each repeatable workflow as one independent skill ZIP with exactly
   one root `SKILL.md`.
5. Do not declare live actions or external runtime dependencies.
6. Do not reference repository or hosted source files.
7. Keep every package path relative and contained in the ZIP.
8. Document Teams custom-app sideload or Microsoft 365 admin-center distribution,
   not a Copilot Chat Settings import button.
9. Do not include private keys, JWT, API keys, bearer tokens, cloud account
   configuration, or live server endpoints.
10. State that tenant behavior requires an approved distribution smoke test.
11. Do not assume sandbox disk, memory variables, or context windows persist.
12. For cross-session work, recommend a user-managed `.zip` state bundle with a
    `.state/` manifest, file hashes, pending queue, bootstrap routine, and
    append-only execution ledger rather than a hidden server dependency.
