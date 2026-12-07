---
name: flow-definition-parser
description: "Identifies triggers, actions, runAfter dependencies, expressions, and nested containers."
---

# Flow Definition Parser

Parse Workflow Definition Language JSON into a plain-English model:

1. Identify the trigger and trigger type.
2. Read top-level actions in runAfter order.
3. Recurse into If, Switch, Foreach, Until, and Scope containers.
4. Preserve status edges and branch labels.
5. Identify connection keys and environment variable names.
6. Redact password-like values and connection display names.
7. Do not execute uploaded flow or solution scripts and do not assume a tenant,
   Dataverse environment, connection, or endpoint.
8. For checkpointed work, export a neutral `.state/` manifest and append-only
   ledger in a deterministic `.zip`; verify SHA-256 hashes before rehydration.
