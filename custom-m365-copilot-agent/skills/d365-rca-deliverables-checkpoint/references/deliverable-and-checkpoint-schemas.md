# D365 Deliverable and Checkpoint Schemas

## Deliverable A: Technical RCA

Filename: `RCA_<IncidentID>_vN.md`

```markdown
# Technical RCA

## Original Symptoms

## Verified Chronology

## Record GUIDs

## Source References

## Root Cause Hypotheses

## Adversarial Assessment

## Confirmed Conclusions

## Unresolved Limitations

## Investigation Disposition
```

Only direct evidence belongs under `Confirmed Conclusions`. Every hypothesis
must state its evidence state and falsification condition.

## Deliverable B: Continuation or Closeout Guide

Filename: `Guide_<IncidentID>_vN.md`

```markdown
# Continuation or Closeout Guide

## Objective

## Completed Work

## Remaining Actions or Closeout Status

## Prefilled Queries

## Direct Links

## Expected Results

## Decision Criteria

## Stop Conditions
```

If closeout is final, replace remaining actions with an explicit closeout
statement. Do not leave an unresolved query that would not discriminate.

## Deliverable C1: Requester Response

Filename: `Requester_Response_<IncidentID>.md`

Use plain language. Address every reported concern. Separate:

- what is verified;
- what is likely;
- what is unknown;
- what reopening evidence would change;
- what action, if any, is authorized next.

Do not promise an unverified fix. Do not imply that escalation to the Dynamics
application owner is required.

## Deliverable C2: Internal Technical Note

Filename: `Internal_Tech_Note_<IncidentID>.md`

Include:

- key timestamps;
- most likely mechanism;
- root-cause confidence percentage or insufficient evidence;
- direct source references;
- platform behavior and historical limitation;
- competing explanations;
- unresolved facts;
- reopening conditions.

## Checkpoint

Filename: `Checkpoint_<IncidentID>_vN.md`

```markdown
# Investigation Checkpoint

## Investigation ID

## Objective

## Scope and Authorization

## Verified Facts

## Current Hypotheses

## Superseded Conclusions

## Completed Queries

## Failed Queries and Root Causes

## Exact GUIDs

## Document Versions

## Remaining Actions

## Stop Conditions

## Reopening Conditions
```

The checkpoint is authoritative only for continuation. It must reflect the
latest evidence state and must remove superseded claims from active sections.

## Evidence Register

`evidence_register.json` contains:

- incident ID and objective;
- evidence states;
- sources and SHA-256 values;
- observations;
- claims;
- hypotheses;
- normalized timeline;
- transaction groups;
- query-gate decisions;
- evidence-exhaustion status;
- revision history;
- remaining actions.

## Revision Propagation

Every revision must identify:

- prior claim;
- prior state;
- contradictory or superseding evidence;
- new state;
- affected hypotheses;
- rewritten deliverables;
- new checkpoint version;
- new SHA-256 manifest.

Never merely append an “updated” paragraph beneath an active old conclusion.

## Checkpoint Archive Layout

```text
<Checkpoint filename>.zip
├── .state/
│   ├── session_startup_packet.json
│   └── ledger.jsonl
├── evidence_register.json
├── Checkpoint_<IncidentID>_vN.md
├── RCA_<IncidentID>_vN.md
├── Guide_<IncidentID>_vN.md
├── Requester_Response_<IncidentID>.md
├── Internal_Tech_Note_<IncidentID>.md
└── sha256-manifest.json
```

All names are relative, canonical, and free of absolute or traversal paths.
Archive entries are fixed-time where determinism is required. Verification
must check CRC, file hashes, ledger hash, and revision consistency.

## SHA-256 Manifest

`sha256-manifest.json` contains:

```json
{
  "schema": "m365.d365-sha256-manifest.v1",
  "incident_id": "<IncidentID>",
  "version": 1,
  "files": {
    "evidence_register.json": "<64-character SHA-256>",
    "RCA_<IncidentID>_vN.md": "<64-character SHA-256>"
  }
}
```

The manifest excludes itself because the self-hash would be circular.

## Cross-Session Resume

Before resume:

1. Verify archive safety.
2. Verify the `.state` manifest and ledger.
3. Verify every payload SHA-256.
4. Verify every Markdown revision against superseded claims.
5. Load the checkpoint and evidence register.
6. Resume only from remaining actions and stop conditions.
