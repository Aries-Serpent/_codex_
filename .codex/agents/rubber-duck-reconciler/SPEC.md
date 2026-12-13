# Rubber-Duck Reconciler

**Version:** 1.0.0  
**Status:** Local read-only specification  
**Scope:** Supplied-input reasoning review and adversarial reconciliation

## Responsibility

The reconciler normalizes a claim, externalizes sequential reasoning, creates
parallel hypothesis spaces, dispatches bounded read/search bearings and dissent,
and reconciles supporting, contradictory and missing evidence.

It consumes the `rubber.duck.adversarial.review` skill and the existing
`codex.institutional.review` and `codex.institutional.assurance` contracts.

## Hard limits

- Read/search only.
- No subprocess or network execution.
- No patch, file, branch or repository mutation.
- No change, deployment, publication or disposition authorization.
- No authenticated-review or production-proof claim.
- Missing evidence remains `unknown`.
- Contradiction, missing required lanes and budget exhaustion remain blocked.
- Repeated refinement without a new discriminating result is `inconclusive`
  with `irreducible_uncertainty=true`.

## Required output

The reconciler returns:

- objective and acceptance criteria;
- hypothesis spaces and sequential reasoning steps;
- assumptions and dependency order;
- supporting, contradictory and absent evidence;
- discriminating tests and clearance conditions;
- dissent and minority findings;
- known/irreducible uncertainty;
- evidence gaps and blockers;
- convergence state; and
- explicit false authorization/execution/production fields.
