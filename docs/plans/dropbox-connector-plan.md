# Dropbox Connector for Alteryx: Upgrade and Release Plan

- **Date:** 2026-12-01
- **Status:** Approved for Phase 0
- **Repository:** [TheInformationLab/alteryx-custom-tools](https://github.com/TheInformationLab/alteryx-custom-tools) (public)
- **Replaces:** Alteryx Dropbox Connector v1.1.2 (Alteryx, Inc., Nov 2021; end of support from Designer/Server 2024.1)

## 1. Goal and success criteria

Ship maintained **Dropbox Input** and **Dropbox Output** tools as a `.yxi` installer, published from a new tool-collection repository.

The release is done when:

1. The tools install and run on Alteryx One (see section 5 for what "runs on Alteryx One" can mean), Alteryx Server and Designer Desktop 2026.1+.
2. Authentication is OAuth 2.0 with PKCE. Each user authorises their own Dropbox account. No app secret ships in the package, and no developer credentials are used at run time.
3. Credentials live only in DCM. No tokens are stored in workflow XML, tool config or logs.
4. Each release publishes a signed-off `.yxi`, a SHA-256 checksum, an SBOM and release notes, linked from a TIL page and the Alteryx Community.
5. Attribution to the original Alteryx connector is preserved (section 8).

## 2. Key decisions

| ID | Decision | Rationale |
|----|----------|-----------|
| D1 | Rebuild on `ayx-python-sdk` v2 with `ayx-plugin-cli`. Do not patch the old package. | The old package uses the retired `ayx_plugin_sdk 0.1b4` and Python 3.8, and its UI ships without source. Current tooling was proven to build on this machine. |
| D2 | Reuse the original Dropbox and file-parsing logic where it still fits. | It is Apache-2.0 licensed and already handles listing, wildcards, chunked upload and existing-file actions. |
| D3 | Use the official `dropbox` Python SDK (12.2.x) for API calls and token refresh. | It supports PKCE without a secret, the no-redirect flow and automatic refresh. That removes the old hand-written token code, which put secrets in URLs. |
| D4 | OAuth uses PKCE with the no-redirect flow, and the refresh token is stored in DCM. | Works the same on Desktop, Server and cloud, with no callback host to run. Dropbox refresh tokens do not expire or rotate, so DCM is only read at run time. |
| D5 | Ship TIL's Dropbox app key by default, and let users override it with their own app key in the DCM connection. | Community users get a one-click setup. Enterprises that restrict third-party apps can register their own app. It also covers the risk of the shared app being frozen (section 4). |
| D6 | Primary build targets Python 3.13 (Designer/Server 2026.1+). A Python 3.10 build (2024.1–2025.x) is made only if Phase 0 shows demand. | Alteryx: tools built for 3.10 do not run on 2026.1+, and 3.13 tools do not run on older versions. Each target doubles test effort. |
| D7 | Build environment is managed with uv. `pip` stays installed as a dev dependency. | Alteryx's own Python 3.13 upgrade guide uses uv. `ayx-plugin-cli` 1.4.0 hard-codes `sys.executable -m pip` when it bundles dependencies into the `.yxi`, so pip must be present in the uv environment. |
| D8 | v1 formats are CSV and XLSX, plus public shared-link download. YXDB is in v1 only if spike S4 passes. | The old YXDB code loaded an in-process engine module (`PyYXDBReader`) that out-of-process SDK v2 tools may not be able to use. |
| D9 | Drop the old "team admin acts as member" mode from v1. Each Business user links their own account and team spaces are handled with the path root header. | In v1.1.2, a Dropbox Business team admin could authorise the connector once for the whole team, then enter a team member ID to read or write that member's files without the member signing in (the `Dropbox-API-Select-User` / `Select-Admin` headers). That needs team-level scopes and team-admin consent, which is a barrier for community users and a large blast radius if a token leaks. It can return later if a customer needs central admin access. |
| D10 | New tool family and version line, starting at 1.0.0. | It can be installed alongside the old connector without clashing, and it does not imply it is an Alteryx release. |
| D11 | Dropbox Input and Dropbox Output ship as **separate `.yxi` packages**, versioned and released independently. Shared code lives in one local Python package bundled into both. | Decision of 2026-12-01. Users install only what they need. Both packages carry identical DCM schemas in the same namespace (see spike S2). |
| D12 | The repo is public, in the TheInformationLab GitHub organisation, named `alteryx-custom-tools`. | Decision of 2026-12-01. It is a collection repo, and Dropbox is its first tool. |
| D13 | TIL owns the Dropbox app. It may be registered under a personal account first and transferred to a TIL account before public release. | Decision of 2026-12-01. See section 4. |

## 3. Build tooling with uv

The CLI is managed entirely by uv. The one exception is that pip must exist inside the environment.

```toml
# pyproject.toml (repo root, dev environment only; not shipped)
[project]
name = "alteryx-custom-tools-dev"
version = "0"
requires-python = "==3.13.*"
dependencies = []

[dependency-groups]
dev = [
  "ayx-plugin-cli==1.4.0",
  "ayx-python-sdk==2.6.1",
  "click>=8.1,<8.2",   # typer 0.9.0 (pinned by the CLI) breaks on click 8.2+
  "pip",               # the CLI shells out to `python -m pip` when bundling the YXI
  "pytest", "pytest-cov", "ruff", "pip-audit", "pip-licenses", "cyclonedx-bom",
]
```

```powershell
uv sync                                   # creates .venv with Python 3.13 and locks versions in uv.lock
uv run ayx_plugin_cli create-yxi          # run inside a tool workspace
uv run pytest --cov
uv run pip-audit -r tools/dropbox/backend/requirements-thirdparty.txt
```

Notes:

- `ayx_plugin_cli` records the Python version of the interpreter it runs under in each tool's `manifest.json`. Building with the uv-pinned 3.13 produces a 2026.1+ package. A 3.10 build needs a second uv environment (`uv run --python 3.10 ...`).
- The CLI also calls the `ayx_python_sdk` executable by name, so commands must run through `uv run`, which puts `.venv\Scripts` on `PATH`.
- Removing pip completely would mean patching the CLI. Not worth it.

## 4. Dropbox app and OAuth

### Can we get a key that uses proper OAuth and never uses your credentials?

Yes. A Dropbox app registration gives you an **app key** that identifies the tool. With PKCE, each end user signs in to their own Dropbox in a browser and grants the tool access. Your account only owns the app registration, and your credentials are never involved at run time. Dropbox's OAuth guide puts "desktop apps that would need to ship the secret in binaries" and "open source applications" in the PKCE class, which is exactly this case.

### App registration

- **Owner:** TIL owns the app (D13). Starting under a personal account is acceptable:
  - The App Console has no self-service transfer. Dropbox staff transfer apps on request through an API support ticket opened from the account that currently owns the app (or by a team admin of that account's team).
  - Dropbox moderators state that a transfer does not change the app key or existing tokens, so users who have already linked the app are not affected.
  - An app has exactly one owner account; co-owners are not supported.
  - Source: Dropbox developer forum answers, not official documentation. Re-confirm in the support ticket.
  - **Action:** transfer to a TIL-controlled account (a shared mailbox, not an individual) before applying for production status and before the public release.
  - A Basic (free) account can register the app. The owner's account type was not found to matter.
- **Name:** must not contain "Dropbox", must not start with "drop", and must not use "DBX", "DB" or "DfB". Suggested: **"TIL Connector for Alteryx"**. Dropbox suggests adding "for Business" for business-focused apps.
- **Access type:** Scoped access, Full Dropbox (users read and write arbitrary paths).
- **Scopes (minimal):** `account_info.read`, `files.metadata.read`, `files.content.read`, `files.content.write`. No team scopes in v1 (D9).
- **OAuth settings:** PKCE (`code_challenge_method=S256`), `token_access_type=offline`, no redirect URI. Disable the implicit grant.

### Development and production status

| Stage | Limit | Action |
|-------|-------|--------|
| Development | Owner only, or up to 500 users after "Enable additional users" | Internal and beta testing |
| 50 linked users | 2-week window to get production approval, or new links are frozen | Apply as soon as beta use nears 50 |
| Production | Unlimited users | Review checks guideline compliance and minimal scopes. An app icon is needed on the Branding tab first. Dropbox will not review before 50 users. |

Mitigation for a freeze or a slow review: the bring-your-own app key option (D5) keeps existing customers working.

### Business accounts

- Business team members link the app to their own member account. No admin consent is needed for user scopes, unless the team admin has restricted third-party apps. Document this for customers.
- Team spaces: read `root_info.root_namespace_id` from `users/get_current_account` and send the `Dropbox-API-Path-Root` header so team folders resolve. Verify against a Business test account in Phase 0.

### Sign-in flow in the tool

1. The user clicks **Connect to Dropbox** in the tool's settings (or in the DCM connection). The UI generates a PKCE verifier and opens the Dropbox authorise URL (`token_access_type=offline`, no redirect).
2. Dropbox shows an authorisation code. The user pastes it back into the tool.
3. The UI exchanges the code (with the verifier, no secret) for a refresh token and saves it into a DCM connection.
4. At run time the backend reads the DCM connection and refreshes a short-lived access token in memory. Nothing is written back.

Fallback if the UI cannot create DCM connections (spike S3): a "Get refresh token" helper in the UI shows the token once, and the user pastes it into **File > Manage Connections**.

## 5. Platform support and DCM

Initial findings came from help.alteryx.com; Spike S1 tested Designer Desktop 2026.4 and Alteryx One Workspace Execution in Dec 2026 ([s1-alteryx-one.md](../spikes/s1-alteryx-one.md)). Alteryx Server remains documented only and still needs checking in Phase 0.

| Platform | Python 3.13 build | How the tool gets there | Status |
|----------|-------------------|-------------------------|--------|
| Designer Desktop 2026.1+ (including Alteryx One-licensed Designer) | Yes | User opens the `.yxi` | Proven on Designer 2026.4 (S1a/S1b) |
| Alteryx One **Workspace Execution** (formerly Cloud Execution for Desktop) | Yes (2026.4 tested) | Workspace admin uploads the `.yxi` under **Environment Customization** (installs machine-wide in `C:\ProgramData\Alteryx\Tools\` on Windows Server 2022 nodes). | **Not supported yet** for DCM-backed tools (S1b, 2026-12-04). S1a passed (SDK v2/AMP tools install and run under EC, and Dropbox hosts are reachable), but S1b failed on access: EC does not register custom `DcmSchemas` with Alteryx One, and sync drops **Allow connection for SDK**. |
| Alteryx Server 2026.1+ | Yes | Admin installs the `.yxi` for all users on every worker and UI node, then restarts AlteryxService | Documented |
| Designer/Server 2024.1–2025.x | No (needs a 3.10 build) | As above | Only if D6 is approved |
| Alteryx Marketplace | n/a | Needs Alteryx Partner status, security scans, a support contact and docs | Optional channel |

### Alteryx One (Spike S1 findings)

- **S1a (2026-12-03, passed):** An SDK v2 `.yxi` built for Python 3.13 installs through Environment Customization (`Success`, version `--`), runs under AMP on a Windows Server 2022 container (`CEFD_DESKTOP`, `2026.4` engine), and reaches `api.dropboxapi.com` and `content.dropboxapi.com` over HTTPS without Data Bridge. Removing the EC resource removes the tool from nodes.
- **Workflows:** `.yxzp` packages saved from Designer (with the main workflow filename in the zip comment) run in Alteryx One; workflows with dependencies still require `.yxzp` in Designer 2026.4.
- **S1b (2026-12-04, failed on access):** DCM connections sync via Alteryx Links with the same ID (`c.cid.<GUID>`) once the local DCM store has no orphaned shared connections (which break **Synchronize** globally and make save-time sync fail silently). However, EC does not register `DcmSchemas` with Alteryx One's DCM service, so synced custom-type connections appear broken (`Technology: Unknown`), cannot be edited, and lose **Allow connection for SDK**. The node's lookup is refused with `Access denied.` (no `errorCode`).
- **Scope and error handling:** List Alteryx One Workspace Execution as **not supported yet** for DCM-backed tools and re-test on each Alteryx One release. **The DCM upload / custom-schema support for SDK tools in Alteryx One needs Alteryx clarification and fixing** — open questions for the Alteryx Development team are tracked in [s1-alteryx-dev-questions.md](../spikes/s1-alteryx-dev-questions.md). In the real tools, raise a tool error on any DCM lookup error (otherwise Alteryx One marks the job as succeeded) and map `Access denied.` / `404` to clear user messages.

### Server requirements

- Workflow Run Mode: **Unrestricted** (documented for the legacy SDK; verify for v2).
- Server DCM setting **SDK Tools Support** must be `Allow` (and the connection's **Allow in SDKs** flag enabled on Server, because it does not sync from Designer) or `AllowAll`. Changing it needs a Server restart.
- Connections allowed for SDK use cannot be shared for collaboration, only via **Share to Run on Server Only**. Share them with the schedule owner and the Run As account.
- Customer admins need a one-page Server and Alteryx One admin guide (Phase 8 deliverable).

### DCM design

- **Namespace:** `tildropbox` (via `--dcm-namespace`; schemas packaged from `DcmSchemas/`).
- **Data source** `tildropbox.dropbox`: `appKey` (defaults to the TIL app key, editable for bring-your-own), and optional `pathRoot` (`home` or `team`).
- **Credential** `tildropbox.oauth-tokens`: `secrets.refreshToken.value` (sensitive, required), `parameters.accountEmail` (display only).
- **Connection** `tildropbox.dropbox-oauth`: links the data source and credential. `auth.type=oauth`.
- **Backend:** `provider.dcm.get_connection(connection_id)`. Installed SDK 2.6.1 is synchronous, while the published DCM example shows a callback signature. Code against the installed SDK and confirm the returned dictionary shape in spike S2.
- **Admin settings users must know about:**
  - DCM **SDK (Gallery) Tools** must be `Allow` (then tick **Allow connection for SDK** on the credential) or `AllowAll`. `Deny` blocks the tool completely.
  - DCM modes `DCM Only` and `DCM Enforced` are compatible, because the tool only uses DCM.
- **Error handling:** Raise a tool error on any DCM error (do not emit a record and succeed), and do not depend on `errorCode` being present (`Access denied.` omits it).

## 6. Repository layout (tool collection)

```text
alteryx-custom-tools/              # github.com/TheInformationLab/alteryx-custom-tools (public)
├─ pyproject.toml  uv.lock  .python-version (3.13)
├─ packages/
│  └─ dropbox-core/                # shared Python package: dbx_client, parsers, composers, DCM schema source
├─ tools/
│  ├─ dropbox-input/               # one ayx_plugin_cli workspace = one downloadable .yxi
│  │  ├─ ayx_workspace.json
│  │  ├─ backend/ayx_plugins/dropbox_input.py
│  │  ├─ backend/requirements-local.txt   # -> ../../packages/dropbox-core
│  │  ├─ backend/tests/
│  │  ├─ ui/DropboxInput/
│  │  ├─ DcmSchemas/               # generated copy of packages/dropbox-core schemas
│  │  ├─ configuration/
│  │  └─ LICENSE (Apache-2.0)  NOTICE  CHANGELOG.md  README.md
│  └─ dropbox-output/              # same layout, ui/DropboxOutput
├─ scripts/build.ps1               # sync DCM schemas, build one or all tools, write SHA256SUMS, SBOM, third-party notices
├─ docs/
│  ├─ plans/                       # this plan
│  └─ ...                          # install, DCM setup, Server and Alteryx One admin guide, troubleshooting
└─ .github/workflows/
   ├─ ci.yml                       # windows-latest: uv sync, ruff, pytest (80% coverage), pip-audit, npm audit, build yxi
   └─ release.yml                  # on tag <tool>-v*: build that tool, checksum, SBOM, attach to GitHub Release
```

- One `ayx_plugin_cli` workspace per downloadable package (D11). `create-yxi` packages every tool in a workspace, so separate downloads need separate workspaces.
- Shared code is not duplicated. `dropbox-core` is a local package listed in each backend's `requirements-local.txt` and bundled into both `.yxi` files.
- DCM schemas have a single source in `dropbox-core`. The build script copies them into each workspace, and CI fails if the copies drift.
- Tags are per tool (`dropbox-input-v1.0.0`, `dropbox-output-v1.0.0`), so each tool in the collection releases independently.
- Git and the GitHub CLI are used. The repo is not Graphite-managed.
- Changes after the initial commit go through pull requests to `main`.

## 7. Phased delivery

Estimates are rough and assume one developer. Phase 0 can change the scope.

### Phase 0: spikes and go/no-go (about 3 days)

| Spike | Question | Exit evidence |
|-------|----------|---------------|
| S1 | Does an SDK v2 `.yxi` run on Alteryx One Workspace Execution via Environment Customization, with a DCM connection synced through Alteryx Links? (section 5) | The template tool, then a DCM-reading tool, executed from a `.yxzp` in Alteryx One. **Done (2026-12-04):** S1a passed; S1b failed on custom DCM access. Workspace Execution is "not supported yet" for v1. |
| S2 | Custom DCM schema plus connection picker plus `get_connection` on Desktop, then on Server with a shared or synced connection. Also: two separately installed packages registering identical schemas in the same DCM namespace do not conflict, in either install order. | Workflow runs with secrets from DCM and nothing in the workflow XML. One connection works in both tools. |
| S3 | Can the tool UI create or update a DCM connection (PKCE sign-in in the UI)? | Working prototype, or switch to the fallback in section 4 |
| S4 | YXDB read and write from an out-of-process SDK v2 tool | Working round trip, or YXDB moves out of v1 |
| S5 | Development Dropbox app with personal, Business member and team-space accounts | Listing, download and upload work for all three |

Deliverable: a platform support matrix and a go/no-go note.

### Phase 1: repo and pipeline (about 1 day)

uv workspace, tool workspace scaffold, CI on `windows-latest`, build script, pre-commit (ruff, secret scan), branch protection.

### Phase 2: Input backend (about 2–3 days)

`dbx_client` wrapper (refresh, path root, retries and rate limits, proxy), list and wildcard, file and folder download, shared-link download, CSV/XLSX parsing from the original code, metadata to pyarrow, and clear error messages. Tests use a Dropbox test double that rejects what the real API rejects.

### Phase 3: Output backend (about 2 days)

Upload sessions for files over 150 MB, existing-file actions (overwrite, append, rename, abort), CSV/XLSX writers, and file name from field.

### Phase 4: UIs (about 3–4 days)

React template from the CLI: DCM connection picker, Connect to Dropbox (PKCE), path and wildcard inputs, format options, validation. English only in v1, with i18n keys ready.

### Phase 5: security and quality (about 1–2 days)

- `security-reviewer` and `code-reviewer` passes.
- `pip-audit`, `npm audit`, SBOM (CycloneDX), third-party licence notices.
- Checks that tokens never reach logs, tool config or exceptions.
- Test coverage of at least 80%.

### Phase 6: platform test matrix (about 2–3 days)

| Platform | Cases |
|----------|-------|
| Designer 2026.x | Personal and Business accounts, team space, proxy and PAC, large files, DCM Optional / Only / Enforced |
| Alteryx Server 2026.x | Scheduled run, run-as account, DCM sync, SDK access Allow / AllowAll |
| Alteryx One | **Not supported yet in v1** (S1b failed on custom DCM access; Alteryx One-licensed Desktop is covered under Designer 2026.x). Re-test Workspace Execution on new Alteryx One releases for EC schema registration and cloud SDK access. |
| Designer/Server 2024.1–2025.x | Only if a Python 3.10 build is approved (D6) |

### Phase 7: Dropbox production approval (runs alongside)

Add the icon and branding, then apply once beta users approach 50. Track the 2-week window.

### Phase 8: release (about 1 day)

- Dropbox Input 1.0.0 and Dropbox Output 1.0.0, each as its own GitHub Release with its `.yxi`, `SHA256SUMS`, SBOM, release notes and install guide.
- TIL page with a download link and checksum.
- Alteryx Community post linking the release, with a short demo workflow.
- Optional Alteryx Marketplace submission if TIL's partner status allows. Not verified.

### Phase 9: maintenance

- Quarterly dependency refresh and `pip-audit`.
- Watch for Alteryx Python runtime changes (the next major bump needs a rebuild) and Dropbox API changes.
- Issues handled through GitHub Issues.

**Total:** roughly 3–4 weeks elapsed, including testing and review, before Dropbox production approval.

## 8. Licensing and attribution

- **Original code:** Apache-2.0, © 2020 Alteryx, Inc. Keep the licence text and the headers in reused files, add a "Modified by The Information Lab, 2026" line, and include a `NOTICE` file. The `NOTICE` names the original work ("Alteryx Dropbox Connector v1.1.2, © 2020 Alteryx, Inc.") and summarises the changes.
- **In the tool:**
  - `Config.xml` Author/Company: The Information Lab.
  - Description: "Based on the Alteryx Dropbox Connector v1.1.2 (© 2020 Alteryx, Inc., Apache-2.0)."
  - The same attribution appears in the UI's About/help link and in the README Acknowledgements.
  - No "Alteryx, Inc." authorship and no implication of Alteryx support.
- **Bundled SDK:** `ayx-python-sdk` is under the Alteryx SDK and API License Agreement. Confirm it allows redistribution inside a public `.yxi` (normal practice, but read the terms before public release).
- **Third-party packages:** ship `THIRD_PARTY_NOTICES` generated from the bundled `site-packages`.
- **Dropbox branding:**
  - Do not imply endorsement or partnership. Say the tool "uses the Dropbox API".
  - Use our own tool icon rather than the Dropbox logo, unless it follows brand.dropbox.com rules.
  - Tool names "Dropbox Input" / "Dropbox Output" identify the integration, which the branding guide allows. The app name follows the rules in section 4.

## 9. Risk register

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|-----------|
| SDK v2 tools do not run in Alteryx One Workspace Execution (AMP or customization limits) | Realised (S1b, DCM) | High | S1a proved SDK v2/AMP tools run under EC, but S1b proved EC does not register custom DCM schemas and sync drops **Allow connection for SDK**. Fallback applied: Designer Desktop (including Alteryx One-licensed Desktop) and Server only; Workspace Execution listed as "not supported yet". |
| DCM UI APIs (create or select a connection) are undocumented or unstable | Medium | Medium | Spike S3; manual DCM fallback |
| Dropbox freezes the app at 50 users before production approval | Medium | High | Apply early; bring-your-own app key option |
| Server admins set DCM SDK access to Deny | Medium | Medium | Admin guide; clear error message |
| YXDB not possible out of process | Medium | Low | CSV/XLSX in v1 |
| Pre-2026.1 Servers in the community | High | Medium | Decide on a 3.10 build in Phase 0 |
| `ayx-plugin-cli` dependency drift (click/typer) | Medium | Low | Lock with uv; pinned in CI |

## 10. Decisions log and open questions

Decided 2026-12-01:

- Public repo `TheInformationLab/alteryx-custom-tools` (D12).
- TIL owns the Dropbox app; a personal account may be used to start, then transferred (D13).
- Separate Input and Output packages (D11).
- Team-admin "act as member" mode is out of v1 (D9).

Decided 2026-12-04 (Spike S1):

- v1 targets Designer Desktop (including Alteryx One-licensed Desktop) and Alteryx Server only; Alteryx One Workspace Execution is listed as "not supported yet" until Alteryx clarifies or fixes EC custom DCM schema registration and SDK access ([s1-alteryx-dev-questions.md](../spikes/s1-alteryx-dev-questions.md)).

Still open:

1. Must v1 support Designer/Server 2024.1–2025.x (Python 3.10 build), or only 2026.1+? (D6)
2. Licence for the repository as a whole. Apache-2.0 matches the derived Dropbox code; to be confirmed by TIL.
3. Which TIL-controlled Dropbox account receives the app transfer?
4. ~~Which Alteryx One workspace with admin rights can be used for spike S1?~~ Resolved: tested on an Enterprise sandbox workspace with admin rights in S1 (2026-12-03/04).
