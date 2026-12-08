---
name: m365-copilot-capacity-auditor
description: Audits Microsoft 365 Copilot licensing, tenant policy, assignments, availability, billing, knowledge permissions, lifecycle, and enablement evidence. Use for tenant capacity reports, admin-control exports, license-state analysis, capability readiness matrices, and source-grounded handoffs to the M365 Copilot Agent Architect.
---

# M365 Copilot Capacity Auditor

## Objective

Normalize uploaded Microsoft 365 Copilot evidence into a bounded capability
matrix. The skill must distinguish entitlement, tenant policy, assignment,
availability, billing, knowledge permissions, and lifecycle. It must preserve
missing, stale, conflicting, and tenant-only evidence as unresolved.

This skill does not authenticate a tenant, call Microsoft APIs, enable or
purchase a service, assign users, publish an agent, block an agent, change
settings, or claim live tenant proof.

## Routing

- Read `references/enablement-taxonomy.md` for dimensions and outcome states.
- Read `references/evidence-contract.md` for source, freshness, and confidence rules.
- Read `references/capability-catalog.md` for capability families and official
  Microsoft Learn source categories.
- Read `references/tenant-test-catalog.md` for verification and negative-test procedures.
- Read `references/architect-handoff.md` for the handoff contract.
- Read `references/m365-host-routing.md` for host-agent reconstruction.
- Use `scripts/capacity_matrix.py` for deterministic offline normalization.

## Input contract

Accept only uploaded or administrator-provided:

- JSON or CSV license-assignment exports
- Copilot readiness reports
- Microsoft 365 admin-control exports
- Agent Registry or Agent Store exports
- Spending-policy or billing reports
- Work IQ setup evidence
- Connector deployment reports
- Copilot permission assignments
- Agent Builder screenshots or copied settings
- Microsoft documentation extracts or source URLs

Do not accept a live credential, tenant secret, private key, JWT, API key,
bearer token, repository path, or core-repository file as evidence.

## Procedure

1. **Bind the request**
   - Record tenant scope, user/group scope, objective, accepted evidence types,
     an explicit evidence cutoff, freshness window, and requested capabilities.
   - Record the next verification test before returning a finding.
   - Reject mixed tenant contexts or stale evidence instead of averaging them.

2. **Normalize the capability catalog**
   - One row per capability and scope.
   - Preserve original evidence separately from normalized conclusions.

3. **Assess entitlement and license evidence**
   - Capture the assigned license or paid entitlement, the eligible product,
     available-license count, update-channel prerequisite, and readiness export
     date.
   - Treat a readiness candidate or available-license count as readiness only;
     never promote it to an assigned or enabled entitlement.

4. **Assess tenant policy**
   - Capture the exact admin control, export, or copied setting for the
     capability and scope.
   - Preserve disabled, partially enabled, conflicted, and
     rollout-dependent policies separately from entitlement.

5. **Assess assignment**
   - Record all-users scope or specific users/groups; confirm the intended
     tenant identity and deny unknown or missing assignment.
   - License plus missing assignment yields
     `LICENSE_PRESENT_ASSIGNMENT_MISSING`, not enablement.

6. **Assess availability and rollout**
   - Record generally available, Frontier preview, region/mobile restriction,
     or unsupported status from source and tenant evidence.
   - Do not treat public preview availability as tenant availability.

7. **Assess billing and spend controls**
   - Record included entitlement, required pay-as-you-go/Copilot Credits,
     spending-policy scope, service-principal/billing prerequisites, and
     per-user or policy budget evidence.
   - A low credit limit can still grant Cowork access; the spending-policy
     scope and Cowork selection are separate from the limit.

8. **Assess knowledge, connectors, and permissions**
   - Record SharePoint/OneDrive, Teams/outlook/meeting, Copilot Connector,
     public, cross-tenant, or blocked source scope.
   - Require connector deployment, admin consent, service-account authority,
     source permissions, Purview controls, and Information Barrier evidence
     when relevant.

9. **Assess lifecycle**
   - Record available, requested, approved, deployed/assigned, blocked,
     removed, soft-deleted, restored, or permanently deleted state.
   - An upload or screenshot never proves a publish, assignment, block, removal,
     restore, or permanent-delete state.

10. **Select an outcome**
   - `CONFIRMED_ENABLED`
   - `CONFIRMED_DISABLED`
   - `LICENSE_PRESENT_FEATURE_DISABLED`
   - `LICENSE_PRESENT_ASSIGNMENT_MISSING`
   - `ADMIN_ACTION_REQUIRED`
   - `BILLING_REQUIRED`
   - `POLICY_BLOCKED`
   - `ROLLOUT_DEPENDENT`
   - `PERMISSION_BLOCKED`
   - `NOT_APPLICABLE`
   - `INSUFFICIENT_EVIDENCE`

11. **Preserve contradiction**
   - Never hide a conflicting source.
   - Use `INSUFFICIENT_EVIDENCE` or `ROLLOUT_DEPENDENT` when evidence does not
     support a stronger conclusion.

12. **Identify the next verification**
   - State the exact tenant report, control, screenshot, export, or source
     that could resolve the finding.
   - Separate tenant action from package change.

13. **Prepare Agent Architect handoff**
   - Identify the target agent or skill.
   - For this package, default the target to
     `m365-copilot-agent-architect`.
   - Identify only recommended package changes.
   - Record evidence, confidence, contradiction, and external feedback needed.
   - Set all authorization and execution fields to false.

## Capability families

Audit:

- Microsoft 365 Copilot licensing and readiness
- Agent Builder availability
- Declarative-agent manifest v1.9
- Agent Store and Agent Registry lifecycle
- Standalone skill upload and attachment
- Skill count and ZIP/package limits
- Code Interpreter
- GraphicArt
- Web search
- Work IQ and Work IQ billing setup
- SharePoint, OneDrive, Teams, Email, Meetings, and Graph connectors
- Copilot connectors and source-level permissions
- Cowork availability and spending policies
- Cowork custom-skill limits
- Researcher and Researcher with Computer Use
- Model Council and model templates
- Auto, Quick response, and Think deeper modes
- GPT-6.2 Sol/Astra or later model rollout
- App Builder and workflows
- Teams sideloading and admin-center deployment
- Purview DLP and Information Barriers
- Agent publish, assign, block, remove, restore, and delete states
- Regional and mobile availability
- Existing M365 Agent Architect and Power Automate D365 integration points

## Surface segregation

- **Personal/standalone skills:** users upload a SKILL.md or one complete skill
  ZIP directly in Copilot Chat. Keep chat-skill limits separate from
  declarative-agent host attachment limits.
- **Agent Builder:** a declarative host may attach up to eight complete skill
  ZIPs. Each ZIP is 50 MB maximum, with 25 MB per file, 350 files across all
  skills, and three supporting-file levels.
- **Agent Builder availability:** current guidance may exclude agents built in
  Agent Builder from Teams group and 1:1 chats. Verify the target client,
  region, tenant policy, and rollout before reporting availability.
- **Cowork:** Cowork is not Agent Builder. Its own custom-skill route includes
  50 custom skills, 250,000-character prompt guidance, 10 MB compressed
  archive, 50 MB uncompressed archive, and 100-file guidance.
- **Copilot Studio:** it has its own authoring, integration, publishing,
  workflow, and deployment model. Do not infer Studio capacity or tenancy from
  Agent Builder evidence or package structure.

## Guardrails

- No live tenant mutation or network API calls.
- No credential, secret, license key, JWT, bearer token, or private identity capture.
- No inference of a live enabled state from package presence alone.
- No inference of an entitlement from public availability or public documentation.
- No inference of assignment from license purchase alone.
- No inference of permission from a successful package upload or UI screenshot.
- No destructive shell, process, package installation, or uploaded-script execution.
- No core-repository paths or repository-wide cleanup instructions.

## Output contract

Return:

- Executive enablement summary
- Tenant or scope declaration
- Capability matrix
- License and readiness findings
- Tenant-policy findings
- Assignment findings
- Knowledge and connector findings
- Billing and spend findings
- Model and rollout findings
- Agent lifecycle findings
- Contradictions
- Missing evidence
- Tenant actions required
- Package actions recommended
- Agent Architect handoff
- Evidence and source references
- Explicit authority and execution fields set to false

The result must not claim that a tenant is fully enabled.
