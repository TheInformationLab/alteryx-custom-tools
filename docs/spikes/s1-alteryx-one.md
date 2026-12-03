# Spike S1: SDK v2 `.yxi` on Alteryx One Workspace Execution

- **Issue:** [#1](https://github.com/TheInformationLab/alteryx-custom-tools/issues/1)
- **Plan:** [Dropbox connector plan](../plans/dropbox-connector-plan.md), sections 1, 5 and 9
- **Code:** [`spikes/s1-alteryx-one/`](../../spikes/s1-alteryx-one/README.md)
- **Feedback and later-validation notes:** [s1-alteryx-one-feedback.md](s1-alteryx-one-feedback.md)
- **Status:** S1a **passed** on Alteryx One Workspace Execution on 2026-12-03 (section 5). S1b has not started.
- **Desk research date:** 2026-12-01. All sources were accessed that day.

## 1. Question

Can a Python SDK v2 `.yxi`, uploaded through **Environment Customization**, run on Alteryx One **Workspace Execution** from a packaged workflow?

The spike runs in two stages:

- **S1a** (this stage): a template-style probe tool that does not use DCM.
- **S1b** (later): a DCM-reading tool whose connection is synced through Alteryx Links. See section 7.

## 2. Findings from desk research

Evidence labels:

- **[P]** primary source, read in full;
- **[S]** search snippet only;
- **[I]** inferred, not stated by Alteryx;
- **[L]** observed locally, read-only.

Source IDs refer to section 9.

### 2.1 Bottom line

The documentation supports the path in principle, but no page covers this exact combination. S1a tested it, and it works (section 5). Open points are kept as [notes for later validation and feedback](s1-alteryx-one-feedback.md), not as questions that block the work.

| # | Finding | Status | Source |
|---|---|---|---|
| F1 | Since 14 Aug 2026, Workspace Admins can upload MSI and YXI files through Environment Customization (EC). The platform installs them on Workspace Execution nodes. | [P] | S-1, S-2 |
| F2 | EC shows an install status (Pending, Installed or Failed) and the latest error message only. There is no history, no install log and no version shown for a YXI. **[L] 2026-12-03:** the list shows the status as `Success` (not `Installed`) and `--` in the Version column. | [P] / [L] | S-1 |
| F3 | EC is Enterprise Edition only. Nodes pull and install EC files every time they start. | [P] | S-12, S-14 |
| F4 | "Installing a driver or tool on your computer does not install it in Workspace Execution." A Workspace Admin must add it through EC. | [P] | S-6 |
| F5 | Connectors built with the Python SDK v2 need AMP on Workspace Execution. The back end is AMP-enabled. | [P] | S-3 |
| F6 | Alteryx's own SDK v2 connectors (Box, SharePoint, Google Drive, OneDrive and others) and the Auto Insights Uploader, which is an SDK v2 tool built for Python 3.13, are supported on Workspace Execution. They are pre-installed, not added through EC. | [P] / [I] | S-4 |
| F7 | A Workspace Admin chooses the engine version (Workspace Admin > Workspace Execution > Configuration). The last four releases are offered, and provisioning takes about 15 minutes. | [P] | S-5 |
| F8 | Designer 2026.1+ embeds Python 3.13, and tools built for 3.10 do not run on it. A Python 3.13 YXI therefore needs a **2026.1+ engine** on the nodes. | [P] / [I] | S-15, S-16 |
| F9 | The *Workspace Execution on Alteryx Data Plane* page still says "custom tools are not supported". It conflicts with F1 and is probably stale. | [P] / [I] | S-5 |
| F10 | Running in Alteryx One has needed a `.yxzp` Workflow Package. Designer **2026.4** adds running and scheduling `.yxmd` files in Alteryx One, but `.yxzp` stays the default. **[L]** Workflows with dependencies, such as input files, must still be uploaded as packages. | [P] / [L] | S-8, S-11, S-17 |
| F11 | A `.yxzp` packages macros and local files, **not** YXI tools. That is why EC is needed. | [P] / [S] | S-18 |
| F12 | Cloud runs appear on the Jobs page with Type `CEFD_DESKTOP`. The output ZIP always contains the engine log plus the output files. Files written to `%temp%` are dropped from it. | [P] | S-3, S-19 |
| F13 | Nodes run in a Windows container under a service account. There is no Windows auth, no UNC paths and no Run As. Outbound internet access is not documented. **[L]** S1a saw outbound HTTPS work, and the run account is `ContainerAdministrator` (section 5.2). | [P] / [I] / [L] | S-3 |
| F14 | Whether DCM connections in a third-party schema namespace sync to Alteryx One, and how "Allow in SDKs" applies there, is **not documented**. This is S1b's main risk. | Unknown | S-21, S-24 |

### 2.2 Packaging a `.yxzp`

- **[L]** A `.yxzp` exported by Designer, inspected locally, is a plain ZIP. The `.yxmd` sits at the root and supporting macros are in a sub-folder. It has no manifest. The **zip comment** holds the main workflow's file name (for example `My workflow.yxmd`).
- **[L]** Designer's import reads that comment to choose the workflow to open. It extracts the package into a folder named after the `.yxzp`, next to it. The first scripted packages had no comment, and Designer 2026.4 reported `The file "S1_step0_baseline" does not exist.` The extracted workflow still opened by hand.
- **[I]** `scripts/package_yxzp.py` reproduces that layout, including the comment. A test covers it. Alteryx does not document the format, so **Designer's File > Save As > Alteryx One (Designer Workflow Package)** remains the reference route. The scripted packages are a fallback, for example for a Library upload.
- **Plain `.yxmd`:** S-17 says Designer 2026.4 can run `.yxmd` workflows in Alteryx One. It has not been verified here; runbook step A6b tests it.

### 2.3 Build facts (offline, this branch)

- The build interpreter is uv-managed CPython **3.13.16**, the same version as Designer 2026.4's embedded Python. [L]
- `TilS1Probe.yxi` is about 95 MB. It holds:
  - the bundled `site-packages`, so installing it needs no pip and no network;
  - `main.pyz`;
  - `manifest.json` with `"version": "3.13"`;
  - a tool `Config.xml` that references `SdkEnginePlugin`.

  This is the same structure as the locally installed Auto Insights Uploader. [L]
- The baseline workflow ran with `AlteryxEngineCmd` on the local Designer 2026.4 AMP engine. It wrote its CSV next to the workflow, through the relative output path. [L]
- The probe workflow was **not** run locally, because it needs the tool installed in Designer. The plugin was exercised with the SDK's in-process test service instead. That proves the record logic, but not a Designer or cloud run. [L]
- The probe workflow XML was written by hand, following the node layout of SDK v2 tools in Designer's sample workflows. Designer may rewrite it on first save. [I]
- **E1 is out of scope.** The probe and the connector target AMP only. With AMP off, Designer 2026.4 shows an "Update to AMP Engine" prompt and the tool reports `This tool is only supported in the AMP Engine. Please enable AMP to use this tool.` No E1 run is planned. [L]
- The static tool UI uses the minimal HTML GUI handshake (`SetConfiguration` and `GetConfiguration`). It is unverified in Designer. It does not matter for cloud runs, because nodes never open a tool UI. [I]

## 3. Roles and rules

- **Agent:** builds and inspects. It never signs in, never uploads and never installs anything into Designer or Alteryx One.
- **Workspace Admin (WA):** a human with Workspace Admin rights in an Enterprise workspace. The WA does every install, upload and run.
- Store evidence privately under `evidence/S1/<yyyy-mm-dd>/`, with a `notes.md` that gives times in UTC. Scrub it before anything goes into this public repo:
  - no workspace names or IDs;
  - no tenant IDs, user names or emails;
  - no tokens or cookies in screenshots.
- Use a **sandbox workspace** if one is available. EC installs into every node of a workspace.

## 4. Runbook

Build the YXI from the committed head of this branch (`uv run python scripts/build.py`). Record `probe_build_id` and the SHA-256 from `build/build-info.json` before starting.

### 4.0 Preconditions (WA, once)

| # | Action | Capture | Pass |
|---|---|---|---|
| 0.1 | Workspace Admin > Workspace Execution > Configuration: record the current engine version, then select the newest 2026.x engine (it must be 2026.1 or later). Wait about 15 minutes for provisioning. | A screenshot of the engine list and the selected version. | The engine is 2026.1+. If none is offered, **stop**: S1 fails on version. |
| 0.2 | Confirm the edition is Enterprise and that Environment Customization is visible. | A screenshot of the EC section. | EC is present. |
| 0.3 | Confirm your role has Workspace Execution Author access, with the Desktop Workflows and Desktop Connections permissions. | A screenshot of the role screen. | Both permissions are granted. |
| 0.4 | In Designer, open File > Manage Connections > Alteryx Links and check that the test workspace is the active link. | The link status and region (no workspace name). | The link is active. |

### 4.1 Step 0: baseline (standard tools only)

| # | Action | Capture | Pass |
|---|---|---|---|
| 0.5 | Open `workflows/S1_step0_baseline.yxmd` in Designer. Save As > Alteryx One > Designer Workflow Package. Run it from Alteryx One, then download the output ZIP. | The Jobs row (Type, status, Job ID), the engine log, and `S1_step0_baseline.csv`. | The job succeeds, Type is `CEFD_DESKTOP`, and the CSV's `engine_version` is the engine chosen in 0.1, not the local Designer version. |

### 4.2 S1a: probe tool

| # | Who | Action | Capture | Pass / fail |
|---|---|---|---|---|
| A1 | Agent | Build the YXI and record its SHA-256 and `probe_build_id`. | `build-info.json`. | The structure checks pass. This is done by `build.py`. |
| A2 | WA (optional) | Install the YXI in local Designer and run `S1a_probe.yxmd` with AMP on. Keep the CSV as the **local fingerprint**. | `S1a_probe.csv` (local). | It runs. Its record is the baseline for A7. |
| A3 | WA | Save `S1a_probe.yxmd` to Alteryx One as a `.yxzp`. Note any alerts about the custom tool. If Designer cannot open the workflow without the tool installed, do A2 first, or upload `build/S1a_probe.yxzp`. | A screenshot of the save dialog and any dependency alerts. | The save succeeds. A blocking alert about the tool is itself a finding. |
| A4 | WA | **Control run before upload.** Run `S1a_probe` in Alteryx One before the YXI is in EC. | The job status and the exact error text from the engine log. | **Expected to fail** with an unknown or missing tool error. If it succeeds, stop and investigate: the node already has the tool. |
| A5 | WA | Upload `TilS1Probe.yxi` in Environment Customization. Record the upload time (UTC). Refresh until the status leaves Pending. | Screenshots of Pending and then the final status, plus the full message text. | **Installed** (shown as `Success`) passes. **Failed** fails S1a at install; keep the message. |
| A6 | WA | Run `S1a_probe` (the `.yxzp`) again. On the Jobs page, record the Job ID and Type, then download the output ZIP. | The Jobs row, the engine log (it contains a `TilEnvProbe <field>=` line per field), and `S1a_probe.csv`. | The job succeeds, the CSV has one record, and `probe_build_id` equals A1's. |
| A6b | WA | Run the plain `S1a_probe.yxmd` in Alteryx One, if the Designer 2026.4 `.yxmd` feature is offered. | The same as A6. | Record whether a plain `.yxmd` works. This is not required for S1a to pass. |
| A7 | Agent | Compare the cloud record with A2 (or with the local values known from the build machine). | A short difference report. | **Cloud execution proven** when Type is `CEFD_DESKTOP`, `hostname` and `username_sha256_prefix` differ from local, and the paths or `engine_version` differ. |
| A8 | Agent | Read `reach_dropbox_api` and `reach_dropbox_content` from A6. | Both values. | `HTTP <any status>` means egress works. `ERROR ...` (timeout, DNS, TLS) is a **blocker** for cloud support. |
| A9 | WA | Delete the EC resource after the spike, unless S1b follows straight away. Then run `S1a_probe` once more. | The final EC state, plus the job status and error text of the last run. | The resource is removed, and the last run **fails** with a missing-tool error. If A4 was skipped, this post-removal run is the control instead. |

### 4.3 S1a pass and fail criteria

- **Pass:** A4 (or the post-removal run in A9) fails as expected, A5 shows Installed (`Success`), A6 succeeds with a matching `probe_build_id`, and A7 proves cloud execution.
- **Fail on install:** A5 shows Failed. Escalate with the message.
- **Fail on runtime:** A5 shows Installed (`Success`) but A6 fails. Capture the engine log and escalate.
- **Pass with a blocker:** S1a passes but A8 shows no egress. The Dropbox tools cannot work in the cloud until Alteryx explains the network path.
- **Inconclusive:** A4 succeeds, or A7 cannot tell cloud from local. Investigate before changing the plan.

## 5. Results

Fill this in from the scrubbed evidence. Leave a cell empty, not guessed, if something was not observed.

| Step | Date (UTC) | Engine / version | Job Type | Status | Key observation | Evidence file |
|---|---|---|---|---|---|---|
| 0.1 engine | 2026-12-03 | 2026.4 (Latest) | n/a | Done | EC is present under Custom Resources > Tools. | Private evidence |
| 0.5 baseline | 2026-12-03 | 2026.4.0.24908 | `CEFD_DESKTOP` | Passed | One row from the cloud run; the relative CSV output came back in the output ZIP. | Private evidence |
| A2 local probe | 2026-12-03 | Designer 2026.4.0.24908 (AMP) | n/a | Passed | One record, build ID `56ac0c3-20261202T160908Z`, no warnings. See 5.1. | Private evidence |
| A3 save `.yxzp` | 2026-12-03 | n/a | n/a | Passed | No alerts or comments about the custom tool. |  |
| A4 control |  |  |  | Not run before upload | Replaced by the post-removal run in A9. |  |
| A5 EC install | 2026-12-03 11:15 | n/a | n/a | Passed | Status `Success`, Version `--`. | Private evidence (screenshot) |
| A6 cloud probe | 2026-12-03 | 2026.4.0.24908 | `CEFD_DESKTOP` | Passed | One record, build ID `56ac0c3-20261202T160908Z` (matches A1), no warnings. See 5.2. | Private evidence |
| A6b plain `.yxmd` | 2026-12-03 |  |  | Noted | Workflows with dependencies, such as input files, must be uploaded as packages. |  |
| A7 comparison | 2026-12-03 | n/a | n/a | Cloud execution proven | Job Type `CEFD_DESKTOP`. Host, OS, user and every path differ from A2. See 5.2. | This doc |
| A8 egress | 2026-12-03 | n/a | n/a | Passed | `HTTP 429` and `HTTP 404` from the cloud node: both Dropbox hosts are reachable without Data Bridge. | Private evidence |
| A9 removal and control | 2026-12-03 11:48 | 2026.4.0.24908 |  | Passed (failed as expected) | After the EC resource was deleted, the run failed: `Could not find the plugin directory 'TilEnvProbe_1_0' in 'C:\Users\ContainerAdministrator\AppData\Roaming\Alteryx\Tools', 'C:\ProgramData\Alteryx\Tools', or 'C:\Program Files\Alteryx\bin\HtmlPlugins'`. | Private evidence (log ZIP) |

**S1a outcome: Pass** (2026-12-03). The YXI installed through EC, the probe ran on Workspace Execution under AMP, the Dropbox hosts were reachable, and removing the resource removed the tool. **Alteryx written confirmation:** not requested. Open points are kept in the [feedback notes](s1-alteryx-one-feedback.md).

### 5.1 Local fingerprint (A2)

The local Designer run gives the values that A7 compares against. The hostname and username hash are kept in the private evidence, not here.

| Field | Local value (scrubbed) | What A7 looks for in the cloud record |
|---|---|---|
| `sdk_provider_class` | `AMPProviderV2` | The same. Anything else means the tool did not run under AMP. |
| `engine_version` | `2026.4.0.24908` | The engine chosen in step 0.1. |
| `python_version` | 3.13.16, built with MSC v.1935 (the build machine's uv Python is MSC v.1944; both are 3.13 and ABI-compatible) | 3.13.x. |
| `python_executable` | Designer's embedded Python under `%LOCALAPPDATA%\Alteryx\bin\Python\` | A different path. |
| `tool_install_path` | The per-user tools folder, `%APPDATA%\Alteryx\Tools\TilEnvProbe_1_0\` | The location where Environment Customization installs tools. This is still unknown. |
| `engine_temp_dir`, `workflow_dir` | Under the user's `%TEMP%`. The workflow ran from a `Temp\Staging\<GUID>` copy. | Different roots. |
| `engine_constant_names` | Includes a constant called `Cloud`. | The same names. Its **value** would be a direct cloud indicator, but this build records names only. |
| `proxy_configuration_keys` | `ProxyCommonPassword;ProxyCommonUserName;ProxyRequiresCredentials` (names only) | Any proxy set on the nodes. |
| `cloud_env_var_names` | `ALTERYX_CEF_INIT`, `ALTERYX_PROXY_CONFIGURATION`, `AYX_OOP_TLS_ENABLED`, plus one unrelated variable from a local tool | Names that do **not** appear locally. `ALTERYX_CEF_INIT` refers to Designer's embedded browser, not to cloud execution. |
| `reach_dropbox_api`, `reach_dropbox_content` | `HTTP 429`, `HTTP 404` | Any HTTP status. |
| `probe_warnings` | Empty | Empty. Each warning names a field that the SDK could not supply. |

### 5.2 Cloud record (A6) compared with local (A2)

Scrubbed: the cloud hostname and username hash are not reproduced here.

| Field | Local (A2) | Cloud (A6) | Reading |
|---|---|---|---|
| `hostname` | The workstation name | A 12-hex-character, container-style ID | Different host. |
| `username_sha256_prefix` | Local user | The SHA-256 prefix of `ContainerAdministrator` | The container's built-in account (F13). The A9 log shows the same account in its search path. |
| `os_platform` | Windows 11 | `Windows-2022Server-10.0.20348-SP0` | A Windows Server 2022 node. |
| `python_executable` | Per-user Designer install | `C:\Program Files\Alteryx\bin\Python\python-3.13.16-embed-amd64\python.exe` | A machine-wide engine install with the same embedded Python 3.13.16. |
| `tool_install_path` | `%APPDATA%\Alteryx\Tools\TilEnvProbe_1_0\` | `C:\ProgramData\Alteryx\tools\TilEnvProbe_1_0\` | **EC installs the YXI machine-wide**, in the admin tools folder. This was previously undocumented. |
| `workflow_dir`, `engine_temp_dir` | `%TEMP%\Staging\<GUID>` | `C:\ProgramData\Alteryx\Service\Staging\<id>\` with `__StageTemp` below it | A Server-style worker staging folder. |
| `sdk_provider_class` | `AMPProviderV2` | `AMPProviderV2` | The tool ran under AMP. |
| `engine_version` | `2026.4.0.24908` | `2026.4.0.24908` | The same. The workspace engine is 2026.4, so the version cannot tell the two apart; the paths do. |
| `engine_constant_names` | Includes `Cloud` | Includes `Cloud`, `NetworkPlane`, `RunMode` and a set of `Vfs*` names | Names only. Their values were not recorded. |
| `proxy_configuration_keys` | The three `Proxy*` keys | The same three keys | No sign of an enforced proxy. |
| `cloud_env_var_names` | Includes `ALTERYX_CEF_INIT` | `ALTERYX_PROXY_CONFIGURATION;AYX_OOP_TLS_ENABLED` | No extra cloud-only names. The marker list did not catch a container-specific variable. |
| `reach_dropbox_api`, `reach_dropbox_content` | `HTTP 429`, `HTTP 404` | `HTTP 429`, `HTTP 404` | Outbound HTTPS to Dropbox works from the node. |
| `probe_warnings` | Empty | Empty | Every engine field was available. |

## 6. If S1a fails

Follow plan section 9 and the research fallbacks. F1 is the default: support Desktop and Server only, and list Workspace Execution as "not supported yet". Record the outcome in the Phase 0 go/no-go note, and update plan section 5.

## 7. S1b (later stage, outline only)

S1b reuses S2's `tildropbox` DCM schemas and probe code, so it waits for S2.

1. Build a DCM-reading probe with `--dcm-namespace tildropbox`. It outputs only non-secret fingerprints: the connection ID, data-source fields, the token length, and a SHA-256 prefix of the token. Use a **dummy** refresh token, never a real one.
2. Run it locally with "Allow connection for SDK" ticked, then save the workflow to Alteryx One with **Sync Designer Connections** ticked.
3. In Alteryx One, check:
   - whether the connection synced;
   - which schema name it shows;
   - whether an SDK-access control exists;
   - whether the connection ID is preserved.
4. Upload the S1b YXI through EC, run it, and compare fingerprints. Then rotate the credential in Alteryx One only and rerun.
5. Grep the output ZIP for the dummy token. **Zero matches is required.**

The main risk is F14. Items L1 to L3 of the [feedback notes](s1-alteryx-one-feedback.md) track it.

## 8. Offline vs in Alteryx One

| Done offline (agent) | Done by the WA in Alteryx One (2026-12-03) |
|---|---|
| uv environment, YXI build, structure checks, SHA-256 | Engine selection (0.1) and EC availability (0.2) |
| Unit, plugin and packaging tests (`pytest`), ruff | The baseline cloud run (0.5) |
| Baseline workflow run on the local AMP engine | A2 to A9 |
| Scripted `.yxzp` packages, with the main workflow named in the zip comment | The A6b note on packages |
| Feedback and later-validation notes | S1b, which has not started |

## 9. Sources

- S-1 Environment Customization: https://help.alteryx.com/workspace-execution/en/workspace-execution-environment-customization.html
- S-2 Workspace Execution release notes: https://help.alteryx.com/release-notes/en/workspace-execution-release-notes.html
- S-3 Notes, Limitations, and FAQ: https://help.alteryx.com/workspace-execution/en/notes,-limitations,-and-faq.html
- S-4 Tool, Engine, Driver, and Connector Compatibility: https://help.alteryx.com/workspace-execution/en/tool,-engine,-driver,-and-connector-compatibility.html
- S-5 Workspace Execution on Alteryx Data Plane: https://help.alteryx.com/platform/en/admin/admin-reference/admin-console/workspace-execution-on-alteryx-data-plane.html
- S-6 Tips and Troubleshooting: https://help.alteryx.com/workspace-execution/en/workspace-execution-tips-and-troubleshooting.html
- S-8 Save and Open Workflows: https://help.alteryx.com/workspace-execution/en/save-and-open-workflows.html
- S-11 DCM: Run Workflows with Workspace Execution: https://help.alteryx.com/dcm/en/manage-and-run-dcm/run-workflows-with-workspace-execution.html
- S-12 Community blog "Automation Unlocked" (2026-07-17, Alteryx author): https://community.alteryx.com/discussion/1437126
- S-14 Alteryx One release notes: https://help.alteryx.com/release-notes/en/alteryx-one-release-notes.html
- S-15 Designer 2026.1 release notes: https://help.alteryx.com/release-notes/en/designer-release-notes/designer-2026-1-release-notes.html [S]
- S-16 Alteryx Embedded Python: https://help.alteryx.com/release-notes/en/version-support-policy/alteryx-embedded-python.html [S]
- S-17 Designer 2026.4 release notes: https://help.alteryx.com/release-notes/en/designer-release-notes/designer-2026-4-release-notes.html
- S-18 Designer Connectors: https://help.alteryx.com/designer/current/en/tools/connectors.html [S]
- S-19 View and Execute with Workspace Execution: https://help.alteryx.com/workspace-execution/en/view-and-execute-with-workspace-execution.html
- S-21 Synchronize DCM Connections: https://help.alteryx.com/dcm/en/collaboration-and-sync/synchronize-dcm-connections.html
- S-24 DCM - Server: https://help.alteryx.com/server/current/en/configure/system-settings/dcm---server.html
- S-26 PyPI: https://pypi.org/pypi/ayx-python-sdk/json and https://pypi.org/pypi/ayx-plugin-cli/json
