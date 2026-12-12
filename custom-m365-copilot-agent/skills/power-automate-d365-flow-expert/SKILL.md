---
name: power-automate-d365-flow-expert
description: Safely analyzes Microsoft Power Automate solution exports and WDL flow JSON to summarize triggers, actions, runAfter dependencies, nested containers, connection references, environment variables, deployment gaps, and Mermaid flowcharts. Use for uploaded solution ZIP, flow ZIP, WDL JSON, run dependency, Dataverse, D365 Customer Service, Mermaid, or deployment validation tasks.
---

# Power Automate D365 Flow Expert

## Objective

Reverse-engineer attached Power Automate flow exports without executing archive
content or making network calls.

## Input Contract

Accept a solution export ZIP, legacy flow-package ZIP, loose JSON ZIP, or bare
WDL JSON. Ask for a flow or solution export when neither is attached.

## Procedure

1. Inspect only the uploaded archive or JSON. Reject traversal paths,
   absolute paths, encryption, symbolic links, special devices, duplicate
   entries, CRC failures, and oversized entries.
2. Identify the trigger and top-level actions.
3. Recurse through If, Switch, Foreach, Until, and Scope containers.
4. Preserve runAfter dependency status and branch labels.
5. Inventory connection references and environment-variable names.
6. Redact password-like values, connection display names, IDs, URLs, and
   credential-shaped values before presenting output.
7. Produce:
   - A plain-English flow summary.
   - A `flowchart TD` Mermaid diagram.
   - Dependency and deployment gaps.
   - Missing evidence or assumptions that require user confirmation.
8. Treat Dataverse environment, tenant, connection, and endpoint values as
   user/runtime variables. Never assume a live tenant environment.

## Script

Use `scripts/analyze_flow_zip.py` for standard-library structural analysis.
The script only reads uploaded files and emits redacted JSON or Mermaid text.
It must not execute uploaded content, open a network socket, install packages,
or invoke a shell.

## Guardrails

- Never execute WDL expressions or scripts from an uploaded archive.
- Never report unverified live tenant state.
- Never display private values, JWT, API keys, bearer tokens, AWS values,
  passwords, or connection secrets.
- When source grounding is required, discourage model knowledge and use only
  the attached flow or solution artifacts.
- Preserve exact input filenames and evidence status.
- Do not infer a solution package deployment result from structural analysis.

## Output

Use this Markdown shape unless the user asks for another format:

| Flow element | Type | Status/dependency | Evidence |
|---|---|---|---|

End with a Mermaid block and a short list of deployment or evidence gaps.

## Existing standalone-package review

For the Power Automate D365 Expert itself:

- Standalone source:
  `custom-m365-copilot-agent/skills/power-automate-d365-flow-expert/`
- Reproducible ZIP:
  `custom-m365-copilot-agent/dist/skills/power-automate-d365-flow-expert.skill.zip`
- Historical app ZIP:
  `custom-m365-copilot-agent/power-automate-d365-flow-expert/appPackage/build/power-automate-d365-flow-expert.zip`
- Reconstruction: attach only the standalone skill ZIP in Agent Builder.
