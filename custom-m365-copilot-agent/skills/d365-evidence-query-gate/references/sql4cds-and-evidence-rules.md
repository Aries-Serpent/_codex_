# SQL 4 CDS and Evidence Rules

## Evidence Register Schema

The register is a JSON object that preserves one state for each claim,
observation, and finding. The parser writes
`/mnt/data/evidence_register.json` with a stable top-level structure:

- `schema`
- `incident_id`
- `objective`
- `authorization`
- `evidence_states`
- `sources`
- `observations`
- `claims`
- `hypotheses`
- `timeline`
- `transaction_groups`
- `query_gate`
- `evidence_exhaustion`
- `revision_history`
- `remaining_actions`

The optional `source_context` object records source cutoff, coverage,
retention, timezone, and zero-row interpretation. Each value begins
`UNVERIFIED` until supplied evidence or an explicit operator-provided
observation establishes it.

Transaction observations distinguish `BOUND` and `UNBOUND` transaction
identity. Missing transaction IDs use `transaction_id: UNBOUND` and must not
be silently normalized to a synthetic transaction number.

The register is authoritative for the active investigation. Chat scrollback,
guidance documents, and prior summary wording do not override the register.

## 7-State Promotion Rules

| State | Permitted meaning | Promotion restriction |
|---|---|---|
| VERIFIED | Directly established from authoritative supplied evidence | Can support confirmed chronology; never infer root cause automatically |
| CORROBORATED | Independently supported across sources | Cannot be promoted solely because it is strongly supported |
| INFERRED | A logical mechanism requiring additional evidence | Cannot use as verified fact or confirmed root cause |
| CONTRADICTED | Directly opposed by supplied evidence | Keep visible and preserve the contradiction |
| UNVERIFIED | Collected or observed but not tested | Keep outside confirmed conclusions |
| SUPERSEDED | Replaced or invalidated by later evidence | Remove from active facts and rewrite affected sections |
| EXHAUSTED | No remaining bounded collection can resolve the question | Document the unresolved fact and stopping reason |

No field can have two active states. Contradiction or later evidence moves the
older claim to `CONTRADICTED` or `SUPERSEDED`; it does not remain silently
active elsewhere.

## Source and Timestamp Rules

For every source:

1. Record the original filename and SHA-256.
2. Record the source type and collection cutoff.
3. Preserve original timestamp text before normalization.
4. Distinguish timezone-bearing timestamps from timezone-unknown timestamps.
5. Store `createdon`, audit timestamps, and `transactionid` separately.
6. Never normalize a timestamp by assuming causation or column equivalence.

For Dataverse:

- `statecode` is record state.
- `statuscode` is status state.
- Activity status is activity state; do not merge it into the record state.
- `createdon` is record or row creation time.
- An audit or transaction timestamp may represent a post-creation operation.
- Transaction grouping does not prove atomicity.
- Matching transaction membership can distinguish co-created or reassociated
  operations from asynchronous downstream operations.

## Pre-Query 6-Point Decision Gate

Answer all six questions before generating a collection step.

1. **Exact unanswered question**
   - State the fact that is missing.
   - Do not write “collect more evidence” as the question.

2. **Distinguishing evidence**
   - State which competing mechanisms would produce opposite or
     discriminating observations.
   - State what neither possible result can change.

3. **Prior collection**
   - Confirm that the requested fact was not already collected.
   - Check filtered exports, duplicate records, and hidden row limits.

4. **Coverage**
   - Confirm exact entities, GUIDs, date boundaries, event types, and retention.
   - Ensure the query has predicates broad enough for the causation question but
     narrow enough to avoid table-wide collection.

5. **Zero-row pre-commitment**
   - Write what positive and zero-row results would mean.
   - Zero rows can mean absence, scope mismatch, retention expiry, access
     limitation, or export filtering.

6. **Material impact**
   - If No, suppress the query immediately.
   - If Yes, proceed only with a bounded instrument.

## SQL 4 CDS Guardrails

- Produce a read-only SELECT-oriented instrument only.
- Use SQL 4 CDS dialect by default.
- Prefill exact verified GUIDs and values.
- Use `TOP (n)` with a small explicit bound.
- Use exact entity and logical column names when supplied.
- Never use a table-wide scan.
- Never use contradictory predicates.
- Separate `statecode/statuscode` predicates from activity status predicates.
- Separate `createdon` predicates from audit or `transactionid` reasoning.
- Include UTC start and end bounds only when verified.
- Predeclare positive, zero-row, blocked, and retention-expired interpretations.
- Leave execution to an explicitly authorized operator.

Example shape:

```sql
SELECT TOP (100) *
FROM [logical_entity_name]
WHERE [record_guid_column] = '<verified-guid>'
  AND [createdon_column] >= '<verified-utc-start>'
  AND [createdon_column] <= '<verified-utc-end>';
```

The exact logical names and columns remain unknown until supplied evidence or
administratively approved metadata resolves them. Never replace unknown values
with guessed schema.

## FetchXML Guardrails

Use FetchXML only if the user is using that route and the exact entity,
attributes, filters, and record scope are verified. Bound row counts and date
ranges. Do not infer live environment identity or tenant URL. Require the user
to execute it in an administrator-provided interface and upload the output.

## Timeline Reconstruction

Build a timeline in source order and then chronological order. Keep two views:

- `source_observations`: ingestion evidence with source references.
- `normalized_timeline`: timestamps and fields normalized only where evidence
  supports the normalization.

No timeline can claim:

- matching times prove causation;
- a later flow run proves the earlier flow value drove it;
- an audit absence proves a row never existed;
- missing retention proves no action occurred;
- one record GUID represents a second entity without corroboration.

## Zero-Row and Missing Evidence Interpretation

Before acting on no rows:

- verify entity and environment scope;
- verify retention and audit coverage;
- verify time-zone normalization;
- verify exact GUID and column values;
- verify connection and run-history boundaries;
- verify whether exports truncate or default-filter rows.

Only then classify a zero-row result as absence evidence. Otherwise classify
it as `UNVERIFIED`, `CONTRADICTED`, or `EXHAUSTED`.
