# Supported Power Automate export formats

## Solution export

Look for `solution.xml`, `customizations.xml`, and `Workflows/*.json`.
Each workflow JSON normally wraps a Workflow Definition Language definition
under `properties.definition` and contains `properties.connectionReferences`.
Names and component IDs should be correlated with `customizations.xml`.

## Legacy package export

Look for `manifest.json` and
`Microsoft.Flow/flows/<id>/definition.json`.
The definition is usually a legacy flow object that wraps WDL under
`properties.definition`.

## Loose or bare definition

A loose definition may wrap WDL under `definition` or `properties.definition`.
A bare definition contains top-level `triggers` and `actions`.

## Safety

Do not extract or execute uploaded archives. Reject unsafe paths, encryption,
symbolic links, oversized entries, and excessive file counts. Redact secret-like
values and connection display names before sharing reports.

Official references:

- https://learn.microsoft.com/en-us/power-automate/export-flow-solution
- https://learn.microsoft.com/en-us/power-platform/alm/solution-packager-tool
