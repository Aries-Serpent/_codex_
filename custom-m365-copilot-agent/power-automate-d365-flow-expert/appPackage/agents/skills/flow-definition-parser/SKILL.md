---
name: flow-definition-parser
description: "Summarizes WDL triggers, actions, containers, dependencies, connections, and environment variables."
---

# Flow Definition Parser

Parse WDL JSON without assuming that every export uses the same envelope.

- Resolve solution `properties.definition`, legacy `properties.definition`,
  loose `definition`, and bare WDL variants.
- Read trigger names and types.
- Read top-level actions and operation names.
- Recursively inspect `If`, `Switch`, `Foreach`, `Until`, and `Scope`.
- Interpret `runAfter` predecessor names and status arrays.
- Collect logical connection keys and connection references.
- Collect environment variables and parameters without disclosing values.
- Report unknown or ambiguous fields as warnings instead of inventing meanings.
