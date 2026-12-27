# PyPI Publishing and Trusted Publisher Setup for GitHub Actions

**Version**: v0.5.0
**Last Updated:** 2026-12-27

> **Generated:** 2026-02-10T08:00:00Z | **Author:** mbaetiong
> **Type:** Operations Guide
> **Status:** Current workflow documented; Trusted Publisher activation remains external

---

## Overview

This guide records the active publishing path and the separate future migration to PyPI Trusted Publishing (OIDC). Repository workflow/tests are the source of truth; a Trusted Publisher entry or OIDC exchange is not inferred from local files.

## Current Publish Mode (Active)

The active `.github/workflows/pypi-publish.yml` publishes with token-based API secrets:

- TestPyPI: `TEST_PYPI_API_TOKEN`
- PyPI: `PYPI_TOKEN`

Publish jobs use `contents: read`, do not request `id-token: write`, and pass the applicable secret to `pypa/gh-action-pypi-publish`. The separate attestation job requests `id-token: write` and emits GitHub build attestations; that permission proves neither publish authentication nor a configured PyPI Trusted Publisher.

## Same-Run Artifact Binding

A publication downloads the artifact set built, validated, and attested in the same workflow run, verifies `SHA256SUMS`, and uploads those exact retained bytes. This is same-run artifact integrity. It is **not a TestPyPI-to-PyPI promotion**: `publish-pypi` depends on validation, not on `publish-testpypi`, and a later PyPI dispatch rebuilds artifacts. Any cross-index promotion must independently compare the prior TestPyPI bundle identity with the new PyPI bundle.

## Trusted Publisher Migration (Inactive)

The steps below describe a future owner-controlled migration. Hosted publisher registration, environment protection, and a successful OIDC exchange must be captured from PyPI/TestPyPI and GitHub before treating Trusted Publishing as active.

### Current multi-distribution workflow

The active `.github/workflows/pypi-publish.yml` builds and validates each independently
versioned distribution:

| Distribution | Source | Import |
|---|---|---|
| `codex-ml` | repository root | `codex_ml` |
| `codex-cognitive-sdk` | `packages/cognitive_sdk` | `codex_cognitive_sdk` |
| `codex-contracts` | `packages/contracts` | `codex_contracts` |
| `codex-ml-evaluation` | `packages/evaluation` | `codex_evaluation` |
| `codex-ml-lora` | `packages/lora` | `codex_lora` |
| `codex-ml-telemetry` | `packages/telemetry` | `codex_ml_telemetry` |

For a future Trusted Publisher migration, each PyPI and TestPyPI project must register
the same publisher identity: owner `Aries-Serpent`, repository `_codex_`, workflow
`pypi-publish.yml`, and the matching `pypi` or `testpypi` GitHub environment. A manual
dispatch can currently publish one
distribution or all distributions. Release tags select one distribution and must match
the built package version exactly: `vX.Y.Z` publishes `codex-ml`, while
`<distribution>-vX.Y.Z` publishes the named standalone distribution.

The attestation job, not the publish jobs, requests `id-token: write` and generates
build provenance. Both publish jobs currently pass repository API-token secrets. Before
upload, the workflow validates that each artifact bundle contains exactly one wheel and
one source distribution, checks exact checksums and duplicate wheel paths, installs the
retained artifacts in isolated virtual environments, and verifies GitHub build
provenance with `gh attestation verify`.

Project creation remains a one-time owner operation; neither the current token path nor
a future OIDC identity can create a new PyPI project without an initial owner upload.

### Context

**Problem:** GitHub Actions workflow failed with error:
```
HTTPError: 400 Bad Request from https://upload.pypi.org/legacy/
Non-user identities cannot create new projects.
```

**Root Cause:** PyPI does NOT allow GitHub Actions (OIDC non-user identities) to create new projects. The project must be manually created first by a human user account.

**Solution:** Manual PyPI project registration + Trusted Publisher configuration

---

## Prerequisites

**Required Before Starting:**
- [ ] PyPI user account (not TestPyPI) with verified email
- [ ] GitHub repository: `Aries-Serpent/_codex_`
- [ ] Package name decided: `codex-ml`
- [ ] First package version ready to upload (even 0.0.0 works)
- [ ] Web browser access to pypi.org
- [ ] 2FA configured on PyPI account (recommended)

---

## Phase 1: Manual PyPI Project Creation

### Step 1: Build Your First Package Locally

**Objective:** Create an initial distribution file to register the project.

**Actions:**

1. **Navigate to your repository root:**
 ```bash
 cd /path/to/Aries-Serpent/_codex_
 ```

2. **Install build tools:**
 ```bash
 pip install --upgrade build twine
 ```

3. **Build the package:**
 ```bash
 python -m build
 ```

4. **Verify distribution files created:**
 ```bash
 ls -lh dist/
 # Expected output:
 # codex_ml-0.0.0-py3-none-any.whl
 # codex_ml-0.0.0.tar.gz
 ```

**Validation:**
```bash
twine check dist/*
```

**Expected Output:**
```
Checking dist/codex_ml-0.0.0-py3-none-any.whl: PASSED
Checking dist/codex_ml-0.0.0.tar.gz: PASSED
```

---

### Step 2: Log In to PyPI Web Interface

**Objective:** Access PyPI account to create project.

**Actions:**

1. **Open browser and navigate to:**
 ```
 https://pypi.org/
 ```

2. **Click "Log in"** (top right corner)

3. **Enter credentials:**
 - Username: `[your-pypi-username]`
 - Password: `[your-password]`
 - 2FA code (if enabled)

4. **Verify successful login:**
 - You should see your username in top right corner
 - Dashboard link should be visible

**Validation:**
- [ ] Logged in successfully
- [ ] Profile dropdown shows your username

---

### Step 3: Upload First Package Version via Web UI

**Objective:** Create the project on PyPI by uploading the initial package.

#### Option A: Upload via Twine (Recommended)

**Actions:**

1. **Generate PyPI API token** (one-time use):
 - Navigate to: `https://pypi.org/manage/account/token/`
 - Click **"Add API token"**
 - **Token name:** `Initial codex-ml upload`
 - **Scope:** "Entire account (all projects)"
 - Click **"Add token"**
 - **COPY THE TOKEN NOW** (you won't see it again)
 - Format: `pypi-AgEIcH...` (starts with `pypi-`)

2. **Upload package using twine:**
 ```bash
 twine upload dist/* -u __token__ -p pypi-AgEIcH...
 ```

 Replace `pypi-AgEIcH...` with your actual token.

3. **Confirm upload:**
 ```
 Uploading distributions to https://upload.pypi.org/legacy/
 Uploading codex_ml-0.0.0-py3-none-any.whl
 100%

 View at:
 https://pypi.org/project/codex-ml/0.0.0/
 ```

#### Option B: Upload via Web Interface

**Actions:**

1. **Navigate to upload page:**
 ```
 https://pypi.org/manage/projects/
 ```

2. **Click:** **"Your projects"** **"Publishing"** **"Upload"**

3. **Fill upload form:**
 - **File:** Click "Choose File" Select `dist/codex_ml-0.0.0-py3-none-any.whl`
 - **Comment:** "Initial release for OIDC setup"

4. **Click:** **"Upload"**

5. **Verify project created:**
 - Navigate to: `https://pypi.org/project/codex-ml/`
 - You should see version 0.0.0 listed

**Validation:**
- [ ] Package uploaded successfully
- [ ] Project page visible at `https://pypi.org/project/codex-ml/`
- [ ] You are listed as project owner/maintainer

---

## Phase 2: Configure Trusted Publishing (Future Migration)

This phase is inactive until the owner separately verifies publisher registration and
changes the publish jobs from token authentication to OIDC. Do not mark it complete from
repository files alone.

### Step 4: Add GitHub Actions as Trusted Publisher

**Objective:** Prepare the external PyPI/TestPyPI identity for a later OIDC migration.

**Actions:**

1. **Navigate to project management:**
 ```
 https://pypi.org/manage/project/codex-ml/settings/publishing/
 ```

2. **Scroll to "Trusted Publishers" section**

3. **Click:** **"Add a new publisher"**

4. **Select:** **"GitHub Actions"**

5. **Fill in publisher details:**

 | Field | Value | Example | Notes |
 |-------|-------|---------|-------|
 | **Owner** | `Aries-Serpent` | `Aries-Serpent` | GitHub username or org |
 | **Repository** | `_codex_` | `_codex_` | Repository name |
 | **Workflow name** | `pypi-publish.yml` | `pypi-publish.yml` | Filename from `.github/workflows/` |
 | **Environment** | `pypi` | `pypi` | Must match workflow environment name |

 **Critical:** Field values are **case-sensitive** and must match exactly.

6. **Verify your entries:**
 ```yaml
 # These values must match your workflow configuration:
 # File: .github/workflows/pypi-publish.yml
 # Lines 80-82
 environment:
 name: pypi # Must match "Environment" field
 url: https://pypi.org/p/codex-ml
 ```

7. **Click:** **"Add publisher"**

8. **Confirm publisher added:**
 - You should see the publisher listed under "Trusted Publishers"
 - Format: `GitHub Actions: Aries-Serpent/_codex_ pypi-publish.yml (pypi)`

**Validation:**
- [ ] Trusted publisher appears in list
- [ ] Owner: `Aries-Serpent`
- [ ] Repository: `_codex_`
- [ ] Workflow: `pypi-publish.yml`
- [ ] Environment: `pypi`
- [ ] Status: Active (green checkmark)

---

### Step 5: Verify the Active Mode and Plan the OIDC Change

**Objective:** Distinguish attestation OIDC from publish OIDC and prevent accidental
claims that token publication is already Trusted Publishing.

**Actions:**

1. **Verify the active publish jobs:**
   - `publish-testpypi` and `publish-pypi` have `contents: read` only.
   - They pass `password: ${{ secrets.TEST_PYPI_API_TOKEN }}` or
     `password: ${{ secrets.PYPI_TOKEN }}` to the publish action.
   - The `attest` job alone has `id-token: write` and `attestations: write`.

2. **Prepare, but do not infer, the future OIDC change:**
   - Add `id-token: write` to each publish job only after the matching external
     Trusted Publisher exists.
   - Remove the corresponding `password` input only as part of that reviewed migration.
   - Test the hosted OIDC exchange before removing token access.

**Validation:**
- [ ] Active workflow mode is recorded as token-based.
- [ ] Trusted Publisher registration is not inferred from the repository.
- [ ] Future `id-token: write`, password removal, and hosted OIDC validation are tracked as one reviewed migration.

---

## Phase 3: Testing & Verification

### Step 6: Test the Configured Publishing Mode with Workflow Dispatch

**Objective:** Verify the active token path and, after an approved migration, the future
OIDC path without conflating the two.

**Actions:**

1. **Navigate to GitHub Actions:**
 ```
 https://github.com/Aries-Serpent/_codex_/actions/workflows/pypi-publish.yml
 ```

2. **Click:** **"Run workflow"** (top right)

3. **Select environment:**
 - **Branch:** `main` (or your default branch)
 - **Target environment:** `testpypi` (for testing) or `pypi` (for production)
 - **Distribution:** `all` or one of the standalone packages, including
   `codex-cognitive-sdk`

4. **Click:** **"Run workflow"** (green button)

5. **Monitor workflow execution:**
 - Click on the running workflow
 - Expand each step to view logs
 - Wait for completion (~2-3 minutes)

**Expected Active Token-Mode Logs:**

```
 Build Distribution
 Validate retained artifacts and checksums
 Install wheel and sdist in isolated environments
 Generate GitHub build provenance
 Verify build provenance
 Verify exact validated artifact checksums
 Publish to TestPyPI or PyPI
 Uploading distributions to the selected index
```

The current log must not contain an OIDC exchange for the publish jobs. An OIDC token
log becomes expected only after a separate Trusted Publisher migration is reviewed and
deployed.

**Same-Bundle Validation:**

- The publish job must consume the build artifact from that workflow run and pass the
  retained checksum check before upload.
- The TestPyPI and PyPI jobs are separate dispatch branches. A later PyPI dispatch is
  not a TestPyPI-to-PyPI promotion and rebuilds unless a future workflow explicitly
  accepts a retained prior-run bundle with a verified identity/digest record.

**Validation:**
```bash
# Verify package published
curl -s https://pypi.org/pypi/codex-ml/json | jq '.info.version'
# Expected: "0.0.0" (or your version)
```

---

## Step 7: Verify Installation from PyPI

**Objective:** Confirm published package is installable.

**Actions:**

1. **Create clean isolated test environment:**
 ```bash
 python -m venv /tmp/test-codex-ml
 source /tmp/test-codex-ml/bin/activate # On Windows: test-codex-ml\Scripts\activate
 ```

2. **Install from PyPI:**
 ```bash
 pip install codex-ml
 ```

3. **Test import:**
 ```bash
 python -c "import codex_ml; print(f'Version: {codex_ml.__version__}')"
 ```

4. **Expected output:**
 ```
 version: 0.1.0
 ```

  For standalone distributions, replace the project and import names accordingly:

  | Distribution | Install command | Import |
  |---|---|---|
  | `codex-cognitive-sdk` | `pip install codex-cognitive-sdk` | `codex_cognitive_sdk` |
  | `codex-contracts` | `pip install codex-contracts` | `codex_contracts` |
  | `codex-ml-evaluation` | `pip install codex-ml-evaluation` | `codex_evaluation` |
  | `codex-ml-lora` | `pip install codex-ml-lora` | `codex_lora` |
  | `codex-ml-telemetry` | `pip install codex-ml-telemetry` | `codex_ml_telemetry` |

5. **Clean up:**
 ```bash
 deactivate
 rm -rf /tmp/test-codex-ml
 ```

**Validation:**
- [ ] Package installs without errors
- [ ] Module imports successfully
- [ ] Version matches published version

---

## Phase 4: Security & Maintenance

### Step 8: Separate One-Time Upload Tokens from Active Publish Secrets

**Objective:** Revoke only temporary project-creation credentials; keep active publish
secrets available until a validated OIDC migration is complete.

**Actions:**

1. **Navigate to token management:**
 ```
 https://pypi.org/manage/account/token/ # pragma: allowlist secret
 ```

2. **Find token:** "Initial codex-ml upload"

3. **Click:** **"Options"** **"Remove token"**

4. **Confirm deletion:** Click **"Remove token"** in confirmation dialog

**Validation:**
- [ ] Initial-upload token no longer appears in the token list.
- [ ] The workflow still documents and supplies its active `PYPI_TOKEN` or
  `TEST_PYPI_API_TOKEN` until a hosted OIDC exchange has been proven.
- [ ] Active publish secrets are never removed solely because a local Trusted Publisher
guide or environment file exists.

---

### Step 9: Document Configuration in Repository

**Objective:** Preserve setup knowledge for future maintainers.

**Configuration Summary:**

- **Project:** codex-ml
- **Standalone Projects:** codex-cognitive-sdk, codex-contracts, codex-ml-evaluation, codex-ml-lora, codex-ml-telemetry
- **Workflow:** `.github/workflows/pypi-publish.yml`
- **Active authentication:** `PYPI_TOKEN` / `TEST_PYPI_API_TOKEN`
- **Attestation identity:** GitHub Actions `id-token: write` in the `attest` job only
- **Trusted Publisher status:** not established by repository evidence; verify the external PyPI/TestPyPI publisher and matching GitHub environment
- **Same-bundle scope:** retained artifacts within one workflow run; no cross-run TestPyPI-to-PyPI promotion
- **Owner:** @mbaetiong

**Publishing Process:**

1. **Manual:** Trigger via workflow_dispatch for `testpypi` or a release-tagged `pypi` run.
2. **Automatic:** Publish to PyPI on GitHub release publication after tag and provenance checks.
3. **Verification:** Validate the published wheel digest against the retained wheel; do not infer the sdist was promoted or byte-verified by index lookup.

**Troubleshooting:**

- **Error:** "Non-user identities cannot create new projects"
 - **Cause:** Project doesn't exist on PyPI
 - **Fix:** Follow Phase 1 of setup guide

- **Error:** upload authentication failed in the active workflow
  - **Cause:** Missing, expired, or insufficient `PYPI_TOKEN` / `TEST_PYPI_API_TOKEN`.
  - **Fix:** Rotate the applicable secret through the protected owner process; do not claim an OIDC failure unless the publish job is actually configured for Trusted Publishing.

- **Future OIDC error:** "Trusted publishing exchange failure" or audience mismatch
  - **Cause:** External publisher, workflow, or environment mismatch.
  - **Fix:** Verify exact case-sensitive PyPI/TestPyPI publisher values and a successful hosted exchange before removing token inputs.

---

## Phase 5: Publishing Assurance

### Step 10: Validate release artifact layout and tag/version matching

**Objective:** Ensure the workflow only publishes a single, correctly versioned wheel/sdist
pair for the selected distribution.

**Actions:**

1. **Build the distribution locally:**
   ```bash
   python -m build packages/cognitive_sdk --outdir /tmp/codex-cognitive-sdk-dist
   ```

2. **Validate the artifact pair and duplicate wheel protection:**
   ```bash
   python -m scripts.release.publishing_assurance validate-dist \
     --distribution codex-cognitive-sdk \
     --dist-dir /tmp/codex-cognitive-sdk-dist
   ```

3. **Verify release tags against the built version before publishing to PyPI:**
   ```bash
   python -m scripts.release.publishing_assurance validate-tag \
     --distribution codex-cognitive-sdk \
     --dist-dir /tmp/codex-cognitive-sdk-dist \
     --tag codex-cognitive-sdk-v0.1.0a1
   ```

4. **Install the wheel in a clean virtual environment to avoid source-tree shadowing:**
   ```bash
   python -m scripts.release.publishing_assurance install-wheel \
     --distribution codex-cognitive-sdk \
     --dist-dir /tmp/codex-cognitive-sdk-dist
   ```

**Validation:**
- [ ] Exactly one wheel found
- [ ] Exactly one source distribution found
- [ ] No duplicate wheel basenames or nested duplicates
- [ ] Release tag matches built version exactly
- [ ] Wheel installs successfully in an isolated virtual environment

---

### Step 11: Verify provenance attestations before upload

**Objective:** Confirm each wheel and source distribution has GitHub build provenance before
publishing.

**Actions:**

1. **Generate build provenance in the workflow using `actions/attest-build-provenance`.**

2. **Verify the attestation for the wheel and sdist using GitHub CLI:**
   ```bash
   gh attestation verify /tmp/codex-cognitive-sdk-dist/codex_cognitive_sdk-0.1.0a1-py3-none-any.whl \
     --repo Aries-Serpent/_codex_ \
     --signer-workflow Aries-Serpent/_codex_/.github/workflows/pypi-publish.yml \
     --source-ref refs/tags/codex-cognitive-sdk-v0.1.0a1
   ```

3. **Repeat for the source distribution or use the workflow helper:**
   ```bash
   python -m scripts.release.publishing_assurance verify-attestation \
     --distribution codex-cognitive-sdk \
     --dist-dir /tmp/codex-cognitive-sdk-dist \
     --repo Aries-Serpent/_codex_ \
     --signer-workflow Aries-Serpent/_codex_/.github/workflows/pypi-publish.yml \
     --source-ref refs/tags/codex-cognitive-sdk-v0.1.0a1
   ```

**Validation:**
- [ ] GitHub attestation exists for the wheel
- [ ] GitHub attestation exists for the source distribution
- [ ] Signer workflow matches `.github/workflows/pypi-publish.yml`
- [ ] Source ref matches the branch or release tag used to build the artifacts

---

## Additional Resources

### Official Documentation

- [PyPI Trusted Publishing Guide](https://docs.pypi.org/trusted-publishers/)
- [GitHub Actions OIDC Documentation](https://docs.github.com/en/actions/deployment/security-hardening-your-deployments/about-security-hardening-with-openid-connect)
- [PyPA Publish Action](https://github.com/pypa/gh-action-pypi-publish)
- [GitHub Artifact Attestations](https://docs.github.com/en/actions/security-guides/using-artifact-attestations-to-establish-provenance-for-builds)

### Related Repository Documentation

- [Release Process](../RELEASE_CHECKLIST.md)
- [Workflow Documentation](https://github.com/Aries-Serpent/_codex_/tree/main/.github/workflows)
- [Security Best Practices](../SECURITY_BEST_PRACTICES.md)

### Support

- **Questions:** Create GitHub Issue with `[PyPI]` tag
- **Security Issues:** Follow [Security Policy](../SECURITY.md)
- **Maintainer:** @mbaetiong

---

## Success Criteria

**Current workflow evidence:**
- [x] Active TestPyPI/PyPI publish jobs are documented as token-based.
- [x] Retained wheel/sdist checksums and build identity are verified before upload.
- [x] Release tag matches the selected artifact version.
- [x] Wheel and sdist provenance are verified before upload.
- [ ] A real publication and exact installed-artifact verification are captured for the intended environment.

**Future Trusted Publisher migration evidence:**
- [ ] External PyPI/TestPyPI publisher registration is owner-verified for every project.
- [ ] Matching protected GitHub environments are owner-verified.
- [ ] Publish jobs receive `id-token: write` and remove token password inputs in a reviewed change.
- [ ] A hosted OIDC exchange succeeds and records the same retained bundle identity.

**Same-bundle promotion evidence:**
- [x] Same-run build, validation, and publish download the same retained artifact names and checksums.
- [ ] A separate TestPyPI-to-PyPI promotion path exists and compares the original bundle digests.

Until the future checks are complete, the repository must not claim OIDC-only publishing or automatic cross-index promotion.

---

## Troubleshooting Guide

### Issue 1: "Publisher mismatch"

**Error:**
```
Trusted publishing exchange failure: Token request failed # pragma: allowlist secret
```

**Diagnosis:**
- Workflow environment name doesn't match PyPI configuration
- Repository or owner name mismatch

**Solution:**

1. **Check workflow environment:**
 ```bash
 grep -A2 "environment:" .github/workflows/pypi-publish.yml
 ```

2. **Compare with PyPI settings:**
 - Navigate to: `https://pypi.org/manage/project/codex-ml/settings/publishing/`
 - Verify all fields match exactly

3. **Update if needed:**
 - Either update workflow file OR update PyPI trusted publisher
 - Ensure case-sensitive match

---

### Issue 2: "Permission denied"

**Error:**
```
ERROR: You do not have permission to upload to codex-ml
```

**Diagnosis:**
- Trusted publisher not configured
- Wrong PyPI account

**Solution:**

1. **Verify PyPI login:**
 ```bash
 # Check who published last version
 curl -s https://pypi.org/pypi/codex-ml/json | jq '.urls[0].upload_time'
 ```

2. **Re-add trusted publisher:**
 - Follow Phase 2, Step 4 again
 - Ensure using correct PyPI account

---

### Issue 3: "Workflow not found"

**Error:**
```
Trusted publishing exchange failure: workflow not found
```

**Diagnosis:**
- Workflow file renamed or moved
- Incorrect workflow name in PyPI config

**Solution:**

1. **Check workflow filename:**
 ```bash
 ls -la .github/workflows/
 ```

2. **Update PyPI trusted publisher:**
 - Navigate to: `https://pypi.org/manage/project/codex-ml/settings/publishing/`
 - Remove old publisher
 - Add new publisher with correct workflow name

---

## Related Workflows

**TestPyPI Setup (Active Token Path or Future OIDC):**

If you want to test on TestPyPI first:

1. **Create a TestPyPI account:** https://test.pypi.org/account/register/
2. For current publishing, configure the `TEST_PYPI_API_TOKEN` secret through the
   protected owner process.
3. For a future OIDC migration, repeat the external publisher setup with
   `environment: testpypi` and verify the hosted exchange before removing the token.
4. Trigger the workflow with the `testpypi` environment selected.
5. Do not treat a successful TestPyPI upload as a retained bundle ready for automatic
   PyPI promotion; the current PyPI path is a separate dispatch.

---

## Verification Checklist

**Post-Setup Verification:**
- [ ] Can trigger workflow manually
- [ ] Workflow completes successfully
- [ ] Package appears on PyPI within 5 minutes
- [ ] Package installable via `pip install codex-ml`
- [ ] No secrets or tokens in repository
- [ ] Documentation committed to repo
- [ ] Team members can trigger workflow (if applicable)

---

## Maintenance Schedule

**Quarterly Review:**
- [ ] Verify trusted publisher still active
- [ ] Check for workflow action updates
- [ ] Review PyPI project permissions
- [ ] Test publish workflow

**After GitHub Repository Changes:**
- [ ] Repository renamed Update PyPI trusted publisher
- [ ] Workflow renamed Update PyPI trusted publisher
- [ ] Environment renamed Update PyPI trusted publisher

---

**Policy Compliance:**
- Follows `.codex/CODEBASE_AGENCY_POLICY.md`.
- Separates local token-mode evidence from hosted Trusted Publisher evidence.
- Requires protected owner handling for API-token secrets and external OIDC migration.
- Documents same-run artifact binding without claiming cross-run promotion.
- Maintenance and troubleshooting guidance are included.

---

**Status:** Current publish mode documented; hosted Trusted Publisher activation pending
**Generated:** 2026-02-10T08:00:00Z
**Author:** mbaetiong
**Next Review:** After the next publisher, environment, or publish-workflow change
