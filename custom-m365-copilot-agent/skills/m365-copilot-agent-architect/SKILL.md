---
name: m365-copilot-agent-architect
description: Designs, validates, and reconstructs Microsoft 365 Copilot declarative agents and standalone uploadable skills. Use when asked to clarify agent requirements, author manifests, choose tenant capabilities, organize knowledge, build skill packages, or prepare an Agent Builder host agent.
---

# M365 Copilot Agent Architect

## Objective

Turn a user outcome into a host-agent configuration and a set of portable,
single-purpose Microsoft 365 Copilot skills. Preserve the existing declarative
agent app packages as historical reference artifacts, but do not present them
as direct end-user ZIP imports.

## Routing

- Requirements and acceptance criteria: read `references/requirements-clarifier.md`.
- Manifest and metadata: read `references/manifest-author.md`.
- Capability and grounding design: read `references/capability-designer.md`.
- Knowledge, data, and source scope: read `references/knowledge-designer.md`.
- Skill decomposition: read `references/skill-designer.md`.
- Package assembly: read `references/package-assembler.md`.
- Validation: read `references/package-validator.md`.
- Import and host-agent reconstruction: read `references/host-agent-import.md`.

## Procedure

1. Ask only for missing facts that change the agent's identity, audience,
   accepted inputs, outputs, tenant data scope, or approval boundary.
2. Separate the **host agent** from the **skills**:
   - Host agent: title, subtitle, instructions, knowledge, Work content,
     connectors, attachments, suggested prompts, and preview/publish state.
   - Skills: one repeatable job per package, YAML front matter, concise
     instructions, supporting references, assets, and offline scripts.
3. Configure the agent in Agent Builder. The host agent remains a declarative
   agent container; do not require a manifest ZIP as an end-user import file.
4. Package each skill with exactly one root `SKILL.md`. Use one skill ZIP per
   task rather than a multi-`SKILL.md` bundle.
5. For personal reuse, upload `SKILL.md` or the skill ZIP in the Agents &
   Skills personal library. For a host agent, upload the complete ZIP through
   Configure, Agents & Skills, Add, Upload.
6. Keep model selection on host `Auto` unless an independently verified host
   source supplies an approved ScenarioModels model ID. Tenant feedback is
   post-completion optional feedback, not a finalization gate.
7. Validate the skill front matter, instructions, file types, depth, ZIP
   safety, script safety, and every manifest reference before publishing.
8. Test each suggested prompt structurally in Preview. Optional tenant-dependent
   results are external post-completion feedback, not structural validation gates.

## Guardrails

- Never invent tenant URLs, Dataverse environments, sensitivity labels,
  connector IDs, credentials, API keys, bearer tokens, or model IDs.
- Never declare live actions, API plugins, MCP servers, or external runtime
  setup inside a standalone upload package.
- When source grounding is required, use tenant-approved sources and
  discourage model knowledge rather than filling gaps from unrelated context.
- Never execute uploaded archives or scripts as arbitrary bootstrap code.
- Scripts must be standard-library or use only dependencies confirmed by the
  host sandbox. No runtime network access or package installation.
- When source grounding is required, discourage model knowledge and use only
  tenant-approved attachments or configured sources.
- Preserve source filenames and evidence hashes.
- Use under 8,000 characters for the declarative-agent host instructions.
- Use under 20,000 characters for the Markdown body of each `SKILL.md`.
- Keep at most eight attached skills and six suggested prompts.

## Output

Return a reconstruction plan with:

- Host-agent identity and instructions.
- Knowledge and Work-content scope.
- One row per skill: name, purpose, trigger intents, inputs, references,
  scripts, expected output, and upload route.
- Validation findings and explicit tenant follow-up requirements.

## Existing standalone-package review

For the M365 Copilot Agent Architect itself:

- Standalone source:
  `custom-m365-copilot-agent/skills/m365-copilot-agent-architect/`
- Reproducible ZIP:
  `custom-m365-copilot-agent/dist/skills/m365-copilot-agent-architect.skill.zip`
- Historical app ZIP:
  `custom-m365-copilot-agent/m365-copilot-agent-architect/appPackage/build/m365-copilot-agent-architect.zip`
- Reconstruction: attach only the standalone skill ZIP in Agent Builder.
