---
name: package-validator
description: Validates package structure, references, icons, secrets, skill limits, and prohibited entries.
---

# Package Validator

Validate the source directory or built ZIP and report every finding with a
stable category and path.

Use the smallest failed check to identify root causes first:
1. Root manifest and JSON syntax
2. Icon dimensions and relative references
3. Skill count, frontmatter, limits, and depth
4. Sensitive values and prohibited archive entries
5. Live actions and runtime endpoints

Enforce the standalone package limits:

- Historical app package: exactly eight declarative skill directories.
- Uploadable skill ZIP: exactly one root `SKILL.md`, no other nested SKILL.md.
- Skill name: 1–64 characters, lowercase, digits, and single hyphens.
- Skill description: 1–1,024 characters, unquoted, trigger-rich.
- Skill instruction body: under 20,000 characters.
- Exactly eight skill directories.
- Up to 350 files across all skills.
- No individual skill file over 25 MB.
- Maximum supporting-file depth of three levels.
- Maximum standalone skill ZIP size of 50 MB.
- Maximum app-package ZIP size of 10 MB.
- App manifest name limits, declarative name limit, six starter limit,
  description and instruction limits.
- Capability objects must use official v1.9 capability names and contain no
  live endpoint, credential, server, plugin, or MCP fields.
- Archive entries must pass duplicate, traversal, encryption, symlink, device,
  CRC, source-only, and script-network checks.
