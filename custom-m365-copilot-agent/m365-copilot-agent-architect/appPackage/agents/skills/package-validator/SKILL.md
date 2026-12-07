---
name: package-validator
description: "Validates package structure, references, icons, secrets, skill limits, and prohibited entries."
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
