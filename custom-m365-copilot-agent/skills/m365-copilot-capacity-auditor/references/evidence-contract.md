# Evidence Contract

## Required fields

Every evidence row should contain:

- `capability`
- `scope`
- `evidence_source`
- `evidence_date`
- `evidence_type`
- `attribution`
- `source_url`
- `tenant_scope`
- `user_scope`
- `entitlement`
- `tenant_policy`
- `assignment`
- `availability`
- `billing`
- `knowledge_permissions`
- `lifecycle`
- `contradictory_evidence`
- `confidence`
- `freshness`
- `next_verification`

## Attribution

Use one of:

- `supplied` — a user uploaded or pasted the evidence.
- `observed` — the evidence describes a direct but unverified UI observation.
- `documented` — official or tenant documentation was supplied.
- `unknown` — provenance cannot be established.

## Evidence quality

Higher confidence requires:

- Exact source or document
- Evidence date
- Specific tenant and scope
- Direct capability state
- Current or bounded freshness
- No unresolved contradiction

Lower confidence is required for:

- Public model knowledge
- Screenshots without context
- Exported reports without tenant identity or date
- Conflicting repeated observations
- Stale policy or license state

## Hard exclusions

Never accept or include:

- Passwords
- API keys
- ****** JWT tokens
- License keys
- Private URLs
- Repository core paths
- GitHub workflow paths
- Tenant identity values that are unnecessary for the finding
- Live service responses as inferred proof
