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
    skills/
```

The build tool creates a ZIP with `manifest.json` at the archive root. The
validator consumes either that ZIP or the source directory and checks relative
references, frontmatter, limits, PNG dimensions, secrets, and archive entries.

## Runtime and state boundary

Code Interpreter and skill execution are isolated, ephemerally backed
environments. An app package must not depend on local variables or disk paths
surviving the container. Individual execution steps must be bounded and
intermediate work should be checkpointed to files.

For manual cross-session continuity, an agent may export a re-ingestible ZIP
containing working files plus a `.state/` startup manifest, bootstrap, checksums,
and execution ledger. A hosted Work IQ workspace or custom SDK journal is
tenant/runtime persistence, not an app-package dependency.
