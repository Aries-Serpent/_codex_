# Custom Microsoft 365 Copilot Agents

This directory contains standalone custom Microsoft 365 Copilot agent
reference packages and uploadable single-skill workflows. Historical M365 app
ZIPs and standalone skill ZIPs are separate artifact classes; neither requires
a hosted runtime, external source, or live setup.

The package catalog now separates two artifact classes:

* **Historical declarative-agent app packages** remain under each agent
  `appPackage/build/` directory. They are reference implementations of the
  full declarative-agent app-package model (Teams app manifest plus
  declarative-agent JSON) and are retained for compatibility and provenance.
  Microsoft 365 Copilot Chat does not provide a general end-user `.zip` import
  for these full `manifest.json` plus declarative-agent packages.
* **Uploadable skill packages** are new single-SKILL.md distributions under
  `skills/` and `dist/skills/`. They follow the open agentskills.io model and
  can be uploaded personally or attached to a declarative host agent.

These are standalone Microsoft 365 Copilot declarative agents. They do not
reference this package catalog, any source codebase, a cloud account, hosted
service, or private access value. They contain no private key, JWT, API key,
bearer token, hosted token, AWS value, live server endpoint, or credential
configuration. The deployable ZIP for each agent is under that agent directory.

## Maintenance boundary

All review, package, documentation, test, and state-bundle work for this
catalog is segregated to `custom-m365-copilot-agent/**`. Generated files,
temporary data, caches, package outputs, and rehydration payloads must remain
under that directory.

Maintenance must not modify repository core code, GitHub workflows, secret
configuration, branch/ref state, deployments, protected environments, or pull
request and merge state. It must not execute uploaded scripts or flow content,
install packages, open network/process endpoints, or infer live tenant
authorization. Structural completion is complete only at the package level;
tenant licensing, administrator upload, capability enablement, and Preview
results remain external tenant evidence.

The maintainer scope includes capacity-auditor source, evidence taxonomy,
source-register, host-routing, tests, fixture data, state bundles, skill ZIP,
catalog documentation, and drift/CRC checks. Live tenant proof remains external
and is not a prerequisite for package maintenance or structural completion.

The repository maintainer profile outside this directory is a separate
repository-governance surface. Issue 5915 reconciles it with Capacity Auditor
maintenance and read-only Rubber-Duck Reconciler handoffs. That profile may
route scoped M365 package work only; it must not alter tenant state or exceed
the M365 catalog boundary. Hosted activation, live reviewer authority, and
tenant proof remain external until separately verified.

## Official source verification snapshot

Verified from Microsoft Learn on 2026-12-09:

- Agent Builder skill attachment uses one complete ZIP per repeatable workflow;
  Agent Builder supports up to eight skills, 50 MB ZIP, 25 MB per file, 350
  files, and three supporting-file levels.
- Agent Builder is not available in Teams group or 1:1 chats for its current
  declarative-agent route; tenant, client, region, and rollout evidence can
  still be required for availability.
- Code Interpreter is a host-managed sandbox capability. It rejects arbitrary
  network access and package installation assumptions and can return generated
  Office, PDF, chart, image, and data artifacts.
- Declarative-agent behavior overrides include source-grounding controls.
  Source-critical packages set
  `behavior_overrides.special_instructions.discourage_model_knowledge=true`.
- Cowork uses a distinct skill/skill-archive limit: up to 50 custom skills,
  250,000 prompt characters, 10 MB compressed archive, 50 MB uncompressed,
  and 100 files. These values do not replace Agent Builder or standalone ZIP limits.
- Work IQ is user/tenant-scoped and MCP/server resources remain host-runtime
  functions; package files do not embed tools, endpoints, or credentials.

### M365 Capacity Auditor official-source alignment

The capacity auditor source register is validated against Microsoft Learn:

- [Microsoft 365 agent management](https://learn.microsoft.com/en-us/microsoft-agent-365/admin/manage-copilot-agents-integrated-apps)
- [Microsoft 365 readiness report](https://learn.microsoft.com/en-us/microsoft-365/admin/activity-reports/microsoft-365-copilot-readiness)
- [Agent Builder](https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/agent-builder)
- [Declarative-agent skills](https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/declarative-agent-skills)
- [Manifest v1.9](https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/declarative-agent-manifest-1.9)
- [Behavior overrides](https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/declarative-agent-best-practices)
- [Code Interpreter](https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/code-interpreter)
- [Work IQ](https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/work-iq/)
- [Enable Work IQ](https://learn.microsoft.com/en-us/microsoft-365-copilot/extensibility/work-iq/enable-work-iq)
- [Manage Cowork](https://learn.microsoft.com/en-us/copilot/cowork/cowork-admin-governance)
- [Customize Cowork](https://learn.microsoft.com/en-us/copilot/cowork/copilot/cowork/cowork-customize)
- [Manage plugins, skills, and MCP servers](https://learn.microsoft.com/en-us/microsoft-agent-365/admin/manage-plugins-skills-mcp-servers)
- [Copilot connectors](https://learn.microsoft.com/en-us/microsoft-365/copilot/connectors/deployment-overview)
- [Purview DLP for Copilot](https://learn.microsoft.com/en-us/purview/dlp-microsoft365-copilot-location-learn-about)

## Distribution and installation contract

Agent creation itself remains in Agent Builder: open **Agents > New agent**,
use **Describe** or **Skip to configure**, configure the host identity,
instructions, knowledge, Work content, connectors, attachments, and suggested
prompts, test in **Preview**, then select **Create** or **Update**.

Skill import is a separate operation:

* **Personal skill library:** In Copilot Chat, open **Agents & Skills**,
  choose **Upload skill**, and upload one standalone `SKILL.md` file or a
  complete single-skill `.zip` package.
* **Host-agent skill attachment:** Open or create the agent in Agent Builder,
  expand **Configure → Skills → Add → Upload**, and upload the
  complete single-skill `.zip`.

Do not upload a full declarative-agent app ZIP as a skill. Do not upload an
archive containing multiple `SKILL.md` files. Every skill ZIP must contain
exactly one `SKILL.md` at archive root; split multi-skill bundles into
individual ZIP files or consolidate them into one master skill with routing
rules and files under `references/` and `scripts/`.

Personal skill use requires a qualifying Microsoft 365 Copilot license or
available tenant route and tenant permission to open Agents & Skills.
Host-agent skill use requires qualifying Copilot or metered access. Tenants
enforcing Microsoft Purview Information Barriers may block personal or
end-user uploads.

Microsoft 365 Copilot Chat and Agent Builder do not provide a general
**Settings > Import agent** flow for these app-package ZIPs. Use the route
approved for the target tenant:

1. For an individual Teams sideload, open Microsoft Teams on a supported desktop
   platform, then use **Apps > Manage your apps > Upload an app > Upload a
   custom app**. Teams sideloading availability can vary by desktop/web client,
   tenant policy, and rollout; verify the target client before distribution.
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
| [M365 Copilot Agent Architect](m365-copilot-agent-architect/README.md) | Historical declarative-agent reference | [Historical app ZIP](m365-copilot-agent-architect/appPackage/build/m365-copilot-agent-architect.zip) |
| [Power Automate D365 Expert](power-automate-d365-flow-expert/README.md) | Historical declarative-agent reference | [Historical app ZIP](power-automate-d365-flow-expert/appPackage/build/power-automate-d365-flow-expert.zip) |

## Uploadable skill catalog

| Skill | Personal upload source | Agent-Scoped ZIP |
|---|---|---|
| M365 Copilot Agent Architect | [Standalone SKILL.md](skills/m365-copilot-agent-architect/SKILL.md) | [Skill ZIP](dist/skills/m365-copilot-agent-architect.skill.zip) |
| Power Automate D365 Flow Expert | [Standalone SKILL.md](skills/power-automate-d365-flow-expert/SKILL.md) | [Skill ZIP](dist/skills/power-automate-d365-flow-expert.skill.zip) |
| EASM Authority Resolver | [Standalone SKILL.md](skills/easm-authority-resolver/SKILL.md) | [Skill ZIP](dist/skills/easm-authority-resolver.skill.zip) |
| EASM Context Compiler | [Standalone SKILL.md](skills/easm-context-compiler/SKILL.md) | [Skill ZIP](dist/skills/easm-context-compiler.skill.zip) |
| EASM Evaluation Harness | [Standalone SKILL.md](skills/easm-evaluation-harness/SKILL.md) | [Skill ZIP](dist/skills/easm-evaluation-harness.skill.zip) |
| EASM Validator | [Standalone SKILL.md](skills/easm-validator/SKILL.md) | [Skill ZIP](dist/skills/easm-validator.skill.zip) |
| Rubber-Duck Adversarial | [Standalone SKILL.md](skills/rubber-duck-adversarial/SKILL.md) | [Skill ZIP](dist/skills/rubber-duck-adversarial.skill.zip) |
| M365 Copilot Capacity Auditor | [Standalone SKILL.md](skills/m365-copilot-capacity-auditor/SKILL.md) | [Skill ZIP](dist/skills/m365-copilot-capacity-auditor.skill.zip) |
| D365 Evidence Query Gate | [Standalone SKILL.md](skills/d365-evidence-query-gate/SKILL.md) | [Skill ZIP](dist/skills/d365-evidence-query-gate.skill.zip) |
| D365 Adversarial Stop Gate | [Standalone SKILL.md](skills/d365-adversarial-stop-gate/SKILL.md) | [Skill ZIP](dist/skills/d365-adversarial-stop-gate.skill.zip) |
| D365 RCA Deliverables Checkpoint | [Standalone SKILL.md](skills/d365-rca-deliverables-checkpoint/SKILL.md) | [Skill ZIP](dist/skills/d365-rca-deliverables-checkpoint.skill.zip) |

Each skill uses one root `SKILL.md`, trigger-rich YAML front matter, and
progressive disclosure through optional `references/`, `assets/`, and
`scripts/` directories.

For a complete end-user setup and evidence-to-Architect workflow, use
[M365 Copilot Assessment and Architect Handoff](docs/M365_COPILOT_ASSESSMENT_AND_ARCHITECT_HANDOFF.md).

### Rubber-Duck Adversarial host blueprint

Use the standalone skill as a read-only reasoning workflow attached to an
Agent Builder host:

* **Title:** Rubber-Duck Adversarial
* **Description:** Source-bound comparative reasoning, adversarial challenge,
  dissent preservation, and explicit uncertainty review.
* **Knowledge:** only tenant-approved attachments or supplied documents;
  default to source-only grounding.
* **Work content:** enable only the approved Attachments and Cloud files needed
  for the supplied candidate.
* **Skills:** attach
  `dist/skills/rubber-duck-adversarial.skill.zip` once.
* **Capabilities:** do not package live actions, API plugins, MCP servers,
  credentials, endpoints, or external runtime setup.
* **Suggested prompts:** review assumptions, compare hypotheses, challenge a
  conclusion, preserve dissent, assess uncertainty, and return the advisory
  output contract.

The detailed copy-paste fields are in
`skills/rubber-duck-adversarial/references/m365-host-routing.md`.

### M365 Copilot Capacity Auditor host blueprint

Use the standalone skill as an evidence-first capacity and enablement reviewer
attached to an Agent Builder host:

* **Title:** M365 Capacity Auditor
* **Description:** Audits M365 Copilot licensing, policy, assignment,
  availability, billing, knowledge, lifecycle, and enablement evidence.
* **Knowledge:** only uploaded exports, administrator-provided reports,
  approved attachments, and official source extracts.
* **Work content:** attachments and approved Cloud files only.
* **Skills:** attach
  `dist/skills/m365-copilot-capacity-auditor.skill.zip` once.
* **Capabilities:** no live action or MCP declaration. A host may enable
  Code Interpreter only when the tenant explicitly authorizes it.
* **Suggested prompts:** audit licensing readiness, identify enabled and disabled
  capabilities, audit Agent Builder and skill limits, audit Work IQ billing,
  audit Cowork spending-policy access, and prepare an Agent Architect handoff.

The detailed copy-paste fields are in
`skills/m365-copilot-capacity-auditor/references/m365-host-routing.md`.

### D365 Evidence and RCA host blueprint

Use three standalone skill ZIPs as a read-only Dynamics 365 investigation
workflow attached to one Agent Builder host:

* **Title:** D365 Evidence & RCA Agent
* **Description:** Evidence-driven investigator for Dynamics 365, Dataverse,
  SQL 4 CDS, Power Automate, email tracking-token correlation, adversarial
  validation, stopping decisions, and standalone closeout packages.
* **Knowledge:** approved RCA and CRM administrator SOP documents only.
* **Work content:** scoped Cloud files, Outlook, Teams, and uploaded evidence.
* **Skills:** attach
  `dist/skills/d365-evidence-query-gate.skill.zip`,
  `dist/skills/d365-adversarial-stop-gate.skill.zip`, and
  `dist/skills/d365-rca-deliverables-checkpoint.skill.zip`.
* **Capabilities:** Code Interpreter for uploaded parsing and artifact
  generation; no live actions, API plugins, MCP servers, credentials,
  endpoints, or external runtime setup.
* **Human-in-the-loop:** generate bounded prefilled SQL 4 CDS or FetchXML
  instruments, let the CRM System Administrator execute authorized collection,
  and require CSV or JSON upload back into the session.

The complete field reconstruction is in
[D365 Evidence Host Blueprint](docs/d365-evidence-host-blueprint.md).
The evidence skill reuses the existing Power Automate D365 Expert for solution
and flow-structure analysis. The adversarial skill reuses the existing
Rubber-Duck Adversarial pattern for parallel hypotheses and dissent. The
checkpoint package preserves the existing catalog `.state` manifest and ledger
format instead of introducing a parallel state-bundle mechanism.

### Existing host-agent and standalone-skill review status

The current catalog has two historical declarative-app agents and
source-reviewed standalone host skills with direct copy-paste reconstruction
guidance:

| Host or standalone skill | Purpose | Standalone source | Reproducible ZIP | Reconstruction |
|---|---|---|---|---|
| M365 Copilot Agent Architect | Historical app agent and Agent Builder architect | [SKILL.md](skills/m365-copilot-agent-architect/SKILL.md) | [Skill ZIP](dist/skills/m365-copilot-agent-architect.skill.zip) | [Host blueprint](m365-copilot-agent-architect/README.md#copy-paste-agent-builder-blueprint) |
| M365 Capacity Auditor | Evidence-first capacity assessment | [SKILL.md](skills/m365-copilot-capacity-auditor/SKILL.md) | [Skill ZIP](dist/skills/m365-copilot-capacity-auditor.skill.zip) | [Host routing](skills/m365-copilot-capacity-auditor/references/m365-host-routing.md) |
| Rubber-Duck Adversarial | Read-only reasoning and adversarial review | [SKILL.md](skills/rubber-duck-adversarial/SKILL.md) | [Skill ZIP](dist/skills/rubber-duck-adversarial.skill.zip) | [Host routing](skills/rubber-duck-adversarial/references/m365-host-routing.md) |
| Power Automate D365 Expert | Historical app agent and solution-aware flow reviewer | [SKILL.md](skills/power-automate-d365-flow-expert/SKILL.md) | [Skill ZIP](dist/skills/power-automate-d365-flow-expert.skill.zip) | [Host blueprint](power-automate-d365-flow-expert/README.md#copy-paste-agent-builder-blueprint) |
| D365 Evidence Query Gate | Evidence register, timeline reconstruction, and bounded query gate | [SKILL.md](skills/d365-evidence-query-gate/SKILL.md) | [Skill ZIP](dist/skills/d365-evidence-query-gate.skill.zip) | [D365 host blueprint](docs/d365-evidence-host-blueprint.md) |
| D365 Adversarial Stop Gate | Dual validation passes and Evidence Exhaustion Gate | [SKILL.md](skills/d365-adversarial-stop-gate/SKILL.md) | [Skill ZIP](dist/skills/d365-adversarial-stop-gate.skill.zip) | [D365 host blueprint](docs/d365-evidence-host-blueprint.md) |
| D365 RCA Deliverables Checkpoint | Standalone RCA, closeout, communication, and checksum bundle | [SKILL.md](skills/d365-rca-deliverables-checkpoint/SKILL.md) | [Skill ZIP](dist/skills/d365-rca-deliverables-checkpoint.skill.zip) | [D365 host blueprint](docs/d365-evidence-host-blueprint.md) |

The historical app ZIPs remain reference-only architecture. Existing
single-workflow hosts attach exactly one standalone skill ZIP. The D365
investigation host attaches three modular skill ZIPs, one for evidence and
queries, one for adversarial validation and stopping, and one for deliverables
and checkpoints. All host reconstructions declare no live action or MCP
declaration. Tenant approval, Preview feedback, and live enablement remain
external follow-ups rather than structural-completion gates.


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

Uploadable skill packages use a separate layout:

```text
skills/<skill-name>/
├── SKILL.md
├── references/
├── scripts/
└── assets/

dist/skills/
└── <skill-name>.skill.zip
```

The ZIP must contain `SKILL.md` at the root, not inside an outer folder.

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

### Agent host and skill separation

Full declarative-agent app packages remain useful for historical M365 app
manifest reference. They are not the primary import format for an end-user
Agent Builder reconstruction. Reconstruct an agent in the following shape:

1. Create the host agent in **New agent → Describe** or **Configure**.
2. Set the title, subtitle, icon, instructions, knowledge, Work content,
   attachments, and suggested prompts on the host.
3. Upload each repeatable workflow as a separate single-skill `.zip` under
   **Configure → Skills → Add → Upload**.
4. Alternatively, browse an existing personal or organizational skill/agent
   and attach it to the host.
5. Test routing in **Preview**, complete structural validation, and treat
   tenant policy or capability feedback as post-completion validation data.
   Live tenant success is not required to finalize or publish this repository
   change set.

Host-agent instructions should keep orchestration and persona guidance concise
and delegate task procedures to attached skills. The skill `SKILL.md` should
carry trigger-rich routing, input contracts, deterministic procedures,
guardrails, and output schemas. This preserves the agent's identity while
moving repeatable execution details into progressive-disclosure skills.

### Host-agent Configure blueprint

Use the following controls in the Agent Builder Configure tab:

* **Identity:** select or upload an icon, set a title of no more than 30
  characters, and enter a concise agent description under
  **Describe your agent** of no more than 1,000 characters. The underlying
  manifest's raw `name` field allows up to 100 characters, but Agent Builder's
  Configure UI retains the stricter 30-character title limit.
* **Instructions:** stay within 8,000 characters. Put persona, grounding
  precedence, safety boundaries, and request-to-skill delegation rules here.
* **Skills:** use **Add → Upload** for complete single-skill ZIP
  packages. Use **Add → Browse** for existing personal skills or tenant-enabled
  organizational agents.
* **Knowledge:** add SharePoint/OneDrive or Teams/meeting sources, public URLs,
  or embedded files. Apply strict source-only grounding when the workflow must
  not infer from unrelated sources. Current stated limits include up to 100
  SharePoint files, 50 OneDrive files, up to five Teams chats and up to five
  Teams meetings, 4 public URLs, and 20 embedded local files.
  `.doc/.docx/.pdf/.ppt/.pptx/.txt` can be up to
  512 MB each; `.xls/.xlsx` are limited to 30 MB. Tenant/runtime availability
  remains authoritative.
* **Work content:** configure Cloud files, Outlook, Teams, Fabric, Copilot
  connectors, Web search, and Attachments separately. The signed-in user's
  Microsoft Entra permissions and tenant policies remain authoritative.
* **Suggested prompts:** configure up to six title/message starter cards in the
  UI. The raw manifest `conversation_starters` array allows up to 12 objects,
  while the Agent Builder experience exposes at most six.
* **Preview and publish:** test skill triggering, suggested prompts, and
  out-of-scope behavior structurally in Preview. Live tenant availability is
  not a gate for completing this package work; tenant feedback is handled only
  after the structural agent and skill artifacts are complete.

After creation, users can invoke an agent from **All agents**, pin it, or use
`@mention` it in a conversation. `/` context grounding, attachments, inline
citations, source lists, and feedback controls remain part of the Copilot Chat
experience. Responses and data access remain subject to the signed-in user's
Microsoft Entra permissions and tenant data protection policies.

### Copy-paste Agent Builder fields

The following values reconstruct the four host workflows. They are offline
authoring guidance, not live tenant configuration. Historical app ZIPs remain
reference-only; attach exactly one standalone skill ZIP when reconstruction
uses this table.

| Field | M365 Copilot Agent Architect | M365 Capacity Auditor | Rubber-Duck Adversarial | Power Automate D365 Expert |
|---|---|---|---|---|
| Icon | `m365-copilot-agent-architect/appPackage/assets/color.png` | Use an approved neutral host icon | Use an approved neutral host icon | `power-automate-d365-flow-expert/appPackage/assets/color.png` |
| Title | M365 Copilot Agent Architect | M365 Capacity Auditor | Rubber-Duck Adversarial | Power Automate D365 Expert |
| Description | Clarifies requirements and produces a deployable M365 Copilot agent package. | Audits M365 Copilot licensing, policy, assignment, availability, billing, knowledge, lifecycle, and enablement evidence. | Performs source-bound comparative reasoning, adversarial challenge, dissent preservation, and uncertainty review. | Guides Dynamics 365 administrators through solution-aware Power Automate flow configuration and validation. |
| Instructions | Clarify audience, outcome, boundaries, capabilities, and acceptance criteria. Reconstruct the host in Agent Builder and attach repeatable workflows as separate root-`SKILL.md` ZIP uploads. Never present a full app ZIP as a chat import or declare live actions, API plugins, MCP servers, endpoints, credentials, or external dependencies. | Accept only uploaded exports, reports, screenshots, copied settings, and official-source extracts. Preserve all seven evidence dimensions and contradictions. Never mutate, purchase, assign, publish, block, deploy, or call live tenant APIs. Require an evidence cutoff and next verification test. | Externalize each reasoning step, compare parallel hypotheses, preserve dissent, seek contradictory evidence, and distinguish missing evidence from irreducible uncertainty. Never execute code, publish results, approve deployments, or claim production proof. | Explain that the app-package ZIP is historical reference. Inspect only attached WDL JSON or solution exports, identify triggers, actions, dependencies, containers, connections, and variables, then summarize safely and optionally render Mermaid. Never execute uploaded content or declare live actions, endpoints, credentials, or tenant assumptions. |
| Knowledge scope | No default external knowledge. Use only explicitly scoped attachments or sources supplied by the user. | Uploaded tenant exports, approved reports/screenshots, and official-source extracts only. | Tenant-approved attachments or explicitly supplied documents only. | No default external knowledge. Use only explicitly scoped attachments or flow JSON/ZIP exports supplied by the user. |
| Work content | Attachments and explicitly selected Cloud files only. | Attachments and approved Cloud files only. | Attachments and explicitly selected Cloud files only. | Attachments and explicitly selected Cloud files only. |
| Source grounding | Set `behavior_overrides.special_instructions.discourage_model_knowledge=true` for source-critical tasks and reinforce source-only instructions. | Set `behavior_overrides.special_instructions.discourage_model_knowledge=true` and require explicit evidence source, date, attribution, and cutoff. | Set `behavior_overrides.special_instructions.discourage_model_knowledge=true` and preserve supplied evidence and dissent. | Set `behavior_overrides.special_instructions.discourage_model_knowledge=true` for attached-flow analysis and reinforce source-only inspection. |
| Capabilities | No live action or MCP declaration. | No live action or MCP declaration. Enable Code Interpreter only if the tenant explicitly authorizes it. | No live action or MCP declaration. | No live action or MCP declaration. Enable only tenant-hosted capabilities the target route explicitly exposes. |
| Model mode | Use host-visible `Auto`/`Quick response`/`Think deeper` or another independently verified host mode; do not pin a model ID. | Use host-visible `Auto`/`Quick response`/`Think deeper` or another independently verified host mode; do not pin a model ID. | Use host-visible `Auto`/`Quick response`/`Think deeper` or another independently verified host mode; do not pin a model ID. | Use host-visible `Auto`/`Quick response`/`Think deeper` or another independently verified host mode; do not pin a model ID. |
| Native context | Work IQ and user-selected work context only; no MCP/server declarations. | Work IQ and signed-in-user context only; no MCP/server declarations or credentials. | Supplied evidence context only; no hosted MCP/server declarations. | Work IQ and user-selected flow artifacts only; no MCP/server declarations. |
| Suggested prompts | Design an agent; Review a manifest; Create skills; Validate a package. | Audit licensing; Identify enabled/disabled capabilities; Audit Agent Builder; Audit Work IQ; Audit Cowork; Prepare Architect handoff. | Review assumptions; Compare hypotheses; Challenge a conclusion; Preserve dissent; Assess uncertainty; Return the evidence matrix. | Analyze an exported package; Explain the flow; Draw the Mermaid diagram; Review dependencies; Check deployment readiness. |
| Agents & Skills | Attach `dist/skills/m365-copilot-agent-architect.skill.zip`. | Attach `dist/skills/m365-copilot-capacity-auditor.skill.zip`. | Attach `dist/skills/rubber-duck-adversarial.skill.zip`. | Attach `dist/skills/power-automate-d365-flow-expert.skill.zip`. |

Do not combine multiple workflows into one ZIP. Each Agent & Skills attachment
must contain exactly one root `SKILL.md`, and no attachment may be a historical
declarative-agent app ZIP.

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
  when supported, visual attachments. Availability varies by product route and
  tenant policy; this is a host capability, not a packaged binary or server.
* **Declarative skills:** A skill is a `SKILL.md` plus optional resources and
  scripts. Agent Builder accepts a skill ZIP up to **50 MB** with
  **25 MB per file**, up to **350 files across all skills**, up to **8 skills**
  per agent, and a maximum **20,000-character** `SKILL.md`. The supporting-file
  depth limit is **3 levels**. A skill ZIP must contain exactly one root
  `SKILL.md`. YAML `name` is 1–64 characters and uses lowercase ASCII letters,
  digits, and single hyphens; YAML `description` is 1–1,024 characters and
  states both the task and invocation conditions. A skill may not install
  packages at runtime or assume internet access; the host determines available
  runtimes.
* **Skill mechanisms in 2026:** Standalone skills in Microsoft 365 Copilot Chat
  reached generally available status as their rollout completed in November
  2026 after beginning earlier in October. Declarative-agent manifest v1.9 also supports a
  first-class `agent_skills` array, with up to eight folder objects. These are
  distinct from Agent Builder's personal/agent-scoped skill ZIP attachment
  flow. This repository preserves all three mechanisms only as
  correctly-scoped reference formats.
* **Model selection:** Agent Builder can route through host modes such as
  **Auto** (default), **Quick response**, and **Think deeper**. The current
  manifest exposes `default_response_mode` with exactly those three values;
  tenant-enabled third-party models require the tenant's explicit
  administrator and user assignment.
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
  The generic Work IQ MCP surface includes fetch/fetch_blob,
  create/update/delete entity tools, do_action, call_function, ask/retrieve,
  list_agents, and runtime schema/search helpers. It is user/tenant governed
  and can also expose Copilot Pages and Workspaces in eligible deployments.

### 2026 native host-surface updates

The following host surfaces are current authoring/research context, not
embedded dependencies:

* **Work IQ:** The 2026 Work IQ MCP surface exposes read/create/update/delete
  entity tools, action/function calls, Copilot grounding/retrieval, and agent
  discovery through host-managed authorization. Work IQ resources remain
  user-scoped and policy-controlled. Do not package MCP server definitions,
  tool verbs, endpoints, credentials, or broad tenant assumptions.
* **Code Interpreter:** The host can run Python in an isolated sandbox,
  analyze Word, Excel, PowerPoint, PDF, CSV/TSV, and TXT/UTF8 inputs, and
  generate downloadable Office documents, PDF, charts, images, data, or
  processed files. Package scripts must still reject network/process behavior
  and must not depend on arbitrary outbound access.
* **Cowork and cross-session context:** Copilot Cowork can reuse selected prior
  Copilot Chat conversations and Cowork tasks, browse organization context,
  manage files, create or edit Office/PDF artifacts, and discover custom skills
  at session start. Availability and skill capacity are host/tenant-dependent;
  Cowork now documents support for up to 50 custom skills and prompts up to
  250,000 characters. A Cowork skill archive is documented at up to 10 MB
  compressed, 50 MB uncompressed, and 100 files. These limits are distinct from
  the Agent Builder declarative-host limit of eight skills and the standalone
  skill ZIP limit of 50 MB with 25 MB per file, 350 files, and three levels.
* **Model choices:** GPT-6.2 Sol and GPT-6.2 Astra are official 2026 Microsoft
  Copilot/Foundry model choices, but deployment and in-product availability
  are eligibility, tenant, and rollout dependent. GPT-6.2 Sol is the better
  confirmed production/coding choice; Astra availability may be limited to
  Frontier/other eligible surfaces. Use a host-visible mode such as Auto,
  Quick response, or Think deeper unless an independently verified host source
  supplies another supported mode; do not hard-code a model ID in a package.
* **Research and analysis:** The host may offer Researcher, Model Council,
  Computer Use, or analysis modes. Exact retirement/availability claims should
  be rechecked only through published documentation or later tenant feedback;
  neither source is a prerequisite for package completion. These are hosted
  experiences, not portable package capabilities.
* **Cross-chat continuity:** Explicitly selected prior conversations/tasks can
  become context for a new Cowork request. This is distinct from a neutral
  export/import state bundle. The dedicated `.state/` format remains the
  portable, integrity-checked carryover mechanism and never executes payload
  scripts or bootstrap code.

Tenant licensing, admin enablement, sensitivity labels, permissions, and data
loss prevention determine whether a capability is available. Structural package
validation is not proof that a capability or tenant action was authorized.

## Sandboxed execution and state carryover

Code Interpreter and Agent Skill execution environments are isolated and should
be treated as disposable:

* Execution can have host-imposed short ceilings. Do not assume a fixed
  Agent Builder or Code Interpreter timeout: a 220-second ceiling is
  documented by Azure Container Apps dynamic sessions for a separate Azure
  product, while this repository uses 220 seconds only as an internal
  state-bundle checkpoint design constant.
* Runtime storage is ephemeral. Checkpoint intermediate data after discrete
  steps instead of relying only on in-memory variables.
* For a standalone cross-session workflow, export a re-ingestible `.zip` state
  bundle. A neutral control plane such as `.state/session_startup_packet.json`
  can track iteration, objective, completed and pending steps, file roles,
  hashes, constraints, and an append-only ledger. The provided utility validates
  and restores only verified payload files and never executes bootstrap scripts.
* Vendored dependencies and offline packages may be included only when the
  target Agent Builder or skill quota permits. Do not assume package-manager
  access or outbound network access inside the sandbox.
* Work IQ Workspaces, Copilot Cowork, and Copilot Studio memory are hosted
  persistence options. They require tenant configuration and are not embedded
  dependencies of these ZIP packages.
* Microsoft Copilot SDK session journal, session filesystem, and enterprise
  runtime APIs are external custom-runtime abstractions. They are not supplied
  by an ordinary declarative-agent app ZIP and must not be inferred from the
  standalone package layout.

The state-bundle example is a portable workflow for user-managed round trips;
it does not create a server, source-control account, cloud account, or private credential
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
- [What's new for Microsoft 365 Copilot developers](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/whats-new)
- [Add skills to Agent Builder](https://learn.microsoft.com/en-us/microsoft-365/copilot/extensibility/agent-builder-add-skills)
- [Create and edit skills in Copilot](https://support.microsoft.com/en-us/microsoft-365-copilot/create-edit-skills-copilot)
- [Microsoft 365 app manifest schema](https://learn.microsoft.com/en-us/microsoft-365/extensibility/schema/)
- [App package for Microsoft 365](https://learn.microsoft.com/en-us/office/dev/add-ins/overview/app-package-for-microsoft-365)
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
- [Azure Container Apps dynamic sessions (separate Azure 220-second product, not M365 Agent Builder)](https://learn.microsoft.com/en-us/azure/container-apps/sessions-code-interpreter)
- [Build agents in Agent Builder](https://learn.microsoft.com/en-us/plugins/agent-builder-build-agents)
- [Add knowledge sources to an agent](https://learn.microsoft.com/en-us/plugins/agent-builder-add-knowledge)
- [Share and manage agents built in Agent Builder](https://learn.microsoft.com/en-us/plugins/agent-builder-share-manage-agents)
- [Build your own agent with Microsoft Copilot](https://support.microsoft.com/en-us/microsoft-365-copilot/build-your-own-agent-with-microsoft-365-copilot)
- [Get started with Microsoft 365 Copilot Chat](https://support.microsoft.com/en-us/microsoft-365-copilot/get-started-with-microsoft-365-copilot-chat)
- [Copilot Cowork overview](https://learn.microsoft.com/en-us/copilot/cowork/)
- [Use Copilot Cowork](https://learn.microsoft.com/en-us/copilot/cowork/use-cowork)
- [What's new in Copilot Cowork](https://learn.microsoft.com/en-us/copilot/cowork/whats-new)
- [GPT-6.2 Sol and GPT-6.2 Astra in Microsoft Copilot](https://techcommunity.microsoft.com/blog/microsoft-copilot-blog/available-today-openais-gpt-6-2-sol-and-gpt-6-2-astra-in-microsoft-copilot/4574229)
- [Researcher with Computer Use](https://support.microsoft.com/en-us/microsoft-365-copilot/get-started-using-researcher-with-computer-use-in-microsoft-365-copilot-frontier)

The Work IQ and Microsoft documentation links are authoring references only.
They do not make the deployable agent packages depend on Work IQ, an external
service, or a development environment.

## External feedback status

Live tenant validation, administrator upload, Copilot license eligibility,
tenant capability authorization, source/knowledge permission, and end-to-end
Agent Builder skill triggering are not completion gates. They remain optional
external feedback for after agents and skills are structurally complete. Their
absence must not block finalization or publication of this repository change
set.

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

## Standalone skill upload checklist

- Exactly one `SKILL.md` exists and is at ZIP root.
- `SKILL.md` begins with YAML front matter containing unquoted `name` and
  `description`.
- The name matches the lowercase 1–64-character hyphen rule.
- The description is 1–1,024 characters and states what it does and when to use it.
- The instruction body is under 20,000 characters.
- The ZIP is under 50 MB; each file is under 25 MB.
- At least 350 files are not exceeded and supporting depth is not over 3.
- The package contains no BOM, duplicate entries, traversal paths, encryption,
  symlinks, source-only files, unsupported file types, live endpoints,
  credentials, or dynamic package/network/shell behavior.
- Personal uploads use **Agents & Skills → Upload skill**; host-agent uploads
  use **Configure → Skills → Add → Upload**.
