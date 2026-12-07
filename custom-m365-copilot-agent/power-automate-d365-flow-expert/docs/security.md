# Security

## Archive handling

ZIP entries are inspected in memory. The tools reject unsafe paths, encrypted
entries, symlinks, decompressed limits, and CRC failures. No scripts, macros,
PowerShell, formula code, or uploaded executables are run.

## Redaction

Reports redact keys matching:

- token
- password or passwd
- secret or client secret
- authorization
- api key
- credential
- private key

Connection display names are replaced with `[REDACTED]`. Environment variable
values are redacted when the name is secret-like. ****** private-key bodies, and GUID-shaped IDs are treated as
sensitive.

## Publication

Do not add real credentials, private endpoints, tenant IDs, PII, or logs to
source control. Synthetic examples use `REPLACE_WITH_*` or `example.invalid`.
Structural validation does not prove authorization or runtime safety.
