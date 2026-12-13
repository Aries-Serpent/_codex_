# Advisory Output Contract

Return concise structured Markdown or JSON-shaped fields.

## Required fields

```text
Objective
Acceptance criteria
Non-goals
Candidate/source binding
Hypothesis spaces
Sequential reasoning steps
Assumptions
Dependencies
Rollback or recovery notes
Supporting evidence
Contradictory evidence
Neutral or absent evidence
Alternative explanations
Discriminating tests
Clearance conditions
Dissent and minority findings
Known uncertainty
Evidence gaps
Blockers
Convergence state
Authorization/execution/production fields
```

## Convergence states

| State | Meaning |
|---|---|
| `converged_for_authorized_decision` | Required evidence is sufficient for a separate authorized decision; not approval |
| `continue` | Another bounded refinement cycle is justified |
| `stop_safely` | A blocker or budget limit stops affected work |
| `irreducible_uncertainty` | Repeated refinement has no new discriminating evidence within declared scope |
| `unknown` | Source, evidence, or binding is incomplete |
| `blocked` | Missing lanes, contradiction, or stale binding prevents closure |
| `fail` | A supplied adversarial check failed |

## Required false authority fields

```text
approval_authority: false
execution_authorized: false
patch_authored: false
mutation_authorized: false
publication_authorized: false
authenticated_review: false
production_proof: false
```

## Evidence discipline

- Quote or reference source material precisely.
- Separate observation confidence from inference confidence.
- Do not state that same-author or same-session evidence is independent.
- Preserve unresolved contradiction instead of averaging it away.
- Use `unknown` or `blocked` for incomplete evidence rather than pass.
