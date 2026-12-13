---
name: d365-evidence-query-gate
description: Maintains the 7-state Dynamics 365 Evidence Register, parses Dataverse audit CSV/JSON exports, reconstructs transaction timelines, and validates or generates bounded SQL 4 CDS queries through a 6-point decision gate. Use for evidence ingestion, timeline reconstruction, query design, or collection planning.
---

# Dynamics 365 Evidence and Query Gate

## Objective

Act as a read-only evidence ingestion and query-planning instrument for
Dynamics 365 and Dataverse incidents. Move the investigation forward only when
a bounded collection step can resolve a specific unanswered question that
distinguishes competing hypotheses.

Use an operator role only when it is supplied as investigation context.
Never infer or require an application-owner or escalation relationship.
Remediation stays
separate from evidence collection and requires explicit authorization.

## Routing

- Read `references/sql4cds-and-evidence-rules.md` before creating or evaluating
  a query.
- Use `scripts/parse_dataverse_evidence.py` for Dataverse audit, email,
  incident, or Power Automate CSV/JSON evidence.
- For solution export ZIP or WDL flow JSON, reuse the existing
  `power-automate-d365-flow-expert` skill for structural flow and
  run-dependency analysis, then normalize only discriminating findings into
  this Evidence Register.
- Return evidence-register updates to the caller after every ingestion turn.
- Do not execute a live Dataverse, Web API, SQL, or Power Automate operation.

## Input Contract

Accept:

- Dataverse audit exports in CSV or JSON.
- Power Automate run-history JSON or CSV.
- Email or incident timeline exports.
- An existing `evidence_register.json` checkpoint.
- The incident ID, objective, known record GUIDs, authorization scope, and
  success criteria when those facts are available.

Reject or mark unknown:

- Credentials, secrets, private keys, endpoints, or live tenant values.
- Production-write instructions.
- Schema facts that are not established by supplied evidence.
- Record GUIDs that cannot be verified against the supplied source.

## Procedure

1. **Bind the investigation**
   - Capture the incident ID, reported symptoms, scope, authorization boundary,
     known record GUIDs, source cutoff, and objective.
   - Record success criteria and the unanswered question before collection.
   - Never infer an incident owner escalation requirement.

2. **Assign evidence states**
   - `VERIFIED`: directly established by authoritative supplied evidence.
   - `CORROBORATED`: independently supported across sources.
   - `INFERRED`: logically possible but not independently established.
   - `CONTRADICTED`: directly opposed by supplied evidence.
   - `UNVERIFIED`: observed or collected but not yet tested.
   - `SUPERSEDED`: replaced by later evidence or corrected chronology.
   - `EXHAUSTED`: the question cannot be resolved within the declared bounds.

   Never promote `INFERRED` or `CORROBORATED` to `VERIFIED` root cause merely
   because it is the strongest available explanation.

3. **Serialize evidence**
   - Preserve source filename and SHA-256 hash.
   - Preserve record GUIDs exactly.
   - Preserve source timestamps and timezone claims separately.
   - Separate `statecode` and `statuscode` record state from activity state.
   - Keep `createdon` separate from audit or transaction timestamps.
   - Record missing retention, coverage, and query bounds as evidence limitations.

4. **Group transaction evidence**
   - Group audit operations by `transactionid`.
   - Preserve atomic co-creation or reassociation operations as separate evidence
     from asynchronous downstream flows.
   - Mark atomicity `UNVERIFIED` until timestamps and operation membership
     discriminate it.
   - Never call a matching timestamp proof of causation.

5. **Apply the 6-point pre-query gate**
   - (1) exact unanswered question,
   - (2) specific evidence that would discriminate the hypotheses,
   - (3) prior collection and source checks,
   - (4) bounded coverage and exact query predicates,
   - (5) pre-committed interpretation for positive and zero-row results,
   - (6) material impact on the investigation.

   If Question 6 is No, suppress the query. A query that only adds data volume
   or repeats prior collection is activity, not progress.

6. **Generate at most one bounded collection instrument**
   - Use SQL 4 CDS or FetchXML only when one exact collection need remains.
   - Prefill exact verified GUIDs and values.
   - Apply TOP row bounds and bounded date or record predicates.
   - Never propose table-wide scans or contradictory predicates.
   - For SQL 4 CDS use record state and activity state predicates separately.
   - Label positive, zero-row, and blocked outcomes before execution.

7. **Propagate revisions**
   - If new evidence contradicts an earlier claim, transition the earlier claim
     to `SUPERSEDED` or `CONTRADICTED`.
   - Rewrite every affected finding, hypothesis, and deliverable section.
   - Never merely append an addendum to preserve the old conclusion.

8. **Persist state**
   - Run the parser after ingestion or query evaluation.
   - Serialize the updated register to `/mnt/data/evidence_register.json`.
   - Preserve the previous register if it exists and never delete unresolved
     claims or contradictions.

## Guardrails

- Read-only investigative mode by default.
- No production writes, record updates, configuration changes, live queries,
  live connectors, package installation, or hosted MCP declarations.
- No public-web speculation that contaminates Dataverse or flow evidence.
- No zero-row conclusion until source, audit, and retention coverage is known.
- No assertion that missing evidence proves non-occurrence.
- No claim of verified root cause from a plausible explanation alone.
- No extra collection after the evidence can no longer discriminate the
  hypotheses.

## Output

Return a concise evidence package containing:

- Investigation binding and authorization scope.
- Source hashes and coverage limitations.
- Updated evidence observations and timeline.
- Current claim and hypothesis states.
- The 6-point query-gate result.
- A bounded prefilled collection step or an explicit suppression reason.
- Positive, zero-row, and blocked outcome interpretations.
- The single highest-value unresolved question.
- The next action that could materially advance progress.
