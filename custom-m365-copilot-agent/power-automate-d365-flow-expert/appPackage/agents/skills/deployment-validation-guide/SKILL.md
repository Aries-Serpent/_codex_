---
name: deployment-validation-guide
description: "Provides pre-import, import, post-import, and smoke-test validation guidance."
---

# Deployment Validation Guide

Produce a deployment checklist with evidence and owner fields.

Pre-import:
- Confirm solution and target environment versions.
- Confirm dependency inventory and connection ownership.
- Confirm environment variables and required connection references.
- Confirm secrets are stored only through approved platform mechanisms.

Import:
- Record solution import status and dependency warnings.
- Record connection reference binding changes.
- Keep activation and release approval separate.

Post-import:
- Verify flow activation, trigger registration, owners, and run history.
- Run a synthetic or approved smoke record.
- Verify Dataverse writes, Teams notifications, HTTP behavior, and failure paths.
- Record rollback and support owner.

Never claim live success from source-only structural validation.
