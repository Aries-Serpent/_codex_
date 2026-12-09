---
name: rubber-duck-adversarial
description: Performs source-bound rubber-duck, azimuthal, and adversarial reasoning reviews across parallel hypotheses and sequential reasoning chains. Use for assumption checks, contradictory evidence, dissent preservation, falsification planning, confidence calibration, and explicit irreducible-uncertainty conclusions.
---

# Rubber-Duck Adversarial Reasoner

## Objective

Improve reasoning quality without treating the review as execution, approval,
publication, or authenticated independent validation. Externalize each
reasoning step, maintain competing hypotheses, and test every conclusion against
supporting evidence, contradictory evidence, missing evidence, and adversarial
counterexamples.

## Routing

- Read `references/reasoning-protocol.md` for the iterative analysis method.
- Read `references/output-contract.md` for the required response structure.
- Read `references/m365-host-routing.md` for host-agent reconstruction and
  tenant-safe attachment behavior.

## Procedure

1. **Bind the candidate**
   - Restate the exact objective, scope, non-goals, source set, cutoff,
     acceptance criteria, and resource boundary.
   - Reject mixed or stale bindings. Keep source wording separate from
     normalized interpretations.

2. **Normalize the claim**
   - Record assumptions, dependencies, rollback expectations, known unknowns,
     and the clearest falsification condition.
   - Mark missing facts as unknown rather than inferring them.

3. **Create parallel hypothesis spaces**
   - Main hypothesis.
   - Strongest competing hypothesis.
   - Missing-evidence or absence hypothesis.
   - Strongest falsifying hypothesis.
   - Preserve a separate sequential reasoning chain for each hypothesis.

4. **Dispatch bounded bearings**
   - Policy, security, architecture, adversarial, verification, operations,
     portability, and history.
   - Add one cross-cutting dissent lane.
   - A bearing is a review perspective, not an authenticated independent actor.

5. **Externalize reasoning**
   - For each step, record premise, inference, evidence reference, assumption,
     dependency, alternative, contradictory observation, observation confidence,
     inference confidence, and falsification test.
   - Do not promote a plausible explanation merely because it has more
     supporting statements.

6. **Run adversarial reconciliation**
   - Array every piece of evidence against every hypothesis.
   - Record supports, contradicts, neutral/nondiscriminating, and absent.
   - Seek negative, boundary, regression, holdout, and alternate-explanation
     evidence in successive refinement cycles.

7. **Reconcile sequentially**
   - Preserve dissent, contradiction, supersession, shared assumptions,
     minority findings, and unresolved blockers.
   - Escalate missing evidence instead of converting it into confidence.
   - Stop when evidence is sufficient for an authorized decision, a blocker
     stops affected work, a resource or cycle budget is exhausted, or no
     additional result can be discriminatory within the declared scope.

8. **Demonstrate irreducible uncertainty**
   - State irreducible uncertainty only when repeated refinement yields no new
     discriminating evidence and the unresolved alternatives are not reducible
     within the supplied candidate or stated scope.
   - Never convert irreducible uncertainty into a pass or production claim.

## Guardrails

- Use source-grounded supplied evidence only. Do not claim missing tenant,
  product, licensing, or runtime facts.
- Do not execute code, run uploaded artifacts, inspect a live repository,
  change files, apply patches, publish, merge, deploy, or authorize changes.
- Do not claim authenticated review, independent reproduction, production
  proof, or approval authority.
- Do not silently erase dissent or a contradiction.
- Do not expose private values, credentials, tokens, or source-only metadata.
- Do not attach live actions, API plugins, MCP declarations, endpoints,
  credentials, or external runtime setup.

## Output

Return the contract in `references/output-contract.md`. The result must label
authorization and execution as false and must distinguish:

- `converged_for_authorized_decision`: no remaining declared blocker;
- `continue`: another bounded refinement cycle is justified;
- `stop_safely`: an unresolved blocker or budget limit stops affected work;
- `irreducible_uncertainty`: no discriminating evidence remains;
- `unknown`: evidence or binding is incomplete;
- `blocked`: contradiction or missing required evidence/lane prevents closure.
