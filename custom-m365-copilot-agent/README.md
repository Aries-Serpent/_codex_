# Custom Microsoft 365 Copilot Agents

This directory contains standalone custom Microsoft 365 Copilot agents.
Every deployable agent is a single M365 app ZIP and does not require a hosted
runtime, external source repository, or live setup.

These are standalone Microsoft 365 Copilot declarative agents. They do not
reference this repository, any other source codebase, a cloud account, hosted
service, or private access value. The deployable ZIP for each agent is under
that agent directory.

## Distribution and installation contract

Microsoft 365 Copilot Chat and Agent Builder do not provide a general
**Settings > Import agent** flow for these app-package ZIPs. Use the route
approved for the target tenant:

1. For an individual Teams sideload, open Microsoft Teams on a supported desktop
   platform, then use **Apps > Manage your apps > Upload an app > Upload a
   custom app**. Teams sideloading is not supported on macOS.
2. For organization-wide deployment, an administrator can use
   **Microsoft 365 admin center > Agents > All agents > Add agent**.
3. When a ZIP is created through Agent Builder, it can be downloaded from
   **All agents** or the agent author's **...** menu. Embedded file content
   must be removed before packaging.

Tenant policy, licensing, administrator approval, and organizational catalog
workflow determine whether a package is visible and usable.

The ZIP must contain `manifest.json` at its root. It must include its icons,
declarative-agent JSON, localization, and every skill or other referenced file
inside the archive. It must not include source control metadata, test output,
build intermediates, tenant values, or external runtime configuration.

## Agent catalog

| Agent | Purpose | Deployable ZIP |
|---|---|---|
| [M365 Copilot Agent Architect](m365-copilot-agent-architect/README.md) | Design and validate standalone M365 declarative-agent app packages | [Deployable ZIP](m365-copilot-agent-architect/appPackage/build/m365-copilot-agent-architect.zip) |
| [Power Automate D365 Flow Expert](power-automate-d365-flow-expert/README.md) | Reverse-engineer solution-aware Power Automate flows and produce Mermaid diagrams | [Deployable ZIP](power-automate-d365-flow-expert/appPackage/build/power-automate-d365-flow-expert.zip) |

## Standalone package layout

```text
<agent-name>/
├── appPackage/
│   ├── manifest.json
│   ├── assets/
│   │   ├── color.png
│   │   └── outline.png
│   ├── loc/
│   └── agents/
│       ├── <agent-name>.json
│       └── skills/
├── docs/
├── fixtures/
├── schemas/
├── tests/
└── tools/
```

Only the contents of `appPackage/`, rooted at `manifest.json`, belong in the
deployable app ZIP. Source tools, tests, schemas, fixtures, documentation,
standalone skill sources, and build intermediates remain outside the app ZIP
unless they are explicitly required supporting resources for a skill.

## End-user Agent Builder and Copilot Chat context

End users normally enter Agent Builder from **Agents > New agent** in
Microsoft 365 Copilot Chat. The default **Describe** workflow creates a draft
from natural language, **Skip to configure** opens the structured form, and
templates provide preconfigured starting points. The agent is not created until
**Create** is selected.

The **Configure** view controls identity, instructions, knowledge, capabilities,
and suggested prompts. Instructions define purpose and workflow; knowledge
grounds responses in selected URLs or Microsoft 365 content; capabilities such
as Code Interpreter and image generation are opt-in; and up to six conversation
starters can be displayed. The **Try it** pane tests a draft before publishing.

After creation, users can invoke an agent from **All agents**, pin it, or use
`@mention` it in a conversation. `/` context grounding, attachments, inline
citations, source lists, and feedback controls remain part of the Copilot Chat
experience. Responses and data access remain subject to the signed-in user's
Microsoft Entra permissions and tenant data protection policies.

## Microsoft 365 resources

- [Microsoft 365 Copilot extensibility overview](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/)
- [Declarative agents overview](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/overview-declarative-agent)
- [Create declarative agents with Microsoft 365 Agents Toolkit](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/build-declarative-agents)
- [Declarative agent manifest 1.9](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/declarative-agent-manifest-1.9)
- [Microsoft 365 app manifest schema](https://learn.microsoft.com/en-us/microsoft-365/extensibility/schema/)
- [App package for Microsoft 365](https://learn.microsoft.com/en-us/office/dev/add-ins/overview/app-package-for-microsoft-365)
- [Skills in declarative agents](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/declarative-agent-skills)
- [Upload Microsoft Copilot custom agents](https://learn.microsoft.com/en-us/microsoft-365/copilot/agent-essentials/agent-lifecycle/agent-upload-agents)
- [Build a declarative agent](https://learn.microsoft.com/en-us/plugins/build-reuse-declarative-agents)
- [Build or reuse a skill](https://learn.microsoft.com/en-us/plugins/build-reuse-skills)
- [Build agents in Agent Builder](https://learn.microsoft.com/en-us/plugins/agent-builder-build-agents)
- [Add knowledge sources to an agent](https://learn.microsoft.com/en-us/plugins/agent-builder-add-knowledge)
- [Share and manage agents built in Agent Builder](https://learn.microsoft.com/en-us/plugins/agent-builder-share-manage-agents)
- [Build your own agent with Microsoft Copilot](https://support.microsoft.com/en-us/microsoft-365-copilot/build-your-own-agent-with-microsoft-365-copilot)
- [Get started with Microsoft 365 Copilot Chat](https://support.microsoft.com/en-us/microsoft-365-copilot/get-started-with-microsoft-365-copilot-chat)
- [Work IQ Dev Tools](https://microsoft.github.io/wiqd/)

The Work IQ and Microsoft documentation links are authoring references only.
They do not make the deployable agent packages depend on Work IQ, an external
service, or a development environment.

## Standalone quality checklist

- `manifest.json` is at ZIP root.
- Both icons exist and match the declared dimensions.
- Every skill and localization reference resolves inside the ZIP.
- No live action, external plugin, or runtime dependency is declared.
- No absolute paths, traversal, duplicate entries, symlinks, encryption, or
  oversized entries exist.
- No tenant values, PII, or sensitive values are included.
- The ZIP is CRC-tested and package-validated with synthetic input.
- The package contains no embedded file knowledge and no live action or runtime
  dependency.
- The intended Teams sideload or tenant administrator upload route is documented
  and tested before distribution.
