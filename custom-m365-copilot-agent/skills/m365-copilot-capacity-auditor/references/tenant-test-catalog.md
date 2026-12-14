# Tenant Test Catalog

This catalog describes tenant evidence tests. It does not execute them.
Every test requires an evidence cutoff, source attribution, tenant scope,
user/group scope, export date, and a next verification action.

| Taxonomy case | Tenant evidence to collect | Failure/negative result |
|---|---|---|
| No evidence | No uploaded export or source evidence | `INSUFFICIENT_EVIDENCE` |
| Partial evidence | One or two enablement dimensions only | `INSUFFICIENT_EVIDENCE` |
| Conflicting evidence | Enabled and disabled reports | Preserve contradiction; never merge to enabled |
| Stale evidence | Missing date or cutoff; old report | `INSUFFICIENT_EVIDENCE` |
| License present/feature disabled | License export plus explicit feature policy | `LICENSE_PRESENT_FEATURE_DISABLED` |
| License present/assignment missing | License export plus no assigned users/groups | `LICENSE_PRESENT_ASSIGNMENT_MISSING` |
| Admin action required | Registry, service-principal, or approval state | `ADMIN_ACTION_REQUIRED` |
| Billing required | PAYG, Copilot Credits, budget, or Cowork billing policy | `BILLING_REQUIRED` |
| Policy blocked | Disabled tenant policy or DLP/IB block | `POLICY_BLOCKED` |
| Rollout dependent | Frontier, region, mobile, or future model evidence | `ROLLOUT_DEPENDENT` |
| Source permission blocked | Connector or source permission denies grounding | `PERMISSION_BLOCKED` |
| Cowork spending policy | Policy scope, Cowork service selection, and limits | Billing or access finding |
| Work IQ prerequisites | Usage billing, billing-plan user, and service principal | `ADMIN_ACTION_REQUIRED` or `BILLING_REQUIRED` |
| Agent Builder availability | Availability export, location/mobile policy, and Teams group/1:1 route | `ROLLOUT_DEPENDENT` or policy outcome |
| Code Interpreter | Tenant enablement plus sandbox and artifact evidence | `CONFIRMED_ENABLED` only with positive tenant proof |
| Connector deployment | AI admin, service account, consent, deployment, and sources | `PERMISSION_BLOCKED` or insufficient |
| Purview/IB uncertainty | DLP policy, sensitivity labels, and barrier evidence | `POLICY_BLOCKED` or insufficient |
| Unknown model | Official rollout only or tenant model settings; no fixed ID | `ROLLOUT_DEPENDENT` |
| Handoff completeness | Evidence, conflict, confidence, next test, no execution fields | Ready for advisory handoff |
| Secret or core-path rejection | Payload contains credentials, private URLs, `.github`, `.codex`, `.git`, or repository paths | Reject the payload |
| ZIP drift or CRC | Rebuild and CRC the standalone skill ZIP | Reject drift or archive CRC failure |

## Licensing and readiness

Test whether:

- Copilot license assignments are present.
- The readiness report is fresh.
- Update-channel and usage prerequisites are met.
- A readiness candidate is not converted into a confirmed license.

## Agent Builder

Test whether:

- Agent Builder is available to the scoped user/group.
- Agent Builder is enabled, disabled, or unavailable by location/mobile policy.
- The tenant web-search policy conflicts with Knowledge web toggles.
- Agents can be used in the supported Copilot surfaces.
- Agents built in Agent Builder are not inferred usable in Teams group or 1:1 chats.

## Agent Registry

Test whether:

- The agent is available, requested, approved, blocked, removed, or soft deleted.
- Assignment scope includes all users or specific users/groups.
- Owner and review state are known.

## Skills

Test whether:

- Standalone skill upload is permitted.
- One complete ZIP can be attached.
- Skill count, size, file count, and depth comply.
- `SKILL.md` front matter and triggers are valid.
- Existing app ZIP packages are not mistaken for standalone skill ZIPs.

## Code Interpreter

Test whether:

- The capability is enabled for the tenant and scoped agent.
- The sandbox is available.
- Network/package assumptions match host policy.
- Generated downloadable artifacts are allowed.

## Work IQ

Test whether:

- Billing and spending policy are configured.
- The Work IQ service principal exists.
- Required tenant consent is present.
- User scopes and source permissions are known.

## Cowork

Test whether:

- A spending policy selects Cowork.
- The user or group is in the policy scope.
- The billing limit is set.
- Cowork custom-skill and prompt limits apply to the target route.

## Connectors

Test whether:

- The AI administrator and service account are authorized.
- Connector deployment is complete.
- Source permissions respect the signed-in user.
- Admin consent and Graph permissions are active.

## Purview

Test whether:

- DLP policies cover Copilot prompts and outputs.
- Labeled files are excluded or allowed according to policy.
- Information Barrier behavior is known.
- Audit and retention evidence is available.
