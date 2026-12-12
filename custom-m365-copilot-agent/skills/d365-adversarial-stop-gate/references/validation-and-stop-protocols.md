# Dynamics 365 Validation and Stopping Protocols

## Pass A: Rubber-Duck Validation

For the leading hypothesis, write:

1. **Verified evidence**
   - Use only supplied claims in `VERIFIED` state.
   - Include source references and timestamp limitations.

2. **Hypothesis fit**
   - Explain which observations support the mechanism.
   - Explain how chronological order is consistent.
   - State every required platform behavior.

3. **Required assumptions**
   - List facts not established by evidence.
   - Mark each assumption `INFERRED` or `UNVERIFIED`.
   - Identify the smallest evidence that would falsify it.

4. **Logical validity**
   - Separate direct evidence from inferred mechanism.
   - Confirm that every step of the causal chain has a source.
   - Test whether the conclusion depends on a hidden default or missing export.

5. **Confidence assessment**
   - Report a bounded qualitative or numeric confidence.
   - Never present the strongest hypothesis as verified root cause without
     direct supporting evidence and contradiction review.

## Pass B: Adversarial Challenge

Challenge the leading hypothesis under six mandatory headings.

### 1. Alternative Process

Ask whether a separate Dynamics, Power Automate, integration, manual, or
scheduled process could produce the identical evidence. Identify one
observation that would discriminate it.

### 2. Timestamp Mistaken for Causation

Ask whether the timestamp records creation, modification, downstream
execution, audit capture, or export generation. A matching time is not by
itself proof of causation.

### 3. Historical Configuration Misapplied

Ask whether a current flow definition, Dataverse configuration, solution
version, connection, or status mapping existed at the incident time. Apply
source cutoff and solution-history evidence before historical conclusions.

### 4. Missing Record or Retention Misread

Ask whether:

- the record is deleted or not found;
- audit retention expired;
- the query has an environment, entity, or scope mismatch;
- the export has row limits or filters;
- the source endpoint lacked coverage.

Missing evidence is not evidence of non-occurrence.

### 5. Entity or Status Field Conflation

Ask whether:

- two entity names or GUIDs represent separate objects;
- `statecode` was conflated with `statuscode`;
- record status was conflated with activity state;
- a user-facing label was mistaken for a logical field;
- a history row was mistaken for a current row.

### 6. Partial Symptom Coverage

Ask whether the mechanism explains every reported symptom and relevant
timeline boundary. A mechanism that explains only one symptom remains partial
until all material symptom conditions are reconciled.

## Hypothesis Matrix

For each hypothesis record:

| Field | Requirement |
|---|---|
| Hypothesis | Exact mechanism |
| Supporting evidence | Source and state |
| Contradictory evidence | Source and state |
| Neutral evidence | Nondiscriminating observations |
| Missing evidence | Exact unresolved fact |
| Falsification test | Smallest bounded result that rejects it |
| Confidence | Qualitative or numeric bound |
| Disposition | Continue, supersede, or exhaust |

Do not use only the count of observations. Focus on discriminating evidence.

## Evidence Exhaustion Stopping Gate

Evidence exhaustion is established only when all principal evidence is
collected, leading hypotheses have been tested, and one of these conditions
holds:

- remaining evidence is unavailable or outside the authorized scope;
- remaining evidence is unbounded or cannot be obtained safely;
- no remaining collection can distinguish remaining hypotheses;
- remaining uncertainty cannot materially change the disposition;
- collection would require another principal source that is demonstrably
  outside retention or coverage.

If one of these conditions is not established, return `CONTINUE` with a
single bounded next action.

Activity is not progress. A query or document expansion is justified only when
its positive and zero-row outcomes would materially change the conclusion.

## 6-Part Final Disposition

1. **Confirmed findings**
   - Verified chronology and direct observations.
   - Keep inferred mechanisms outside this section.

2. **Most likely explanation**
   - State the leading explanation and confidence.
   - Explain why alternatives remain less discriminating.

3. **Competing explanations not excluded**
   - Preserve every materially plausible alternative.
   - State the evidence needed to exclude it only if that evidence can be
     obtained within the declared scope.

4. **Specific unresolved facts**
   - Name exact facts, sources, and collection boundaries.
   - Do not write generic uncertainty statements.

5. **Final disposition**
   - Confirmed.
   - Most likely with limitations.
   - Evidence exhausted.
   - Investigation blocked.

6. **Reopening conditions**
   - State the exact new evidence or scope change that can reopen the conclusion.
   - State whether the reopening event would require a contradiction revision
     or an incremental finding update.

## Revision Propagation

Whenever evidence changes:

1. Move the prior claim state.
2. Identify every affected hypothesis.
3. Rewrite all affected Technical RCA findings.
4. Rewrite the Continuation or Closeout Guide.
5. Rewrite requester-facing and internal communications.
6. Update the checkpoint and remaining actions.
7. Recompute artifact hashes.

Do not preserve the old root cause in an appendix as an active fact.
