# Custom Microsoft 365 Copilot Agents

This directory contains standalone custom Microsoft 365 Copilot agents.
Every deployable agent is a single M365 app ZIP and does not require a hosted
runtime, external source repository, or live setup.

These are standalone Microsoft 365 Copilot declarative agents. They do not
reference this repository, any other source codebase, a cloud account, hosted
service, or private access value. They contain no private key, JWT, API key,
bearer token, GitHub token, AWS value, live server endpoint, or credential
configuration. The deployable ZIP for each agent is under that agent directory.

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
| [Power Automate D365 Expert](power-automate-d365-flow-expert/README.md) | Reverse-engineer solution-aware Power Automate flows and produce Mermaid diagrams | [Deployable ZIP](power-automate-d365-flow-expert/appPackage/build/power-automate-d365-flow-expert.zip) |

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

## Runtime tools, skills, and model context

These declarative-agent packages are scoped to the capabilities provided by the
host. They do not implement or embed hosted runtime infrastructure:

* **Code Interpreter:** When explicitly enabled, Code Interpreter runs isolated
  Python analysis for eligible attached or grounded files and can generate
  downloadable documents, spreadsheets, presentations, PDF, data, and image
  artifacts. Microsoft documents Word, Excel, PowerPoint, PDF, CSV/TSV, and
  TXT/UTF8 support; additional formats are host-dependent and must not be
  assumed. A package should not assume arbitrary network access or credentials.
* **Image generation:** GraphicArt creates inline raster assets from text and,
  when supported, visual attachments. This is a host capability, not a packaged
  binary or server.
* **Declarative skills:** A skill is a `SKILL.md` plus optional resources and
  scripts. Agent Builder accepts a skill ZIP up to **50 MB** with
  **25 MB per file**, up to **350 files across all skills**, up to **8 skills**
  per agent, and a maximum **20,000-character** `SKILL.md`. The supporting-file
  depth limit is **3 levels**. Skills Toolkit directories are subject to the
  complete app-package limit of **10 MB**. A skill may not install packages at
  runtime or assume internet access; the host determines available runtimes.
* **Model selection:** Agent Builder can route through host modes such as
  **Auto**, **General**, and **Deep**. Tenant-enabled third-party models require
  the tenant's explicit administrator and user assignment.
* **Manifest capabilities:** Host-managed capability objects can include web
  search, SharePoint/OneDrive, Teams messages, email, meetings, people,
  Microsoft 365 connectors, Dataverse, Fabric, Code Interpreter, GraphicArt,
  scenario models, skills, behavior overrides, and explicitly approved actions.
  These packages intentionally omit live actions, API plugins, MCP servers,
  and external endpoints.
* **Work IQ:** Microsoft 365 Copilot uses Work IQ as a tenant and user-scoped
  enterprise context layer. Work IQ MCP tools and resources are host-runtime
  functions, not files or credentials to package. Any action must run with the
  signed-in user's delegated identity and tenant policy controls.

Tenant licensing, admin enablement, sensitivity labels, permissions, and data
loss prevention determine whether a capability is available. Structural package
validation is not proof that a capability or tenant action was authorized.

## Sandboxed execution and state carryover

Code Interpreter and Agent Skill execution environments are isolated and should
be treated as disposable:

* Individual execution steps can have short hard ceilings; the Azure Container
  Apps Code Interpreter session API documents a 220-second maximum execution
  time. Large work should be split into checkpointed steps.
* Runtime storage is ephemeral. Checkpoint intermediate data after discrete
  steps instead of relying only on in-memory variables.
* For a standalone cross-session workflow, export a re-ingestible `.zip` state
  bundle. A neutral control plane such as `.state/session_startup_packet.json`
  can track iteration, objective, completed and pending steps, file roles,
  hashes, and constraints; a bootstrap script can validate and restore files,
  and an append-only ledger can record completed actions.
* Vendored dependencies and offline packages may be included only when the
  target Agent Builder or skill quota permits. Do not assume package-manager
  access or outbound network access inside the sandbox.
* Work IQ Workspaces, Copilot Cowork, and Copilot Studio memory are hosted
  persistence options. They require tenant configuration and are not embedded
  dependencies of these ZIP packages.
* The Microsoft Copilot SDK 2.0 uses durable abstractions such as session
  journals and pluggable session filesystems in custom enterprise runtimes.
  Those APIs are not supplied by an ordinary declarative-agent app ZIP.

The state-bundle example is a portable workflow for user-managed round trips;
it does not create a server, repository, cloud account, or private credential
dependency.

The catalog includes a standard-library state-bundle utility at
`tools/state_bundle.py`. It exports deterministic `.zip` bundles with
`.state/session_startup_packet.json`, `.state/ledger.jsonl`, payload SHA-256
hashes, 220-second checkpoint constraints, and append-only JSONL ledger entries.
It verifies archive safety and every payload hash before rehydration. It does
not execute uploaded scripts, bootstrap routines, flow content, or package
installers.

```sh
python3 state_bundle.py export ./.state-input exported-state.zip \
  --objective "Checkpoint standalone M365 work"
python3 state_bundle.py verify exported-state.zip
python3 state_bundle.py rehydrate exported-state.zip ./rehydrated-state
```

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
- [Skills in declarative agents](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/declarative-agent-skills)
- [Code Interpreter for declarative agents](https://learn.microsoft.com/en-us/plugins/code-interpreter)
- [Declarative agent capabilities](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/typespec-capabilities)
- [Work IQ MCP overview](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/work-iq/mcp/overview)
- [Work IQ MCP tool reference](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/work-iq/mcp/tool-reference)
- [Work IQ overview](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/work-iq/)
- [Dynamic sessions in Azure Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/sessions)
- [Serverless Code Interpreter sessions](https://learn.microsoft.com/en-us/azure/container-apps/sessions-code-interpreter)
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
