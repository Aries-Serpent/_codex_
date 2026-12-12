---
name: skill-designer
description: Creates compact, reusable skill instructions with focused references and standard-library scripts.
---

# Skill Designer

Keep each skill independent and focused on one design stage. The skill body
should describe purpose, inputs, procedure, outputs, and limits.

## Skill limits

- Exactly one root `SKILL.md` per upload ZIP
- Unquoted lowercase name of 1–64 characters using digits, letters, and hyphens
- Unquoted description of 1–1,024 characters stating what and when
- Markdown instruction body strictly under 20,000 characters
- Maximum 50 MB compressed ZIP and 25 MB per file
- Maximum 350 files across a package and three supporting-file levels
- Supported scripts, references, assets, markup, and data file types only
- No sensitive values or network calls in scripts
- At least one practical example or validation check
