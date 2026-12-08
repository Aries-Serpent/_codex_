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
     source cutoff, and requested capabilities.
   - Reject mixed tenant contexts or stale evidence instead of averaging them.

2. **Normalize the capability catalog**
   - One row per capability and scope.
   - Preserve original evidence separately from normalized conclusions.

3. **Assess each dimension**
   - Entitlement
   - Tenant policy
   - User/group assignment
   - Availability
   - Billing
   - Knowledge and permissions
   - Lifecycle

4. **Select an outcome**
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

5. **Preserve contradiction**
   - Never hide a conflicting source.
   - Use `INSUFFICIENT_EVIDENCE` or `ROLLOUT_DEPENDENT` when evidence does not
     support a stronger conclusion.

6. **Identify the next verification**
   - State the exact tenant report, control, screenshot, export, or source
     that could resolve the finding.
   - Separate tenant action from package change.

7. **Prepare Agent Architect handoff**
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

Keep Cowork limits separate from Agent Builder and standalone ZIP limits.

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
