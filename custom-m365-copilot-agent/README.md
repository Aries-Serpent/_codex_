# Custom Microsoft 365 Copilot Agents

This directory contains standalone custom Microsoft 365 Copilot agents.
Each agent is a self-contained M365 app package that can be selected for
import through Microsoft 365 Copilot Chat.

The packages do not depend on this repository, a hosted server, AWS, GitHub,
authentication services, or an external runtime. The source folders remain
available for development and test evidence, but the deployable ZIP is the
only artifact needed for import.

## Agent catalog

| Agent | Purpose | Route | Status | Source | Deployable package |
|---|---|---|---|---|---|
| [M365 Copilot Agent Architect](m365-copilot-agent-architect/README.md) | Clarify requirements, generate M365 app-manifest and declarative-agent source, and validate packages | Declarative agent | Available | [Source](m365-copilot-agent-architect/) | [Import ZIP](m365-copilot-agent-architect/appPackage/build/m365-copilot-agent-architect.zip) |
| [Power Automate D365 Flow Expert](power-automate-d365-flow-expert/README.md) | Reverse-engineer solution-aware Power Automate flows for Dynamics 365 Customer Service workspace and produce redacted summaries and Mermaid diagrams | Declarative agent | Available | [Source](power-automate-d365-flow-expert/) | [Import ZIP](power-automate-d365-flow-expert/appPackage/build/power-automate-d365-flow-expert.zip) |

Future agents should be appended to this table before they are documented
elsewhere. A new row should include an owner or purpose, the development route,
its repository status, source path, and package or deployment path.

## Add another agent

Create a dedicated subdirectory using a short, lower-kebab-case name:

```text
custom-m365-copilot-agent/
├── README.md
├── m365-copilot-agent-architect/
└── <new-agent-name>/
    ├── README.md
    ├── appPackage/
    ├── docs/
    ├── evals/
    ├── schemas/
    ├── templates/
    ├── tests/
    ├── tools/
    └── dist/
```

For a new declarative agent, the preferred source layout is:

```text
<new-agent-name>/
├── appPackage/
│   ├── manifest.json
│   ├── assets/
│   │   ├── color.png
│   │   └── outline.png
│   ├── loc/
│   ├── agents/
│   │   ├── <agent-name>.json
│   │   ├── instruction.txt
│   │   ├── adaptive-cards/
│   │   ├── knowledge/
│   │   ├── plugins/
│   │   └── skills/
│   └── build/
├── docs/
├── evals/
├── templates/
├── tests/
└── tools/
```

## Standalone import contract

The deployable app ZIP must be sufficient for a manual import:

1. Open Microsoft 365 Copilot Chat.
2. Open Settings.
3. Select Import agent.
4. Choose the agent ZIP.
5. Confirm the agent name, icon, and declared capabilities.

The ZIP must contain `manifest.json` at its root and must not depend on files
outside the archive. Do not include a server URL, AWS configuration,
authentication data, OAuth state, private source material, or repository
references.

Keep the deployable ZIP root-relative: `manifest.json` must be at ZIP root.
Manifest references must resolve exactly within the package.

## Repository resources

| Resource | Purpose |
|---|---|
| [Agent Architect README](m365-copilot-agent-architect/README.md) | Project overview and build commands |
| [Architecture](m365-copilot-agent-architect/docs/architecture.md) | Component boundaries and package architecture |
| [Tooling](m365-copilot-agent-architect/docs/tooling.md) | Local builder, validator, resolver, and scaffolding tools |
| [Generated overview](m365-copilot-agent-architect/docs/generated-overview.md) | Generated project summary |
| [Schemas](m365-copilot-agent-architect/schemas/) | Illustrative app, declarative-agent, plugin, skill, and evaluation schemas |
| [Templates](m365-copilot-agent-architect/templates/) | Basic, knowledge, plugin, skill, requirements-review, and package templates |
| [Evaluation data](m365-copilot-agent-architect/evals/eval-set.jsonl) | Offline agent-evaluation cases |
| [Package tests](m365-copilot-agent-architect/tests/) | Manifest, skill, ZIP, resolver, and tool tests |
| [Power Automate D365 Flow Expert README](power-automate-d365-flow-expert/README.md) | Project overview, build commands, and parser usage |
| [Power Automate D365 Architecture](power-automate-d365-flow-expert/docs/architecture.md) | Component boundaries and package architecture |
| [Power Automate ZIP Formats](power-automate-d365-flow-expert/docs/zip-formats.md) | Supported solution, legacy, loose, and bare WDL layouts |
| [Power Automate Standalone Skill](power-automate-d365-flow-expert/dist/power-automate-d365-flow-expert.skill.zip) | Root-SKILL.md package for ZIP solution inspection |

## Development choices

Choose the route that matches the actual requirement before adding files:

- **Agent Builder:** no-code or low-code declarative-agent authoring.
- **Microsoft 365 Agents Toolkit:** pro-code source-controlled declarative-agent
  and custom-engine development.
- **Declarative agent:** Copilot-hosted instructions, knowledge, skills, and
  declared actions.
- **Custom engine agent:** self-hosted orchestration and model selection using
  the Microsoft 365 Agents SDK or another supported AI stack.
- **Copilot Studio:** topic-driven or workflow-oriented agents, generally
  exported and imported as Power Platform solutions.
- **Standalone skill:** reusable task instructions and optional resources or
  scripts, uploaded separately from a complete declarative agent.

Do not assume that an app-package ZIP, an Agent Builder skill ZIP, a plugin ZIP,
and a Copilot Studio solution ZIP have the same structure.

## Official Microsoft documentation

### Start here

- [Microsoft 365 Copilot extensibility overview](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/)
- [Declarative agents overview](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/overview-declarative-agent)
- [Build declarative agents with Microsoft 365 Agents Toolkit](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/build-declarative-agents)
- [Build agents in Agent Builder](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/agent-builder)
- [Copilot Developer Camp](https://microsoft.github.io/copilot-camp/)

### Manifests and app packaging

- [Microsoft 365 app manifest schema reference](https://learn.microsoft.com/en-us/microsoft-365/extensibility/schema/)
- [Declarative agent manifest 1.9](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/declarative-agent-manifest-1.9)
- [App package for Microsoft 365](https://learn.microsoft.com/en-us/office/dev/add-ins/overview/app-package-for-microsoft-365)
- [API and MCP plugin manifest reference](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/plugin-manifest-2.4)
- [Package a plugin for Microsoft 365 Copilot](https://learn.microsoft.com/en-us/plugins/package-plugin)
- [Validate a plugin package](https://learn.microsoft.com/en-us/plugins/validate-plugin)
- [Upload Microsoft Copilot custom agents](https://learn.microsoft.com/en-us/microsoft-365/copilot/agent-essentials/agent-lifecycle/agent-upload-agents)

### Skills and knowledge

- [Add skills to a declarative agent in Agent Builder](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/agent-builder-add-skills)
- [Skills in declarative agents](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/declarative-agent-skills)
- [Build Skills for Microsoft 365 Copilot Chat](https://learn.microsoft.com/en-us/plugins/build-copilot-chat-skills)
- [Add knowledge sources to a declarative agent](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/build-declarative-agents-add-knowledge)

### Plugins, MCP, and custom engines

- [Configure remote MCP servers](https://learn.microsoft.com/en-us/plugins/configure-plugin-mcp-servers)
- [MCP servers as plugin capabilities](https://learn.microsoft.com/en-us/plugins/plugin-type-mcp-servers)
- [Custom engine agent overview](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/overview-custom-engine-agent)
- [Create and deploy agents with the Microsoft 365 Agents SDK](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/create-deploy-agents-sdk)
- [Bring existing agents into Microsoft 365 Copilot](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/bring-agents-to-copilot)

### Copilot Studio and environment lifecycle

- [Microsoft Copilot Studio documentation](https://learn.microsoft.com/en-us/microsoft-copilot-studio/)
- [Export and import agents using solutions](https://learn.microsoft.com/en-us/microsoft-copilot-studio/authoring-solutions-import-export)
- [Import solutions in Power Platform](https://learn.microsoft.com/en-us/power-apps/maker/data-platform/import-update-export-solutions)
- [SolutionPackager tool](https://learn.microsoft.com/en-us/power-platform/alm/solution-packager-tool)
- [Power Automate export a solution](https://learn.microsoft.com/en-us/power-automate/export-flow-solution)
- [Automate Dynamics 365 Customer Service workspace tasks](https://learn.microsoft.com/en-us/dynamics365/guidance/resources/cs-pad-automation)
- [Power Automate export a solution](https://learn.microsoft.com/en-us/power-automate/export-flow-solution)
- [Automate Dynamics 365 Customer Service workspace tasks](https://learn.microsoft.com/en-us/dynamics365/guidance/resources/cs-pad-automation)

## Standalone review checklist

Before using a sample, verify:

- the target schema version;
- tenant and license requirements;
- no live action or external network dependency;
- whether the artifact is declarative, custom-engine, plugin, or Copilot Studio;
- whether generated identifiers, endpoints, and environment values are placeholders;
- whether the sample has been superseded by newer Microsoft documentation.

## Build checklist

1. Define the user, task, success criteria, boundaries, and prohibited behavior.
2. Choose declarative, custom-engine, Copilot Studio, plugin, MCP, or standalone
   skill packaging.
3. Identify approved knowledge sources and least-privilege capabilities.
4. Create a dedicated source directory under this catalog.
5. Keep instructions, manifests, assets, skills, knowledge, plugins, and tests
   in the source package.
6. Do not include credentials, private endpoints, tenant identifiers, test
   data, logs, caches, build intermediates, or unrelated repository files.
7. Use the project builder and validator before distribution.
8. Test explicit skill selection and automatic skill selection when skills are used.
9. Validate runtime behavior, authentication, consent, permissions, and
   representative failure paths in the intended tenant.
10. Record deployment, ownership, support, and update procedures.

## Security and publication

- Keep live plugin endpoints, OAuth configuration, and connection references
  separate from source examples until values are approved.
- Prefer least-privilege knowledge and action capabilities.
- Review embedded documents and skill scripts for sensitive or personal data.
- Validate package paths and reject absolute paths or parent traversal.
- Confirm the target host, tenant, license, and administrative upload route.
- Treat successful structural validation as a package-quality result, not as
  proof of runtime behavior or store approval.
