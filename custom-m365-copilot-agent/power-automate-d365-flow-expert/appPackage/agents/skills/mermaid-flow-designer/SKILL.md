---
name: mermaid-flow-designer
description: "Creates Mermaid flowchart TD diagrams with triggers, actions, subgraphs, branches, and runAfter labels."
---

# Mermaid Flow Designer

Render a valid Mermaid `flowchart TD` diagram.

- Put the trigger in a start node.
- Render action nodes by operation type and display name.
- Use subgraphs for `If`, `Switch`, `Foreach`, `Until`, and `Scope`.
- Show true and false branches or switch cases as separate subgraphs.
- Add runAfter edges and label statuses from the WDL.
- Sanitize labels and node identifiers so Mermaid receives only safe text.
- Never add hidden actions or dependencies not present in the export.
