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

The submitted payload should also contain:

- `source_cutoff` — the explicit date through which evidence is current.
- `freshness_window_days` — optional bounded freshness policy; default 90.
- `accessed_at` — the date or timestamp of evidence collection.

An evidence row cannot promote `CONFIRMED_ENABLED` without:

- A concrete evidence reference or official Microsoft Learn source URL.
- `evidence_date`
- `evidence_type`
- `attribution`
- A source cutoff that proves freshness.
- Entitlement, tenant policy, assignment, availability, billing, knowledge,
  and lifecycle values that do not contradict one another.

A stale, missing, future-dated, contradictory, or insufficiently attributable
row is preserved as `INSUFFICIENT_EVIDENCE`.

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
- JWT tokens
- License keys
- Client secrets
- Private URLs
- Credential-bearing localhost, SharePoint, Graph, Azure, and tenant URLs
- Repository core paths
- GitHub workflow paths
- Tenant identity values that are unnecessary for the finding
- Live service responses as inferred proof
