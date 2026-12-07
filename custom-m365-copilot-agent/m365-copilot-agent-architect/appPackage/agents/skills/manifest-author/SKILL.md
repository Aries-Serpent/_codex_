---
name: manifest-author
description: "Authors declarative-agent manifests with stable IDs, clear metadata, instructions, and relative references."
---

# Manifest Author

Create or revise the declarative-agent JSON from confirmed requirements. Keep
package and agent identifiers stable and use only manifest-relative references.

## Review

1. Validate required name, description, version, and instructions.
2. Preserve the fixed GUID unless an explicit migration is requested.
3. Resolve all relative instructions, skills, knowledge, and plugin files.
4. Reject live actions, undocumented endpoints, and embedded sensitive values.
5. Keep the manifest minimal and explain every capability.

For v1.9 declarative-agent JSON:

- Agent name: 30 characters or fewer.
- Description: 1,000 characters or fewer.
- Instructions: 8,000 characters or fewer.
- Conversation starters: six or fewer.
- Exactly eight skill folders.
- `capabilities`: use official objects such as `{"name":"CodeInterpreter"}`.
- No live `actions`, API plugins, MCP servers, server declarations, external
  endpoints, private values, or tenant assumptions.

Use `references/field-map.md` and `templates/declarative-agent.json` as
design-time aids. Run `scripts/check_frontmatter.py` on skill manifests.
