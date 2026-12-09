# Supported ZIP Formats

## Solution export

A solution export is identified by a `Workflows/*.json` entry. The JSON may
wrap WDL under `properties.definition`, `definition`, or expose bare WDL.
The flow display name is read from solution properties when available.

## Legacy package

A legacy package is identified by
`Microsoft.Flow/flows/<id>/definition.json`. The parser reads WDL JSON and
optionally relates nearby manifest or connections metadata.

## Loose definition

A loose ZIP can contain a root or nested JSON flow definition. It is accepted
only when the JSON can be unwrapped to WDL with `triggers` or `actions`.

## Bare JSON

A `.json` file may contain bare WDL, `properties.definition`, or `definition`.
Bare WDL is reported as `bare_definition`; wrapped loose JSON is reported as
`loose_definition`.

## Safety limits

- Maximum 350 files.
- Maximum 25 MB decompressed size per entry.
- Maximum 128 MB decompressed total.
- Maximum 50 MB ZIP file size.
- Absolute paths and parent traversal are rejected.
- Backslashes, encrypted entries, and symlinks are rejected.
- CRC integrity is tested.
- JSON is read in memory only; archives are never extracted or executed.
