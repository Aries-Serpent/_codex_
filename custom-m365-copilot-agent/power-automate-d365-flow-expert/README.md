# Power Automate D365 Expert

This isolated project provides a Microsoft 365 Copilot declarative agent for
Dynamics 365 administrators who design or review solution-aware Power Automate
flows for Dynamics 365 Customer Service workspace.

The agent is standalone: it has no live action endpoint, performs no remote
calls, and never executes uploaded archive content. Upload an exported flow ZIP
or solution ZIP; the included skill analyzes WDL JSON, redacts password-like
values and connection display names, summarizes the flow, and produces Mermaid
`flowchart TD` diagrams.

Deploy `appPackage/build/power-automate-d365-flow-expert.zip` through a supported
Teams custom-app sideload or a tenant administrator's
**Microsoft 365 admin center > Agents > All agents > Add agent** workflow.
This package does not have a **Settings > Import agent** installation route.
No external source, hosted runtime, or external setup is required.

The package is self-contained. It has no live action, external runtime,
private configuration, or external-source reference.

The included skill is limited to attached or uploaded flow artifacts and
standard-library analysis. It declares no live API, MCP, server, or credential
action. Microsoft 365 grounding and Work IQ remain host-managed and
user-permission-bounded.

State carryover uses a neutral `.state/` control plane. A state bundle contains
`.state/session_startup_packet.json`, `.state/ledger.jsonl`, SHA-256 file
hashes, and checkpoint metadata. Export, verify, and rehydrate it with the
catalog state-bundle utility; the utility never executes uploaded flow content
or bootstrap scripts:

```sh
python3 ../state_bundle.py export . exported-state.zip --objective "Review flow"
python3 ../state_bundle.py verify exported-state.zip
python3 ../state_bundle.py rehydrate exported-state.zip ./rehydrated-state
```

## Historical app package and new skill package

The declarative-agent app ZIP above is retained as a historical reference.
It is not a direct end-user import artifact. Create or edit the host agent in
Agent Builder, then attach:

- [Standalone `SKILL.md`](../skills/power-automate-d365-flow-expert/SKILL.md)
- [Agent-Scoped skill ZIP](../dist/skills/power-automate-d365-flow-expert.skill.zip)

The standalone skill is a single ZIP entry point with one root `SKILL.md`,
one offline analysis script, and supporting reference material.

For the combined end-user setup, capacity assessment, and Architect handoff
workflow, use the
[M365 Copilot Assessment and Architect Handoff guide](../docs/M365_COPILOT_ASSESSMENT_AND_ARCHITECT_HANDOFF.md).

## Review outcome

The existing Power Automate D365 Expert package is structurally complete for
standalone skill distribution:

- **Standalone skill source:** `../skills/power-automate-d365-flow-expert/SKILL.md`
- **Reproducible skill ZIP:** `../dist/skills/power-automate-d365-flow-expert.skill.zip`
- **Historical app ZIP:** `appPackage/build/power-automate-d365-flow-expert.zip`
- **Host route:** create or edit the host in Agent Builder and attach only the
  standalone ZIP
- **Authority boundary:** no live action, API plugin, MCP server, credential,
  external endpoint, remote call, or archive execution
- **Review status:** source, archive, redaction, and package structure are
  validated locally; tenant import, licensing, administrator approval,
  capability enablement, and live Dataverse feedback remain post-completion
  tenant evidence

## Copy-paste Agent Builder blueprint

Use these values to reconstruct the host agent:

| Field | Value |
|---|---|
| Title | Power Automate D365 Expert |
| Description | Guides Dynamics 365 administrators through solution-aware Power Automate flow configuration and validation. |
| Instructions | Ask the user to attach a solution export, flow ZIP, or WDL JSON. Inspect only the attached flow data, identify triggers, actions, runAfter dependencies, containers, connection references, and environment variables, and produce a plain-English summary plus Mermaid flowchart TD. Never execute archive content, call remote endpoints, assume a live tenant environment, or store private values or credentials. |
| Knowledge | Use only tenant-approved attachments and supplied flow or solution exports. Default to source-only grounding. |
| Work content | Attachments and tenant-approved Cloud files only. |
| Source grounding | Set `behavior_overrides.special_instructions.discourage_model_knowledge=true` and reinforce attached-source-only inspection. |
| Skills | Attach `dist/skills/power-automate-d365-flow-expert.skill.zip`. |
| Capabilities | No live action or MCP declaration. Enable only tenant-hosted capabilities the target host route explicitly exposes. |
| Suggested prompts | Analyze an exported package; Explain the flow; Draw the Mermaid diagram; Review dependencies; Check deployment readiness. |

## Build

```sh
cd custom-m365-copilot-agent/power-automate-d365-flow-expert
python3 tools/build_package.py
python3 tools/validate_package.py appPackage/build/power-automate-d365-flow-expert.zip
python3 tools/resolve_manifest_paths.py appPackage --check
python -m zipfile -t appPackage/build/power-automate-d365-flow-expert.zip
python -m zipfile -t dist/power-automate-d365-flow-expert.skill.zip
```

## Import validation

```sh
./ci/validate.sh
```

The app package and standalone skill ZIP are local structural artifacts, not
proof of Microsoft-hosted validation or tenant approval.

## Reference links

- [Export a solution](https://learn.microsoft.com/en-us/power-automate/export-flow-solution)
- [Automate Dynamics 365 Customer Service workspace tasks](https://learn.microsoft.com/en-us/dynamics365/guidance/resources/cs-pad-automation)
- [SolutionPackager](https://learn.microsoft.com/en-us/power-platform/alm/solution-packager-tool)
- [Workflow Definition Language schema](https://learn.microsoft.com/en-us/azure/logic-apps/workflow-definition-language-schema)
