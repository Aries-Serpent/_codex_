# Enablement Taxonomy

Every capability finding must retain independent dimensions. A single status
cannot replace the complete enablement state.

## Dimensions

| Dimension | Allowed values |
|---|---|
| Entitlement | no_license, per_user_license, copilot_chat_basic, copilot_chat_premium, copilot_studio, payg, readiness_candidate, unknown |
| Tenant policy | enabled, disabled, partially_enabled, admin_action_required, policy_conflict, unknown |
| Assignment | all_users, specific_users_groups, no_users, not_assigned, unknown |
| Availability | generally_available, frontier_preview, rollout_dependent, region_restricted, mobile_restricted, unsupported, unknown |
| Billing | included, paygo_required, spending_policy_required, budget_limit, not_applicable, unknown |
| Knowledge | public, sharepoint_onedrive, teams_outlook_meetings, copilot_connector, cross_tenant_external, permission_blocked, unknown |
| Lifecycle | available, requested, approved, deployed_assigned, blocked, removed, soft_deleted, unknown |

## Outcomes

| Outcome | Meaning |
|---|---|
| `CONFIRMED_ENABLED` | Evidence proves entitlement, tenant policy, assignment, availability, and dependencies for the stated scope. |
| `CONFIRMED_DISABLED` | Evidence proves the capability is disabled or unavailable for the stated scope. |
| `LICENSE_PRESENT_FEATURE_DISABLED` | An entitlement exists, but the feature is explicitly disabled or blocked. |
| `LICENSE_PRESENT_ASSIGNMENT_MISSING` | Entitlement exists, but the user/group assignment is missing or unknown. |
| `ADMIN_ACTION_REQUIRED` | A tenant or service-principal action is required. |
| `BILLING_REQUIRED` | Pay-as-you-go, Copilot Credits, spending policy, or budget authorization is required. |
| `POLICY_BLOCKED` | Policy, DLP, Purview, or administrative controls block use. |
| `ROLLOUT_DEPENDENT` | Availability depends on rollout, region, mobile/location, or Frontier eligibility. |
| `PERMISSION_BLOCKED` | Source, connector, or tenant permission prevents use. |
| `NOT_APPLICABLE` | The capability does not apply to the declared scope. |
| `INSUFFICIENT_EVIDENCE` | Evidence is missing, stale, contradictory, or not sufficiently attributable. |

## Conflict rules

- A disabled policy and an enabled report remain a contradiction.
- A license and missing assignment produce `LICENSE_PRESENT_ASSIGNMENT_MISSING`,
  not `CONFIRMED_ENABLED`.
- Public availability does not prove tenant enablement.
- A package, manifest, or screenshot does not authenticate live tenant state.
- New evidence does not erase old contradictory evidence.
