# Architecture

## Boundaries

The project is an isolated declarative-agent source package. It contains:

- An M365 app manifest and declarative-agent manifest.
- Eight focused skill reference files.
- Design-only adaptive card and plugin placeholders.
- A standard-library-only archive analyzer.
- Synthetic fixtures and offline tests.
- Deployable app and standalone skill ZIP artifacts.

It does not contain a live endpoint, remote action, or hosted runtime. The
in-package skill script inspects uploaded archive content without extracting or
executing it.

## Data flow

```text
uploaded ZIP or JSON
  -> safe structural checks
  -> format detection
  -> WDL envelope extraction
  -> action and dependency parsing
  -> secret/redaction pass
  -> JSON, Markdown, and Mermaid reports
```

## Package layout

The app ZIP has `manifest.json` at root. The declarative manifest and all skill
references remain relative to `appPackage/agents/`. Build-time instruction
macros are inlined in the deployable JSON copy.

The standalone skill ZIP contains `SKILL.md` at root for the
`zip-solution-inspector` skill.

The parser is an offline, user-attached-file tool. It does not persist state
inside the deployable package and does not provision Work IQ storage, SDK
journals, Azure sessions, or network access. Any cross-session state should be
explicitly exported and re-uploaded by the user or managed by a separate
  verified host feature. Any target-tenant behavior is optional post-completion feedback.
