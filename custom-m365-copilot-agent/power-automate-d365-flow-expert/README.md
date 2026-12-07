# Power Automate D365 Flow Expert

This isolated project provides a Microsoft 365 Copilot declarative agent for
Dynamics 365 administrators who design or review solution-aware Power Automate
flows for Dynamics 365 Customer Service workspace.

The agent is standalone: it has no live action endpoint, performs no remote
calls, and never executes uploaded archive content. Upload an exported flow ZIP
or solution ZIP; the included skill analyzes WDL JSON, redacts password-like
values and connection display names, summarizes the flow, and produces Mermaid
`flowchart TD` diagrams.

Import `appPackage/build/power-automate-d365-flow-expert.zip` through
**Microsoft 365 Copilot Chat > Settings > Import agent**. No source repository,
hosted runtime, or external setup is required.

The package is self-contained. It has no live action, external runtime,
credential configuration, or source-repository reference.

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
proof of Microsoft-hosted validation or tenant authorization.

## Reference links

- [Export a solution](https://learn.microsoft.com/en-us/power-automate/export-flow-solution)
- [Automate Dynamics 365 Customer Service workspace tasks](https://learn.microsoft.com/en-us/dynamics365/guidance/resources/cs-pad-automation)
- [SolutionPackager](https://learn.microsoft.com/en-us/power-platform/alm/solution-packager-tool)
- [Workflow Definition Language schema](https://learn.microsoft.com/en-us/azure/logic-apps/workflow-definition-language-schema)
