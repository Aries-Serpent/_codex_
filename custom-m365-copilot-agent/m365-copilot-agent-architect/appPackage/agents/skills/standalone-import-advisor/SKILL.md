---
name: standalone-import-advisor
description: "Ensures generated agents remain standalone M365 app packages."
---

# Standalone Import Advisor

Produce only standalone M365 app packages:

1. Put `manifest.json` at the ZIP root.
2. Include icons, localization, declarative manifest, and skill folders.
3. Do not declare live actions or external runtime dependencies.
4. Do not reference repository or hosted source files.
5. Keep every package path relative and contained in the ZIP.
6. State that final tenant behavior requires an actual import test.
