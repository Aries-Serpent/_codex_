# Custom Microsoft 365 Copilot Agents

This directory contains standalone custom Microsoft 365 Copilot agents.
Every deployable agent is a single M365 app ZIP and does not require a hosted
runtime, external source repository, or live setup.

These are standalone Microsoft 365 Copilot declarative agents. They do not
reference this repository, any other source codebase, a cloud account, hosted
service, or private access value. Importing an agent requires only the deployable
ZIP under its agent directory.

## Import contract

1. Open Microsoft 365 Copilot Chat.
2. Open **Settings**.
3. Select **Import agent**.
4. Choose the deployable ZIP.
5. Confirm the agent name, icon, and capabilities.

The ZIP must contain `manifest.json` at its root. It must include its icons,
declarative-agent JSON, localization, and every skill or other referenced file
inside the archive. It must not include source control metadata, test output,
build intermediates, tenant values, or external runtime configuration.

## Agent catalog

| Agent | Purpose | Deployable import ZIP |
|---|---|---|
| [M365 Copilot Agent Architect](m365-copilot-agent-architect/README.md) | Design and validate standalone M365 declarative-agent app packages | [Import ZIP](m365-copilot-agent-architect/appPackage/build/m365-copilot-agent-architect.zip) |
| [Power Automate D365 Flow Expert](power-automate-d365-flow-expert/README.md) | Reverse-engineer solution-aware Power Automate flows and produce Mermaid diagrams | [Import ZIP](power-automate-d365-flow-expert/appPackage/build/power-automate-d365-flow-expert.zip) |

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
│       ├── instruction.txt
│       └── skills/
├── docs/
├── fixtures/
├── schemas/
├── tests/
└── tools/
```

Only the contents of `appPackage/`, rooted at `manifest.json`, belong in the
deployable import ZIP. Source tools, tests, schemas, fixtures, and documentation
remain outside the ZIP.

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
- The ZIP is CRC-tested and the agent is test-imported with synthetic input.
