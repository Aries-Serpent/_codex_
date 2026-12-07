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

Use `references/field-map.md` and `templates/declarative-agent.json` as
design-time aids. Run `scripts/check_frontmatter.py` on skill manifests.
