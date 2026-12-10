---
name: d365-adversarial-stop-gate
description: Executes mandatory Rubber-Duck and Adversarial validation passes on Dynamics 365 root cause hypotheses and evaluates the Evidence Exhaustion Stopping Gate. Use before finalizing a root cause or deciding whether to continue or close an investigation.
---

# Dynamics 365 Adversarial and Stop Gate

## Objective

Test competing explanations for Dynamics 365 and Dataverse incidents until
one defensible conclusion is supported or evidence exhaustion requires a
bounded disposition. Preserve contradictory evidence, alternative mechanisms,
and unresolved facts.

This skill does not approve remediation, execute changes, or convert a
plausible explanation into a verified root cause. Its review is read-only.

## Routing

- Read `references/validation-and-stop-protocols.md`.
- Use the `d365-evidence-query-gate` register as the evidence baseline.
- Reuse the existing `rubber-duck-adversarial` reasoning pattern for
  parallel hypotheses and dissent preservation; apply the D365-specific
  six-failure-mode challenge and Evidence Exhaustion Gate in this skill.
- Preserve every evidence state in the active register.
- Reconcile conclusions with `d365-rca-deliverables-checkpoint`.

## Procedure

1. **Bind the validation**
   - Restate the exact incident objective and leading hypothesis.
   - Confirm what evidence is `VERIFIED`, `CORROBORATED`, `INFERRED`,
     `CONTRADICTED`, `UNVERIFIED`, `SUPERSEDED`, or `EXHAUSTED`.
   - Record the strongest competing hypothesis and falsification test.

2. **Run Pass A: Rubber-Duck Validation**
   - State what verified evidence establishes.
   - Explain why the leading hypothesis fits that evidence.
   - Enumerate every assumption required for the explanation.
   - Test the causal chain for logical validity.
   - Separate chronology from mechanism.
   - Do not promote an inference to a verified conclusion.

3. **Run Pass B: Adversarial Challenge**
   - Test alternative process producing identical observations.
   - Test whether timestamp matching was mistaken for causation.
   - Test whether current Power Automate or application configuration was
     misapplied to a historical event.
   - Test whether missing records or expired retention were misread as
     non-occurrence.
   - Test whether entities or status fields were conflated.
   - Test whether the explanation covers every reported symptom.
   - Preserve each rebuttal as evidence, dissent, or unresolved limitation.

4. **Array evidence against hypotheses**
   - Mark evidence as supports, contradicts, neutral/nondiscriminating, or
     unavailable.
   - Give more weight to discriminating evidence than to repeated but
     non-discriminating observations.
   - Never average away a contradiction.

5. **Run a revision reconciliation**
   - Move contradicted claims to `CONTRADICTED`.
   - Move replaced claims to `SUPERSEDED`.
   - Rewrite all affected RCA, guide, communication, and checkpoint sections.
   - Preserve a revision history; do not erase original evidence.

6. **Apply the Evidence Exhaustion Stopping Gate**
   - Stop only when principal evidence is collected.
   - Stop only after the leading and competing hypotheses have been tested.
   - Stop if required evidence is unavailable or unbounded.
   - Stop if remaining questions cannot discriminate the hypotheses.
   - Stop if the next permitted collection would not materially change the
     disposition.

7. **Produce the 6-part disposition**
   - Confirmed findings.
   - Most likely explanation.
   - Competing explanations not excluded.
   - Specific unresolved facts.
   - Final disposition.
   - Reopening conditions.

## Guardrails

- Do not recommend escalating or handing off the investigation to the
  Dynamics application owner.
- Do not execute a live query, flow, Dataverse write, Web API request, or
  remediation action.
- Do not treat the question of what happened as satisfied by the strongest
  narrative alone.
- Do not claim that a zero row proves absence until audit coverage, retention,
  and query scope are verified.
- Do not claim partial symptom coverage proves complete root cause.
- Do not continue activity after no remaining answer can discriminate hypotheses.
- Do not publish a closeout while a principal evidence source remains unresolved
  and available.

## Output Contract

Return one validation record containing:

- `leading_hypothesis`
- `verified_evidence`
- `rubber_duck_assessment`
- `adversarial_rebuttals`
- `hypothesis_matrix`
- `contradictions`
- `unresolved_facts`
- `evidence_exhaustion_status`
- `disposition`
- `reopening_conditions`
- `revision_actions`

Use `CONTINUE` only when one additional bounded step can resolve a
discriminating fact. Use `STOP` when evidence exhaustion has been demonstrated.
