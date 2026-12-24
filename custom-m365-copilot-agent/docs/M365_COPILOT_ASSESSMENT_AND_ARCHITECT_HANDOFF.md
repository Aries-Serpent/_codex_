# M365 Copilot Assessment and Architect Handoff

This guide explains how to set up the M365 Copilot Agent Architect and M365
Capacity Auditor as separate Agent Builder host agents, assess a target M365
Copilot environment from uploaded evidence, and hand bounded findings back to
the Architect for continuous package refinement.

It is an end-user operating guide, not a tenant activation, licensing, or
administration procedure. Structural package success does not prove that a
tenant, license, policy, billing control, model, or capability is enabled.

## 1. Start with the current catalog

### Historical declarative-app agents

| Agent | Purpose | Historical app ZIP |
|---|---|---|
| M365 Copilot Agent Architect | Designs, validates, and reconstructs M365 declarative agents and standalone skills | `m365-copilot-agent-architect/appPackage/build/m365-copilot-agent-architect.zip` |
| Power Automate D365 Expert | Reviews solution-aware Power Automate flows and produces bounded analysis/Mermaid output | `power-automate-d365-flow-expert/appPackage/build/power-automate-d365-flow-expert.zip` |

Historical app ZIPs remain reference and reconstruction artifacts. Do not
present them as personal Chat imports or as general end-user `.zip` installs.

### Standalone uploadable skills

| Skill | Standalone source | Agent-Scoped ZIP |
|---|---|---|
| M365 Copilot Agent Architect | `../skills/m365-copilot-agent-architect/SKILL.md` | `../dist/skills/m365-copilot-agent-architect.skill.zip` |
| M365 Copilot Capacity Auditor | `../skills/m365-copilot-capacity-auditor/SKILL.md` | `../dist/skills/m365-copilot-capacity-auditor.skill.zip` |
| Power Automate D365 Expert | `../skills/power-automate-d365-flow-expert/SKILL.md` | `../dist/skills/power-automate-d365-flow-expert.skill.zip` |
| Rubber-Duck Adversarial | `../skills/rubber-duck-adversarial/SKILL.md` | `../dist/skills/rubber-duck-adversarial.skill.zip` |
| EASM Authority Resolver | `../skills/easm-authority-resolver/SKILL.md` | `../dist/skills/easm-authority-resolver.skill.zip` |
| EASM Context Compiler | `../skills/easm-context-compiler/SKILL.md` | `../dist/skills/easm-context-compiler.skill.zip` |
| EASM Evaluation Harness | `../skills/easm-evaluation-harness/SKILL.md` | `../dist/skills/easm-evaluation-harness.skill.zip` |
| EASM Validator | `../skills/easm-validator/SKILL.md` | `../dist/skills/easm-validator.skill.zip` |

Each uploadable workflow appears once in this inventory.

## 2. Prerequisites and boundaries

Before setup, confirm:

- A target Microsoft 365 Copilot route is available to the signed-in user.
- Tenant policy permits Agent Builder, standalone skill upload, or host skill
  attachment through the approved route.
- Knowledge sources and attachments have the required Microsoft Entra
  permission and tenant data-protection approval.
- Personal Chat skill, Agent Builder, Cowork, and Copilot Studio routes are
  being used for the correct host mechanism.
- The target tenant, licensing, policy, assignment, billing, and rollout
  evidence will be supplied separately; do not infer it from public docs.

Do not upload credentials, private keys, bearer tokens, license keys,
tenant-internal URLs, or repository/core paths. Do not ask the agent to
purchase licenses, assign users, publish agents, block/remove agents, change
tenant settings, call live APIs, execute uploaded scripts, or deploy packages.
No live mutation is permitted in this structural workflow.

## 3. Set up the M365 Copilot Agent Architect host

Use this host to design, package, or improve M365 Copilot agent/skill artifacts.

### Copy-paste host fields

| Field | Value |
|---|---|
| Title | M365 Copilot Agent Architect |
| Description | Clarifies requirements and produces deployable M365 Copilot agent and skill packages. |
| Instructions | Clarify audience, outcome, accepted inputs, deliverables, approval boundary, tenant data scope, and acceptance criteria. Reconstruct the host in Agent Builder and attach repeatable workflows as separate root-`SKILL.md` ZIP uploads. Never present a historical app ZIP as a personal Chat import or declare live actions, API plugins, MCP servers, credentials, private endpoints, or external dependencies. |
| Knowledge | Tenant-approved SharePoint/OneDrive, Teams/meeting, public URL, or attached source scope only. |
| Work content | Attachments and approved Cloud files only. |
| Source grounding | Set `behavior_overrides.special_instructions.discourage_model_knowledge=true` for source-critical work and reinforce source-only instructions. |
| Skills | Attach `dist/skills/m365-copilot-agent-architect.skill.zip`. |
| Capabilities | No live action or MCP declaration. |
| Model mode | Use host-visible `Auto`, `Quick response`, or `Think deeper`; never pin a model ID unless independently verified by the host. |
| Suggested prompts | Use no more than six: design an agent; review a manifest; create skills; validate a package; review the Capacity Auditor matrix; propose replacement files. |

In Agent Builder:

1. Open **Agents > New agent**.
2. Choose **Describe** or **Skip to configure**.
3. Enter the title, description, instructions, knowledge, Work content,
   capabilities, model mode, and suggested prompts above.
4. Under **Configure > Skills > Add > Upload**, attach only
   `m365-copilot-agent-architect.skill.zip`.
5. Test in **Try it** or **Preview**.
6. Publish or share only through a tenant-approved route.

## 4. Set up the M365 Capacity Auditor host

Use this host to turn uploaded evidence into a bounded capability matrix and
an advisory handoff. It is not a live tenant query tool.

### Copy-paste host fields

| Field | Value |
|---|---|
| Title | M365 Capacity Auditor |
| Description | Audits uploaded M365 Copilot licensing, policy, assignment, availability, billing, knowledge, lifecycle, and enablement evidence. |
| Instructions | Accept only uploaded or administrator-provided exports, reports, screenshots, copied settings, and official-source extracts. Enforce entitlement, tenant policy, assignment, availability, billing, knowledge/permissions, and lifecycle dimensions. Preserve missing, stale, conflicting, rollout-dependent, and tenant-only evidence as insufficient or unresolved. Never mutate, purchase, assign, publish, block, remove, deploy, or call live APIs. Require an explicit evidence cutoff and next verification test, then prepare an advisory Agent Architect handoff. |
| Knowledge | Uploaded exports, approved reports, screenshots, copied settings, and official-source extracts only. |
| Work content | Attachments and approved Cloud files only. |
| Source grounding | Set `behavior_overrides.special_instructions.discourage_model_knowledge=true` and require source, date, attribution, cutoff, contradictions, and confidence. |
| Skills | Attach `dist/skills/m365-copilot-capacity-auditor.skill.zip`. |
| Capabilities | No live action or MCP declaration. Enable Code Interpreter only if the tenant explicitly provides and authorizes it. |
| Model mode | Use host-visible `Auto`, `Quick response`, or `Think deeper`; never pin a model ID. |
| Suggested prompts | Audit license/readiness evidence; identify enabled and disabled capabilities; audit Agent Builder and skill limits; audit Work IQ; audit Cowork spending-policy access; prepare an Agent Architect handoff. |

In Agent Builder:

1. Create or edit a separate host agent.
2. Enter the copy-paste fields above.
3. Under **Configure > Skills > Add > Upload**, attach only
   `m365-copilot-capacity-auditor.skill.zip`.
4. Attach tenant exports or reports approved for the assessment.
5. Enter the evidence cutoff and scope in the request.
6. Ask for JSON, Markdown, and a bounded Agent Architect handoff.

## 5. Prepare evidence

Accepted evidence sources include:

- Microsoft 365 Copilot readiness or license-assignment exports
- Microsoft 365 admin-control exports or copied settings
- Agent Registry/Agent Store exports
- Spending-policy or billing reports
- Work IQ setup evidence
- Copilot Connector deployment and consent reports
- Agent Builder, Agent Store, Purview, or DLP screenshots
- Official Microsoft Learn extracts or source URLs

Do not attach private URLs, credentials, secrets, repository paths, or
source-control metadata. A missing tenant identity or tenant scope should cause
the finding to remain unresolved.

Record all of the following for each capability:

| Dimension | Required evidence |
|---|---|
| Entitlement | Assigned license, eligible product, readiness or available-license count |
| Tenant policy | Exact admin control/export and scoped setting |
| Assignment | All users or specific users/groups |
| Availability | Generally available, preview, rollout/region/mobile restriction, or unsupported |
| Billing | Included, PAYG/Copilot Credits, spending policy, budget, or not applicable |
| Knowledge/permissions | Public, SharePoint/OneDrive, Teams/Outlook/Meetings, connector, cross-tenant, or blocked |
| Lifecycle | Available, requested, approved, deployed/assigned, blocked, removed, soft-deleted, restored, or permanently deleted |
| Provenance | Evidence date, evidence type, source/attribution, contradictions, confidence, cutoff |

## 6. Run the offline capacity matrix

From the M365 catalog root:

```sh
cd custom-m365-copilot-agent

python3 skills/m365-copilot-capacity-auditor/scripts/capacity_matrix.py evidence.json --json
python3 skills/m365-copilot-capacity-auditor/scripts/capacity_matrix.py evidence.csv --json
python3 skills/m365-copilot-capacity-auditor/scripts/capacity_matrix.py evidence.json
```

A minimal JSON payload is:

```json
{
  "objective": "Audit Agent Builder evidence",
  "tenant_scope": "example-tenant",
  "user_scope": "example-security-group",
  "source_cutoff": "2026-12-09",
  "freshness_window_days": 90,
  "accessed_at": "2026-12-09",
  "capabilities": [
    {
      "capability": "Agent Builder",
      "scope": "example-security-group",
      "tenant_scope": "example-tenant",
      "user_scope": "example-security-group",
      "entitlement": "per_user_license",
      "tenant_policy": "enabled",
      "assignment": "specific_users_groups",
      "availability": "generally_available",
      "billing": "included",
      "knowledge_permissions": "public",
      "lifecycle": "deployed_assigned",
      "evidence_source": "uploaded-admin-export",
      "evidence_date": "2026-12-09",
      "evidence_type": "admin_control_export",
      "attribution": "supplied",
      "freshness": "fresh",
      "confidence": 0.9,
      "evidence_refs": ["evidence:agent-builder-admin-export"],
      "next_verification": "Capture the target-user Preview and registry result"
    }
  ]
}
```

The script rejects secret-shaped values, private URLs, core-repository paths,
unsupported source hosts, future-dated evidence, and stale/contradictory evidence
promotion. It emits only documented outcome labels.

The most important outcome labels are:

- `CONFIRMED_ENABLED`: every required dimension and freshness/provenance gate is satisfied.
- `CONFIRMED_DISABLED`: the evidence proves disabled or unavailable for scope.
- `LICENSE_PRESENT_FEATURE_DISABLED`: entitlement exists but the feature is explicitly disabled.
- `LICENSE_PRESENT_ASSIGNMENT_MISSING`: entitlement exists but assignment is missing.
- `ADMIN_ACTION_REQUIRED`: tenant/service-principal/admin action is required.
- `BILLING_REQUIRED`: PAYG/Copilot Credits/spending-policy/budget action is required.
- `POLICY_BLOCKED`: policy, DLP, Purview, or admin controls block use.
- `ROLLOUT_DEPENDENT`: availability depends on region, rollout, preview, or host support.
- `PERMISSION_BLOCKED`: source/connector/tenant permission prevents use.
- `INSUFFICIENT_EVIDENCE`: evidence is missing, stale, contradictory, mixed-scope,
  unsupported, or insufficiently attributable.

Do not convert a readiness candidate or available-license count into a confirmed
assigned or enabled entitlement.

## 7. Share the assessment with Agent Architect

Send the following package to the M365 Copilot Agent Architect host:

- The JSON or Markdown capacity matrix
- The source/provenance register
- Contradictory evidence and missing evidence
- Tenant actions required
- Proposed package changes
- Evidence references and confidence
- Test plan and unresolved external feedback

The handoff should use the existing advisory contract:

```json
{
  "target_agent_or_skill": "m365-copilot-agent-architect",
  "objective": "",
  "current_state": "insufficient-or-tenant-dependent",
  "tenant_scope": "",
  "user_scope": "",
  "evidence_cutoff": "",
  "confirmed_enablement": [],
  "confirmed_disabled": [],
  "insufficient_evidence": [],
  "missing_evidence": [],
  "tenant_action_required": [],
  "evidence_refs": [],
  "source_urls": [],
  "next_verification_tests": [],
  "accessed_at": "",
  "recommended_package_change": "",
  "package_paths": [],
  "package_actions": [],
  "test_plan": [],
  "confidence": "unknown",
  "contradictions": [],
  "tenant_owner": "",
  "external_feedback_needed": true,
  "approval_authority": false,
  "live_mutation": false,
  "deployment_authorized": false,
  "production_proof": false
}
```

Ask the Architect to return proposed replacement or additional files, not live
tenant changes. Package proposals may include:

- Host instructions or knowledge scope
- Manifest behavior overrides
- Suggested prompts
- Skill routing or reference updates
- README/source-register corrections
- Package tests
- Rebuilt skill or app ZIPs

Actual tenant changes, publishing, deployment, approvals, and live enablement
remain a separate authorized operation.

## 8. Continuous refinement loop

1. Upload new evidence or a tenant follow-up export.
2. Re-run the Capacity Auditor with a current evidence cutoff.
3. Preserve old contradictory evidence instead of overwriting it.
4. Send the bounded matrix and handoff to Agent Architect.
5. Review proposed files and classify them as package, tenant-action, or external-feedback.
6. Send only converged package corrections through the M365 maintainer boundary:
   `custom-m365-copilot-agent/**`.
7. Rebuild only material skill or app artifacts.
8. Run source/frontmatter tests, JSON/archive/ZIP/CRC tests, state-bundle tests,
   secret/boundary tests, and the M365 validator.
9. Preserve historical app ZIPs unless current evidence proves specific drift.

## 9. Surface and limit segregation

| Surface | Route and limit |
|---|---|
| Personal/standalone Chat skill | Upload a root `SKILL.md` or one complete skill ZIP directly in Agents & Skills; use its personal skill route and limits. |
| Agent Builder host skill | Attach up to eight complete skill ZIPs; 50 MB per ZIP, 25 MB per file, 350 files across all skills, three supporting levels. |
| Cowork | Use its separate 50 custom skills, 250,000-character prompt, 10 MB compressed/50 MB uncompressed/100-file archive limits and spending-policy access. |
| Copilot Studio | Use its own authoring, workflow, integration, publishing, and deployment model. Do not infer Studio capacity from Agent Builder. |
| Historical app ZIP | Use as reference architecture or approved organization distribution only; do not present as a general personal Chat import. |

Live tenant licensing, policy, assignment, billing, consent, rollout, and
approval evidence remain outside this repository. Hosted activation and tenant
proof are not inferred from this structural workflow.

Track uploaded tenant evidence and unresolved verification items in a separate
external tenant-evidence follow-up. Do not mix that live-tenant state into this
package or into structural validation claims.

## 10. Review links

- [Catalog overview](../README.md)
- [M365 Copilot Agent Architect host](../m365-copilot-agent-architect/README.md)
- [Power Automate D365 Expert host](../power-automate-d365-flow-expert/README.md)
- [Capacity Auditor SKILL.md](../skills/m365-copilot-capacity-auditor/SKILL.md)
- [Capacity host routing](../skills/m365-copilot-capacity-auditor/references/m365-host-routing.md)
- [Architect handoff contract](../skills/m365-copilot-capacity-auditor/references/architect-handoff.md)
- [Evidence contract](../skills/m365-copilot-capacity-auditor/references/evidence-contract.md)
- [Official-source register](../skills/m365-copilot-capacity-auditor/references/capability-catalog.md)
