# Deployment

## Build locally

```sh
python tools/build_package.py
python tools/validate_package.py appPackage/build/power-automate-d365-flow-expert.zip
python tools/resolve_manifest_paths.py appPackage --check
python -m zipfile -t appPackage/build/power-automate-d365-flow-expert.zip
python -m zipfile -t dist/power-automate-d365-flow-expert.skill.zip
```

## Pre-deployment

- Confirm solution ownership and target environment.
- Inventory Dataverse dependencies and connection references.
- Confirm environment variables and connection owners.
- Review secret handling and remove any real tenant values.

## Package distribution and activation

Use approved Power Platform or M365 administration controls. The declarative
agent package is design-only and cannot perform the Teams sideload or
administrator upload. Record upload warnings, connection reference binding
changes, and approvals.

## Optional post-completion feedback

Run an approved synthetic case. Verify trigger registration, flow activation,
Dataverse writes, Teams output, HTTP behavior, retry/failure paths, and run
history. Record rollback and support ownership.

This project makes no hosted M365 validation or tenant-runtime claims.
