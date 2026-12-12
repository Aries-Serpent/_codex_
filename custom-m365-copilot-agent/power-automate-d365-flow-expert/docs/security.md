# Security

## Archive handling

ZIP entries are inspected in memory. The tools reject unsafe paths, encrypted
entries, symlinks, decompressed limits, and CRC failures. No scripts, macros,
PowerShell, formula code, or uploaded executables are run.

## Redaction

Connection display names are replaced with `[REDACTED]`. GUID-shaped IDs are
treated as synthetic placeholders. The package contains no real tenant values.

## Publication

Do not add real tenant values, PII, or logs to source files. Synthetic examples
use `REPLACE_WITH_*` or `example.invalid`. Structural validation does not prove
runtime success or tenant approval.
