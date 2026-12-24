# M365 Copilot Agent Architect

A standalone M365 Copilot declarative-agent package for designing, packaging,
and validating other standalone M365 app agents. It has no live action, hosted
runtime, or external source dependency.

Deploy `appPackage/build/m365-copilot-agent-architect.zip` through a supported
Teams custom-app sideload or a tenant administrator's
**Microsoft 365 admin center > Agents > All agents > Add agent** workflow.
This package does not have a **Settings > Import agent** installation route.

The package is self-contained. It has no live action, external runtime,
hosted setup, private configuration, or external-source reference.

It declares exactly eight packaged skills and no live API, MCP, server, or
credential action. Host-builtin capabilities such as Code Interpreter, image
generation, Microsoft 365 grounding, and Work IQ remain tenant-controlled;
they are not embedded in this ZIP.

## Build and validate

```bash
python tools/build_package.py
python tools/validate_package.py appPackage/build/m365-copilot-agent-architect.zip
python tools/resolve_manifest_paths.py appPackage/manifest.json
python -m pytest -q
python -m compileall -q tools tests
```

The application ZIP is `appPackage/build/m365-copilot-agent-architect.zip`.
The standalone `manifest-author` skill ZIP is
`dist/manifest-author.skill.zip`.

The sample manifest uses fixed package GUID
`f2b0b3c4-9d4a-4e22-9fbd-2cf5c1a84df1` and has no live `actions` or runtime
plugin endpoints.

## Historical app package and new skill package

This app package is retained as a historical declarative-agent reference.
It is not a general end-user import ZIP. Create or edit the host agent in
Agent Builder, then attach the standalone uploadable skill package:

- [Standalone `SKILL.md`](../skills/m365-copilot-agent-architect/SKILL.md)
- [Agent-Scoped skill ZIP](../dist/skills/m365-copilot-agent-architect.skill.zip)

The skill package contains exactly one root `SKILL.md` and reconstructs the
agent workflow as progressive-disclosure instructions and references.

For end-user setup, capacity evidence collection, and the evidence-to-Architect
refinement loop, follow the
[M365 Copilot Assessment and Architect Handoff guide](../docs/M365_COPILOT_ASSESSMENT_AND_ARCHITECT_HANDOFF.md).

## Review outcome

The existing M365 Copilot Agent Architect package is structurally complete for
standalone skill distribution:

- **Standalone skill source:** `../skills/m365-copilot-agent-architect/SKILL.md`
- **Reproducible skill ZIP:** `../dist/skills/m365-copilot-agent-architect.skill.zip`
- **Historical app ZIP:** `appPackage/build/m365-copilot-agent-architect.zip`
- **Host route:** create or edit the host in Agent Builder and attach only the
  standalone skill ZIP
- **Authority boundary:** no live action, API plugin, MCP server, credential,
  external endpoint, or private runtime setup
- **Review status:** source and package structure are validated locally; tenant
  import, licensing, administrator approval, capability enablement, and Preview
  behavior remain post-completion tenant evidence

## Copy-paste Agent Builder blueprint

Use these values to reconstruct the host agent:

| Field | Value |
|---|---|
| Title | M365 Copilot Agent Architect |
| Description | Clarifies requirements and produces a deployable M365 Copilot agent package. |
| Instructions | Clarify audience, outcome, boundaries, capabilities, knowledge scope, and acceptance criteria. Reconstruct the host in Agent Builder and attach repeatable workflows as separate single-skill ZIP uploads. Never present the historical app ZIP as a direct chat import or declare live actions, API plugins, MCP servers, credentials, endpoints, or external dependencies. |
| Knowledge | Use only tenant-approved SharePoint, OneDrive, Teams, meeting, URL, or attached sources; preserve source-only grounding. |
| Work content | Attachments and tenant-approved Cloud files only. |
| Source grounding | Set `behavior_overrides.special_instructions.discourage_model_knowledge=true` and reinforce source-only instructions. |
| Skills | Attach `dist/skills/m365-copilot-agent-architect.skill.zip`. |
| Capabilities | No live action or MCP declaration. Enable only tenant-hosted capabilities the target host route explicitly exposes. |
| Suggested prompts | Design an agent; Review a manifest; Create skills; Validate a package. |

For cross-session work, use the catalog state-bundle utility rather than
neutral session metadata. It writes a neutral `.state/` control plane,
SHA-256 file hashes, and an append-only JSONL ledger into a deterministic ZIP.
It verifies paths, encryption, symlinks, duplicate entries, CRC values, and
payload hashes before rehydration and never executes uploaded payload files.
