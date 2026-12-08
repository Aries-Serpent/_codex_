# Tenant Test Catalog

This catalog describes tenant evidence tests. It does not execute them.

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
