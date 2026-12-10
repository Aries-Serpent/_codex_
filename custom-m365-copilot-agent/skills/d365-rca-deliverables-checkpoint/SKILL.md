---
name: d365-rca-deliverables-checkpoint
description: Generates a standalone Technical RCA, Continuation or Closeout Guide, requester response, internal technical note, and SHA-256-verified checkpoint archive. Use for final documentation, contradictory-evidence revision, or cross-session Dynamics 365 investigation carryover.
---

# Dynamics 365 RCA and Checkpoint Deliverables

## Objective

Generate a coherent standalone closeout suite for Dynamics 365 investigations
and package it for lossless cross-session carryover. Every revision must
propagate through the active evidence register and every deliverable.

## Routing

- Read `references/deliverable-and-checkpoint-schemas.md`.
- Use `scripts/build_checkpoint_bundle.py` to validate supersession,
  compute hashes, and create a deterministic checkpoint archive.
- Preserve the existing catalog `.state/session_startup_packet.json`,
  `.state/ledger.jsonl`, SHA-256, and rehydration conventions instead of
  introducing a second state-bundle control plane.
- Use `d365-evidence-query-gate` evidence states and source hashes.
- Use `d365-adversarial-stop-gate` disposition and reopening conditions.

## Deliverable Contracts

### Deliverable A: Technical RCA

File: `RCA_<IncidentID>_vN.md`

- Original symptoms.
- Verified chronology.
- Record GUIDs.
- Source references and source SHA-256 values.
- Root cause hypotheses and evidence states.
- Adversarial assessment.
- Confirmed conclusions.
- Unresolved limitations.
- Investigation disposition.

### Deliverable B: Continuation or Closeout Guide

File: `Guide_<IncidentID>_vN.md`

- Objective.
- Completed work.
- Exact remaining actions or explicit closeout status.
- Prefilled queries.
- Direct links to supplied work sources.
- Expected positive and zero-row results.
- Decision criteria.
- Stop conditions.

### Deliverable C1: Requester Response

File: `Requester_Response_<IncidentID>.md`

- Plain-language standalone answer.
- Address every reported concern.
- Separate verified findings from uncertainty.
- Never promise an unverified fix or recovery.

### Deliverable C2: Internal Technical Note

File: `Internal_Tech_Note_<IncidentID>.md`

- Concise technical summary.
- Key timestamps.
- Root-cause confidence percentage or explicit insufficient-evidence status.
- Platform behavior.
- Limitations and reopening conditions.

### Single Authoritative Checkpoint

File: `Checkpoint_<IncidentID>_vN.md`

- Investigation ID.
- Objective.
- Scope and authorization boundaries.
- Verified facts.
- Current hypotheses.
- Superseded conclusions.
- Completed queries.
- Failed queries and verified root causes.
- Exact GUIDs.
- Document versions.
- Remaining actions.
- Stop conditions.
- Reopening conditions.

## Global Revision Rule

If new evidence changes a claim:

1. Update the evidence state to `SUPERSEDED` or `CONTRADICTED`.
2. Rewrite every affected finding and hypothesis.
3. Rewrite the technical RCA chronology.
4. Rewrite the continuation or closeout guide.
5. Rewrite requester and internal communications.
6. Rewrite the checkpoint baseline.
7. Recompute all hashes.
8. Never preserve an old conclusion as an active confirmed fact.

## Checkpoint Packaging

1. Collect `evidence_register.json`, the checkpoint, and all current
   deliverables.
2. Reject an archive if a superseded or contradicted claim remains in an active
   findings section.
3. Sanitize PII and credential-shaped values without redacting exact record
   GUIDs required for the investigation.
4. Compute SHA-256 for every included payload.
5. Write `sha256-manifest.json`.
6. Bundle `.state/session_startup_packet.json` and
   `.state/ledger.jsonl`.
7. Verify the CRC and every manifest hash before output.

Use `Checkpoint_<IncidentID>_vN.zip` as a container name. A checkpoint is
authoritative only after the archive verifier succeeds.

## Cross-Session Hydration

On resume:

1. Upload the checkpoint archive.
2. Verify the archive and SHA-256 manifest.
3. Load `Checkpoint_<IncidentID>_vN.md` as the continuation baseline.
4. Load `evidence_register.json` as the evidence state.
5. Resume exclusively from remaining actions and stop conditions.
6. Do not reconstruct state from earlier chat scrollback.

## Guardrails

- Read-only evidence and documentation.
- No live actions, MCP declarations, endpoints, credentials, or secrets.
- No production-remediation promise.
- No unverified fix, confirmed root cause, or closeout before adversarial
  validation.
- No escalation or handoff recommendation to the Dynamics application owner.
- No checkpoint archive if superseded or contradicted claims remain active.
- No network calls or package installation.

## Output

When asked to generate closeout, produce:

1. Technical RCA Markdown.
2. Continuation or Closeout Guide Markdown.
3. Requester-facing response Markdown.
4. Internal technical note Markdown.
5. Updated checkpoint Markdown.
6. Updated evidence register JSON.
7. Verified checkpoint ZIP.
