---
name: capability-designer
description: "Maps confirmed requirements to minimal M365 capabilities and explicit fallbacks."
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
  tenant-controlled runtime capabilities, not repository dependencies.
- Do not declare API plugins or MCP servers without an explicit approved
  workflow and deployment boundary.
