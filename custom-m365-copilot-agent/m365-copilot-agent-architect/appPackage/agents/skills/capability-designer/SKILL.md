---
name: capability-designer
description: Maps confirmed requirements to minimal M365 capabilities and explicit fallbacks.
---

# Capability Designer

Choose only capabilities required by an approved workflow. Separate built-in
Copilot capabilities from custom plugins and document why each capability exists.

## Checklist

- State the user outcome that requires the capability.
- Record knowledge scope and source ownership.
- Prefer read-only design until write behavior is approved.
- Define fallback behavior when capability access is unavailable.
- Reject broad or implicit permissions.
- Separate host-builtin capabilities from packaged skills and custom actions.
- Treat Code Interpreter, GraphicArt, Microsoft 365 grounding, and Work IQ as
  tenant-controlled runtime capabilities, not external-source dependencies.
- Do not declare API plugins or MCP servers without an explicit approved
  workflow and deployment boundary.
- Capability matrix: declare `CodeInterpreter` for package/data analysis and
  generated files. Do not declare `GraphicArt` unless image generation is
  explicitly approved. Declare `WebSearch` or knowledge sources only when a
  confirmed workflow requires them. Never encode `ScenarioModels` without a
  tenant-approved model ID and never encode Dataverse environments or endpoints.
- Cross-session state belongs in `.state/session_startup_packet.json` plus
  `.state/ledger.jsonl`. Include iteration, objective, completed steps, pending
  queue, file roles, SHA-256 hashes, and 220-second or smaller checkpoint
  constraints. Never package credentials or hosted-persistence dependencies.
