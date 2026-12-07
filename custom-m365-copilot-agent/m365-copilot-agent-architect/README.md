# M365 Copilot Agent Architect

A reproducible workspace for designing, packaging, and validating M365 Copilot
declarative agents. It contains one sample agent, eight focused skills,
illustrative templates and schemas, and standard-library-only CLIs.

## Build and validate

```bash
python tools/build_package.py
python tools/validate_package.py appPackage/build/m365-copilot-agent-architect.zip
python tools/resolve_manifest_paths.py appPackage/manifest.json
python -m pytest -q
python -m compileall -q tools tests
```

The application ZIP is `appPackage/build/m365-copilot-agent-architect.zip`.
The standalone `manifest-author` skill ZIP is
`dist/manifest-author.skill.zip`.

The sample manifest uses fixed package GUID
`f2b0b3c4-9d4a-4e22-9fbd-2cf5c1a84df1` and has no live `actions` or runtime
plugin endpoints.
