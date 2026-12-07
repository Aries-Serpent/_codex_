# Architecture

The workspace separates package sources, design templates, schemas, tools,
tests, and evaluation data.

```text
appPackage/
  manifest.json
  assets/
  loc/
  agents/
    agent-architect.json
    instruction.txt
    adaptive-cards/
    knowledge/
    plugins/
    skills/
```

The build tool creates a ZIP with `manifest.json` at the archive root. The
validator consumes either that ZIP or the source directory and checks relative
references, frontmatter, limits, PNG dimensions, secrets, and archive entries.
