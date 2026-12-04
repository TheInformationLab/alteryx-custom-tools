# Spike S2: custom DCM schemas, connection picker and `get_connection` (Desktop stage)

- **Date:** 2026-12-03
- **Issue:** [#2](https://github.com/TheInformationLab/alteryx-custom-tools/issues/2). S3 ([#3](https://github.com/TheInformationLab/alteryx-custom-tools/issues/3)) will extend the same probe UI.
- **Plan:** [dropbox-connector-plan.md](../plans/dropbox-connector-plan.md), decision D11 and sections 5 and 6.
- **Code:** [`spikes/s2-dcm-probe/`](../../spikes/s2-dcm-probe/README.md)
- **Status:** R1 and M1 to M4 passed in Designer on 2026-12-03, answering questions (a) to (d) for identical schemas. M5 and M6 (mismatched schemas) ran too. M7 (negative test) failed cleanly as expected. M8 (clean-up) completed on 2026-12-04 after S1b finished.
- **Scope:** Designer 2026.4 Desktop only. Server is a later stage.

## 1. Questions

| ID | Question |
|----|----------|
| a | Do custom `tildropbox` DCM schemas install from a `.yxi`? |
| b | Does the tool UI's connection picker select a `tildropbox.dropbox-oauth` connection? |
| c | Does the backend get the secret through `get_connection`, with nothing secret in the workflow XML or the logs? |
| d | Does one connection work in two separately installed packages that register identical schemas in the same namespace, in either install order? |

## 2. Findings carried over from the research

Evidence labels: **[Observed-AYX]** seen in tools Alteryx ships, read as data; **[SDK-src]** read in the `ayx-python-sdk` 2.6.1 or `ayx-plugin-cli` 1.4.0 wheels; **[Binary]** a string in a Designer 2026.4 binary; **[Inference]** needs this spike to confirm.

### Schema files and IDs

- A tool ships schemas in its install folder as `DcmSchemas/{DataSources,Credentials,Connections}/*.json` [Observed-AYX].
- A schema's ID is `<DcmNamespace>.<file stem>`. For example, `DataSources/dropbox.json` in namespace `tildropbox` is `tildropbox.dropbox` [Observed-AYX + Inference].
- The namespace comes from the tool's `<Tool>_<ver>Config.xml` at `AlteryxJavaScriptPlugin/Properties/MetaInfo/DcmNamespace`. The CLI writes it from `create-ayx-plugin --dcm-namespace` [SDK-src]. DCM rejects a plugin with an empty namespace [Binary].
- Schemas are not copied to a central registry. DCM scans each installed tool folder's `DcmSchemas` [Binary].
- A connection schema references its data source and credential schemas by full ID (`"dataSource": "tildropbox.dropbox"`, `"extends": "tildropbox.oauth-tokens"`) [Observed-AYX].
- Alteryx's own tools never register the same schema ID from two packages. Their Input/Output pairs use different namespaces. Whether duplicates load cleanly is unknown, which is question (d) [Observed-AYX].

### Packaging with ayx-plugin-cli 1.4.0 [SDK-src]

- The CLI packages schemas from **`DcmSchemas/<ToolClass>_<version with underscores>/`** in the workspace, for example `DcmSchemas/TilDcmProbeA_1_0/`, into `<ToolClass>_<ver>/DcmSchemas/` in the `.yxi`.
- It copies them only if that folder exists, and otherwise builds silently without schemas. After a version bump the folder name changes, so a stale folder name ships a `.yxi` with no schemas.

### Backend [SDK-src + Observed-AYX]

- In the PluginV2 template, `provider.dcm.get_connection(connection_id, callback)` is **asynchronous**. It queues a request and later calls the callback on an executor thread with a plain `dict`. Request it in `__init__` and wait for it in `on_complete`. Skip it when `provider.environment.update_only` is true.
- Errors do not raise. The dict then carries `errorCode`, `message` and `dcme_exception`.
- Expected shape, from the parsers in Alteryx's tools (not a published contract):
  `dataSource.{host, parameters.<name>}` and `credentials.<role>.{parameters.<name>, secrets.<name>.value}`.
  For this schema the secret is at `credentials.oauthTokens.secrets.refreshToken.value`.
- ~~`credentials` is absent when the connection does not have **Allow connection for SDK** ticked (with DCM SDK access mode `Allow`).~~ **Corrected by M7:** the whole call is refused. The callback gets an error dict `{dcme_exception, detail, message: "Access denied."}` with no `errorCode` and no connection data.
- Known variants that the parser tolerates: PascalCase keys, a base64 JSON blob under `data`.

### UI [Observed-AYX]

- Designer's JS bridge takes `window.Alteryx.JsEvent(JSON.stringify({Event, ...payload, callback}))`.
- `SetupConnection` with `{body: {dataSourceSchemaFilter: {title, value: 'tildropbox*'}}}` opens Designer's own connection dialog, filtered by schema-ID prefix. The response body carries the chosen connection's `objectId`.
- Store the choice as `<Connection DcmType="ConnectionId">id</Connection>`. In the react-comms model that is `Configuration.Connection = {'#text': id, '@DcmType': 'ConnectionId'}`.
- `DcmRestCall GET /v2/connections/<id>` with `fetchMode.SecretValues` returns secret values to the UI. UI code must never log or render a DCM response. One shipped Alteryx tool logs whole connection objects to the console. Do not copy that.

## 3. Plan corrections

These apply to plan section 5 ("DCM design") and section 6.

1. **Backend:** replace "Installed SDK 2.6.1 is synchronous" with: "`PluginV2` / `AMPProviderV2` `provider.dcm.get_connection(id, callback)` is asynchronous. Request it in `__init__` and wait for it in `on_complete` with a timeout. Errors arrive in the callback dict and do not raise."
2. **Schema location:** replace "packaged from `DcmSchemas/`" with "packaged from `DcmSchemas/<ToolClass>_<version>/`". `scripts/build.ps1` must copy the shared schemas into that versioned folder. CI must unzip each `.yxi` and assert the schemas are present, which also catches the version-bump gotcha. `spikes/s2-dcm-probe/scripts/build_probes.py` does both.
3. **Refresh token:** the probe makes `secrets.refreshToken.value` optional (`required: false`) so that S3 can create a connection before sign-in. The plan says "required". S3 decides.
4. **Connection attributes:** the plan lists `auth.type=oauth`. The probe's connection schema has no `attributes`, matching the simplest shipped example. Add `auth.type` only if S2 or S3 shows a need, because Alteryx's own OAuth schemas pair it with vendor-specific attributes that Designer may act on.

## 4. New findings from building the probes

| Finding | Consequence |
|---------|-------------|
| The build used **CPython 3.13.16** from uv, the same patch version as Designer 2026.4's embedded Python. Toolchain: ayx-plugin-cli 1.4.0, ayx-python-sdk 2.6.1, Node 24.5. The generated `manifest.json` says `"version": "3.13"`. | Matches D6. Recorded per build in `dist/<set>/build-info.json`. |
| A local Python package listed in `backend/requirements-local.txt` (`../../shared/dcm_probe_core`) is bundled into the `.yxi` `site-packages`. | Confirms the plan's `dropbox-core` approach. |
| The CLI pip-installs each `requirements-local.txt` line **without checking the result**. | The build must assert that shared modules are in the `.yxi`. The probe build does. |
| **A built `.yxi` contains the builder's absolute paths**: compiled `.pyc` files and `direct_url.json` in every bundled package record the build folder, including the Windows user name. | Release builds must run in CI or a neutral folder, and the release check should scan the `.yxi` for the build path. Add to Phases 1 and 5. |
| Third-party versions inside the `.yxi` float between builds. Two builds a day apart bundled different `xmltodict` patch versions, because `requirements-thirdparty.txt` pins only the SDK. | Release builds need a constraints file generated from the uv lock. |
| Each `.yxi` is about 96 MB, mostly pandas, numpy and pyarrow pulled in by the SDK. A build takes several minutes per tool. | Users of both Dropbox tools download about 190 MB. Note in release docs. |
| `create-ayx-plugin` still prompts interactively when flags are given, and `sdk-workspace-init` writes `backends\requirements-*.txt` paths into `ayx_workspace.json` while creating `backend\`. The build reads `backend\` and works. | Script the CLI with piped answers. Cosmetic. |
| The CLI UI template's `tsconfig.json` includes only `custom.d.ts`, so webpack does not type-check `src/`. | CI should run `tsc --noEmit --strict` on the UI source. The probe UI passes it. |
| `@alteryx/react-comms` has a built-in `Secrets` mechanism that stores encrypted values in the tool's XML. | Never use it for Dropbox tokens. DCM only. |

## 5. What the probes do

Source: [`spikes/s2-dcm-probe/`](../../spikes/s2-dcm-probe/README.md).

- **Schemas** (one source, `shared/schemas/`, copied into both packages):
  - data source `tildropbox.dropbox`: `host` (default `api.dropboxapi.com`), `parameters.appKey`, `parameters.pathRoot`;
  - credential `tildropbox.oauth-tokens`: `secrets.refreshToken.value` (sensitive, optional), `parameters.accountEmail`;
  - connection `tildropbox.dropbox-oauth`: data source plus credential role `oauthTokens`.
- **Packages:** `TilDcmProbeA` and `TilDcmProbeB`, separate CLI workspaces and separate `.yxi`, both `--dcm-namespace tildropbox`, in the Designer category **TIL Spikes**.
  - `dist/identical/`: A 1.0 and B 1.0 with byte-identical schemas.
  - `dist/mismatch/`: B 1.1, whose data source title ends with `[B 1.1 variant]` and which adds an optional field "Variant marker (B 1.1 only)". The title shows which copy Designer loaded.
- **UI:** **Select DCM connection** (calls `SetupConnection` with filter `tildropbox*` and stores only the ID), **Clear**, and **Check DCM settings** (shows `DcmMode`, `SdkAccessMode` and which DCM events Designer advertises). It shows response key names and status codes only.
- **Backend:** one output record per run with `tool_name`, `connection_id_present`, `response_received`, `has_credentials`, `secret_found`, `secret_length`, `secret_sha256_12`, `error_code`, `error_message` and `shape` (sorted key paths with value types, no values).
- **Headless check (`scripts/s2_check.py`):**
  - `new-marker` writes a random 54-character test value to the gitignored `.local/marker.txt`. It refuses to overwrite.
  - `run` fills `workflows/s2_probe.template.yxmd` (each probe → Output Data CSV) with the connection ID, runs it with `%LOCALAPPDATA%\Alteryx\bin\AlteryxEngineCmd.exe`, and checks each record against the marker's length and hash. For the run it points the engine's `TEMP` at the run folder and sets `AYX_SDK_VERBOSE=1`, so that temp files and debug logs are caught by the scan.
  - The leak scan searches for the marker as UTF-8, UTF-16 and base64 in: the run folder (rendered workflow, CSV output, engine console output, engine temp files), the saved workflow, `%LOCALAPPDATA%\Alteryx\Log\`, `%LOCALAPPDATA%\Alteryx\*.log`, `%LOCALAPPDATA%\Alteryx\ErrorLogs\` and `%TEMP%\Engine_*`. It reports file names only, never matching content.
  - `scan` runs the leak scan alone, for example after a Designer session.

### Verified offline (2026-12-03)

- `uv run pytest`: 104 tests pass (redaction and parsing, plugin with an asynchronous fake DCM whose signature is checked against the SDK's, marker scan, workflow rendering, `.yxi` verification).
- `uv run ruff check .` and `ruff format --check .` pass. The UI passes `tsc --noEmit --strict`.
- All three `.yxi` build, and each passed the unzip check (schemas byte-equal to source, namespace, version, shared modules, UI and `main.pyz` present).
- The template's Output Data path was checked by running it through `AlteryxEngineCmd` with Text Input tools in place of the probes. The probe nodes' own XML can only be checked once the probes are installed.

## 6. Human runbook

Roles: **H** = human at Designer; **A** = agent or human running the scripts from `spikes/s2-dcm-probe` in a terminal. Designer must be closed before installing or uninstalling.

### Prerequisites

- Designer 2026.4 with DCM SDK access mode `Allow` or `AllowAll` (Options > User Settings or System Settings > DCM). Do not change it for this spike; record what it is.
- Builds: `uv sync`, `npm ci` in both `ui/` folders, then `uv run python scripts/build_probes.py` (see the spike README).

### Uninstalling a probe

There is no uninstaller for a `.yxi`. Close Designer, then delete the tool folder: `%APPDATA%\Alteryx\Tools\TilDcmProbeA_1_0` (and likewise for B) for a user install, or the same folder under the all-users Tools directory if it was installed for all users. Deleting a probe does not delete the DCM connection.

### R1. First install and connection (questions a, b, c)

1. **A:** `uv run python scripts/s2_check.py new-marker`. Then copy the marker without displaying it: `Get-Content -Raw .local\marker.txt | Set-Clipboard`.
2. **H:** Install `dist\identical\TilDcmProbeA_1_0.yxi` (double-click, accept). Restart Designer. Record any DCM or schema error dialog.
3. **H:** File > Manage Connections > Add data source. Check that **TIL Dropbox (S2 probe)** is listed. Create it, keeping the default host.
4. **H:** Add a credential of type **TIL Dropbox OAuth tokens (S2 probe)**. Paste the marker into **Refresh token**. Leave the email blank or use a dummy. Tick **Allow connection for SDK**. Link it to the data source to create the connection.
5. **H:** New workflow. From **TIL Spikes**, drop **TilDcmProbeA**. Click **Check DCM settings** and record the three lines. Click **Select DCM connection**, pick the connection, and confirm that the UI shows a connection ID. Record the "body keys" line.
6. **H:** Save the workflow as `%USERPROFILE%\Documents\s2_pick.yxmd`.
7. **A:** `uv run python scripts/s2_check.py run --from-workflow "%USERPROFILE%\Documents\s2_pick.yxmd" --probes A`. Copy the `shape` from the run's `report.json` into section 8.
8. **H** (optional): run the workflow in Designer, then **A:** `uv run python scripts/s2_check.py scan --from-workflow "%USERPROFILE%\Documents\s2_pick.yxmd"`. This catches anything Designer writes during an interactive run.

### R2. Install-order matrix (question d)

Use the same connection and the same saved workflow throughout. After each install change, restart Designer, open Manage Connections and the saved workflow, and record what you see.

| Case | Install state (Designer closed while changing) | H checks | A runs |
|------|------------------------------------------------|----------|--------|
| M1 | A 1.0 installed (from R1), then install B 1.0 | One **TIL Dropbox (S2 probe)** data source type. Drop **TilDcmProbeB** into `s2_pick.yxmd`, select the **same** connection, save | `run --from-workflow ... --probes AB` |
| M2 | Uninstall both. Install B 1.0, then A 1.0 | As M1; the existing connection still appears in both pickers | `run --from-workflow ... --probes AB` |
| M3 | Uninstall A only (B 1.0 remains) | Connection still listed and pickable in B | `run --from-workflow ... --probes B` |
| M4 | Reinstall A 1.0; uninstall B only | As M3 for A | `run --from-workflow ... --probes A` |
| M5 | Mismatched: uninstall both. Install A 1.0, then `dist\mismatch\TilDcmProbeB_1_1.yxi` | Which data source title shows (with or without `[B 1.1 variant]`)? Is "Variant marker" shown when editing the data source? Any error? Re-pick in B if Designer drops it | `run --from-workflow ... --probes AB --b-version 1.1` |
| M6 | Mismatched, reverse order: uninstall both. Install B 1.1, then A 1.0 | As M5 | As M5 |
| M7 | Negative: identical set, both installed. Untick **Allow connection for SDK** on the credential | — | `run ... --probes AB`. Expected result: FAIL with `has_credentials is not true`, a clean error and no crash. Re-tick afterwards |
| M8 | Clean-up | Uninstall both probes. Delete the S2 connection, credential and data source in Manage Connections | `scan` once more |

If Designer has a log file open, the scan reports it as "unreadable". Close Designer and run `scan` again.

## 7. Pass and fail criteria

| Q | Pass | Fail |
|---|------|------|
| a | After install and restart, no DCM or schema error. **TIL Dropbox (S2 probe)** is offered as a data source type, and the credential and connection can be created with it. (The `.yxi` containing the schemas is already checked by the build.) | Error dialog, or the type is missing |
| b | **Select DCM connection** opens Designer's dialog showing only `tildropbox` connections, and the UI then shows an ID. The `run` output reports the saved probe's `DcmType='ConnectionId'` and `config elements=['Connection', 'Secrets']`, where `Secrets` is empty (see section 8). | No dialog, a dialog listing other connection types, no ID stored, a non-empty `Secrets` element, or any other element in the tool's configuration |
| c | `run` prints `PASS` for each probe: `response_received`, `has_credentials` and `secret_found` are true, `secret_length` is 54, and `secret_sha256_12` matches the marker. The leak scan finds the marker in **zero** files and reports no unreadable files. In M7, the run fails cleanly with `has_credentials` false. | Hash mismatch, timeout, crash, or the marker in any scanned file |
| d | M1 to M4 each meet (c) with the same connection ID, Manage Connections shows a single **TIL Dropbox (S2 probe)** data source type, and there is no error dialog. | Any of M1 to M4 fails, a duplicate type appears, or an error dialog |
| d (informational) | M5 and M6: record which copy won. Pass if there is no error and the existing connection still works in both tools | If the winner depends on install order or an error appears, mandate byte-identical schemas in both packages (CI drift check) and "upgrade both tools together", or fall back to one schema-owning package (research section 1.4) |

## 8. Results

Fill in one row per case. Leave the "Shape" box for the key paths that R1 step 7 records.

| Case | Date | Designer version | DCM mode / SDK access | Result (PASS/FAIL) | Same connection ID? | Data source title shown | Leak scan | Notes |
|------|------|------------------|-----------------------|--------------------|---------------------|-------------------------|-----------|-------|
| R1 | 2026-12-03 | 2026.4.0.24908 | `Only` / `Allow` | PASS | n/a (first pick) | TIL Dropbox (S2 probe) | 158 files, no marker, none unreadable (Designer closed) | No error dialog on install. `SetupConnection` returned 200. Probe A: `response_received`, `has_credentials` and `secret_found` true, hash matches the marker. The first run with Designer open reported one locked file (`GUITempLock` in an engine temp folder); the rerun with Designer closed was clean. |
| M1 | 2026-12-03 | 2026.4.0.24908 | `Only` / `Allow` | PASS | Yes | TIL Dropbox (S2 probe) | 160 files, no marker, none unreadable | A 1.0 then B 1.0. No error dialog. Manage Connections shows one connection. Picked in B from the same filtered dialog; B also saved an empty `Secrets` element. A and B both passed with matching hashes. The saved workflow held only B; the script ran both from the template. |
| M2 | 2026-12-03 | 2026.4.0.24908 | `Only` / `Allow` | PASS | Yes | TIL Dropbox (S2 probe) | 161 files, no marker, none unreadable | Both uninstalled, then B 1.0 then A 1.0. No error dialog. The existing connection survived uninstall and reinstall and is listed once, with Technology **TIL Dropbox (S2 probe)**. B kept its saved connection; A was added and picked the same one. Both saved probes: `DcmType='ConnectionId'`, `Connection` plus empty `Secrets`. With A and B both installed, **Create Connection > SDK Tools > Technology** lists **TIL Dropbox (S2 probe)** once. |
| M3 | 2026-12-03 | 2026.4.0.24908 | `Only` / `Allow` | PASS | Yes | TIL Dropbox (S2 probe) | 160 files, no marker, none unreadable | A uninstalled, B 1.0 remains. No error dialog. The connection is still listed and the type is still offered, now from B alone. B kept its saved connection and passed with a matching hash. |
| M4 | 2026-12-03 | 2026.4.0.24908 | `Only` / `Allow` | PASS | Yes | TIL Dropbox (S2 probe) | 160 files, no marker, none unreadable | A 1.0 reinstalled, then B uninstalled. No error dialog. A kept its saved connection and passed with a matching hash. **SDK Tools > Technology** lists the type once, now from A alone. |
| M5 | 2026-12-03 | 2026.4.0.24908 | `Only` / `Allow` | PASS (informational) | Yes | **TIL Dropbox (S2 probe) [B 1.1 variant]** | 161 files, no marker, none unreadable | A 1.0 then B 1.1. No error dialog. **B 1.1's schema won**: SDK Tools lists the variant title once, and editing the existing data source shows the extra **Variant marker** field. The existing connection still works in both tools and both passed with matching hashes. The saved workflow still names `TilDcmProbeB_1_0`; the engine loaded `TilDcmProbeB_1_1` as "the most current version installed". M6 shows whether the winner is the last install or something else (version or folder order). |
| M6 | 2026-12-03 | 2026.4.0.24908 | `Only` / `Allow` | PASS (informational) | Yes | **TIL Dropbox (S2 probe) [B 1.1 variant]** | 161 files, no marker, none unreadable | B 1.1 then A 1.0, the reverse of M5. No error dialog. **B 1.1's schema won again**, listed once, and the existing data source still shows **Variant marker**. Both tools passed with matching hashes. So the winner does not depend on install order. It is either the higher tool version or the later folder name (`TilDcmProbeB_1_1` sorts after `TilDcmProbeA_1_0`); this set cannot tell those apart. |
| M7 | 2026-12-03 | 2026.4.0.24908 | `Only` / `Allow` | FAIL, as expected | Yes | **TIL Dropbox (S2 probe) [B 1.1 variant]** | 161 files, no marker, none unreadable | "Allow connection for SDK" unticked. Both probes got a reply quickly (run took 2 s) with no crash or timeout. The reply is an error, not a connection without credentials: shape `dcme_exception: DcmEException; detail: str; message: str`, message `Access denied.`, no `errorCode`. Both probes reported `has_credentials` false and `secret_length` 0. The real tools must treat this as "connection not shared with SDK tools" and say so, and must not rely on `errorCode` being present. |
| M8 | 2026-12-04 | 2026.4.0.24908 | `Only` / `Allow` | PASS | — | — | Clean | Completed after S1b: probe tools and test DCM connections deleted, leak scan clean, local DCM store resynced cleanly. |

**Shape returned by `get_connection`** (key paths and types only):

```text
allowInSdks: bool
createdOn: str
credentials.oauthTokens.createdOn: str
credentials.oauthTokens.lastChangedOn: str
credentials.oauthTokens.name: str
credentials.oauthTokens.objectId: str
credentials.oauthTokens.parameters: dict(empty)
credentials.oauthTokens.schemaName: str
credentials.oauthTokens.secrets.refreshToken.value: str
credentials.oauthTokens.version: float
dataSource.createdOn: str
dataSource.host: str
dataSource.lastChangedOn: str
dataSource.name: str
dataSource.objectId: str
dataSource.parameters.pathRoot: str
dataSource.schemaName: str
dataSource.version: float
lastChangedOn: str
name: str
objectId: str
schemaName: str
version: float
```

R1 observations:

- The response is a camelCase dict at the top level, not the PascalCase or base64 `data` variants. The secret is at `credentials.oauthTokens.secrets.refreshToken.value`, as expected. Optional parameters left blank (`appKey`, `accountEmail`) are omitted, not sent as empty strings.
- The response includes `allowInSdks`, so the backend can tell an untested connection from one that lacks SDK access.
- **Check DCM settings** returned status 200 with `DcmMode: Only`, `SdkAccessMode: Allow`, and advertised events `DcmRestCall`, `SetupConnection`, `MakeWebRequest`, `GetGenericOAuth`. `GetGenericOAuth` is worth looking at for S3's sign-in flow.
- `SetupConnection` returned the chosen connection with body keys `allowInSdks`, `createdOn`, `credentials`, `dataSource`, `lastChangedOn`, `name`, `objectId`, `schemaName`, `version`. The UI read only `objectId`.
- Designer saved an **empty `<Secrets/>` element** next to `<Connection>` in the probe's configuration (no attributes, no text, no children). The probe UI never writes it, so the react-comms model or Designer adds it. It held nothing here. The real tools must keep it empty and never use the react-comms `Secrets` feature (section 4).
- **Custom SDK schemas are not top-level technologies.** In Connection Manager's **Select Technology** grid, the type is not shown on its own. It appears under the **SDK Tools** tile, in the Technology drop-down alongside Alteryx One and Auto Insights. The tool's filtered picker reaches it directly. User docs and S3's sign-in flow should start from the tool's picker, not Manage Connections.
- With Designer open, the leak scan cannot read Designer's own engine lock file. Run the final scan with Designer closed.

**Answers** (fill in after the runs):

- (a) Yes. The schemas installed from the `.yxi` with no error, and Designer offered the data source and credential types.
- (b) Yes. The filtered picker opened Designer's dialog and the UI stored only the connection ID (`DcmType='ConnectionId'`), next to an empty `Secrets` element that Designer adds.
- (c) Yes. `get_connection` returned the secret to the backend (hash matched), and the marker appeared in none of the 158 scanned files: workflow XML, SDK and Designer logs, engine temp files, console output.
- (d) Yes, for byte-identical schemas. In M1 to M4 one connection worked in both packages, installed in either order, and survived either package being uninstalled. The type was listed once, the connection ID never changed, and there were no error dialogs. With mismatched schemas (M5, M6) there is still no error and the connection keeps working, but one package's schema silently replaces the other's, whatever the install order: here B 1.1, the higher version and the later folder name. The unused copy is ignored. So the real tools must ship byte-identical schemas (CI drift check across both `.yxi`), and a schema change must ship in both tools in the same release. A single schema-owning package is not needed.
