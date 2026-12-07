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
No source repository, hosted runtime, or external setup is required.

The package is self-contained. It has no live action, external runtime,
private configuration, or source-repository reference.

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
