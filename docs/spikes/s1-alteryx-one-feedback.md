# Spike S1: Alteryx One notes for later validation and feedback

Part of [spike S1](s1-alteryx-one.md), issue #1. For the direct technical questions to raise with the Alteryx Development team (DCM schema upload and SDK access in Alteryx One need Alteryx clarification and fixing), see [s1-alteryx-dev-questions.md](s1-alteryx-dev-questions.md).

This is a **reference list**, not a request to Alteryx. S1a tested the main questions directly. The list keeps:

- what S1a validated, so later work can re-check it;
- what S1b answered about DCM connections;
- open points to validate later;
- product feedback that could help Alteryx improve the offering, if a suitable channel comes up.

It contains no personal or workspace details.

## Validated by S1a (2026-12-03)

| # | Point | Result | Evidence |
|---|---|---|---|
| V1 | A Python SDK v2 YXI (ayx-python-sdk 2.6.1, built for Python 3.13) installs through Environment Customization (EC) and runs on Workspace Execution. | Works. EC showed `Success`, and the probe ran under AMP. | Results table, steps A5 and A6 |
| V2 | Engine version for a Python 3.13 YXI | 2026.4 works. It was the "Latest" option in the workspace. | Step 0.1 |
| V3 | Outbound HTTPS from the nodes to `api.dropboxapi.com` and `content.dropboxapi.com` | Both answered (`HTTP 429`, `HTTP 404`). The engine exposes the three `Proxy*` keys, the same set as locally. | Step A8 |
| V4 | Where EC installs a YXI | `C:\ProgramData\Alteryx\Tools\<tool folder>` on a Windows Server 2022 container. The run account is `ContainerAdministrator`. | Section 5.2, step A9 log |
| V5 | Removing the EC resource | Removes the tool from the nodes. The next run fails with `Could not find the plugin directory 'TilEnvProbe_1_0' in ...`. | Step A9 |
| V6 | Packaging | A `.yxzp` saved from Designer runs. Workflows with dependencies such as input files must still be uploaded as packages. | Steps 0.5, A3, A6b |

## Answered by S1b (2026-12-04)

| # | Point | Result | Evidence |
|---|---|---|---|
| L1 | Do DCM connections in a third-party schema namespace (`tildropbox`, shipped in the YXI's `DcmSchemas` folder) sync from Designer to Alteryx One, and can the tool read them at run time with `dcm.get_connection`? | They sync once the local DCM store is healthy, and the node finds them. **The tool cannot read them.** Alteryx One does not know the schema: the connection shows as broken, with Technology "Unknown". | Steps B8 and B9, section 7.4 |
| L2 | How "Allow connection for SDK" applies in Alteryx One and on Workspace Execution nodes. | The sync does not carry it, and it cannot be set in Alteryx One because Edit is disabled. The node's lookup is refused with `Access denied.` | Steps B8 to B10 |
| L3 | Whether a connection's ID is kept when it syncs. | **Yes.** Alteryx One uses `c.cid.` plus the Designer ID, so workflows need no remapping. | Steps B5, B8 and B9 |

## Validate later

| # | Point | Where |
|---|---|---|
| L4 | Whether egress is guaranteed or simply allowed today, and whether a proxy is ever enforced. One run in one workspace proved it works there. | Re-check on each release run |
| L5 | Older 2026.1 to 2026.3 engines with a Python 3.13 YXI. Only 2026.4 was tested. | Before claiming support for older engines |
| L6 | Uploading a new version of the same YXI: whether it replaces the old one cleanly, and how quickly the nodes pick it up. | Connector release testing |
| L7 | Scheduled runs and runs triggered by other users, not only manual runs by the Workspace Admin. | Connector release testing |
| L8 | Limits for unsigned partner YXIs (size, signing, scanning). A 95 MB YXI installed without problems. | Watch the release notes |

## Possible feedback for Alteryx

| # | Observation | Suggestion |
|---|---|---|
| FB1 | The *Workspace Execution on Alteryx Data Plane* page still says custom tools are not supported (F9). S1a shows an SDK v2 tool working through EC. | Update or qualify the page. |
| FB2 | The EC list shows `--` in the Version column for a YXI, and the status reads `Success`, while the docs say `Installed`. There is no install history or log (F2). | Show the YXI version from its `Config.xml`, align the status wording, and offer an install log. |
| FB3 | The `.yxzp` format is undocumented. Designer's import relies on the zip comment to find the main workflow. Without it, the error is `The file "<name>" does not exist.`, although the workflow was extracted. | Document the format, or fall back to the only `.yxmd` at the zip root. |
| FB4 | When a tool is missing on a node, the error lists the search paths but does not mention Environment Customization. | Add a hint such as "Custom tools must be added through Environment Customization." |
| FB5 | Saving a workflow that uses a custom tool to Alteryx One showed no alert. The first sign of a missing tool is the failed cloud run. | When saving, warn that custom tools must be in the workspace's EC. |
| FB6 | One broken shared connection in the local DCM store makes **Synchronize** fail for every connection: *Missing (controlling) private connection portion for shareable connection portion.* The error does not name the connection. The user cannot delete it (not the owner), a Server admin cannot (it no longer exists there), and Backup and Restore brings it back. The save-time sync appears to fail silently for the same reason. | Name the failing connection, skip it and sync the rest, and let users remove orphaned shares. |
| FB7 | When saving to Alteryx One, **Manage Dependencies** lists Input and Output files but not the DCM connections that SDK tools use, so there is no sign whether they will sync. | List SDK tools' DCM connections as dependencies, with their sync status. |
| FB8 | EC installs a YXI on the nodes but does not register its `DcmSchemas` with Alteryx One's DCM service. A synced connection of that type shows as broken and cannot be edited, and the sync drops "Allow connection for SDK". So partner tools cannot use DCM on Workspace Execution. **(Needs Alteryx clarification and fixing — see [s1-alteryx-dev-questions.md](s1-alteryx-dev-questions.md).)** | Register DCM schemas from EC-installed YXIs, keep "Allow connection for SDK" when syncing, and allow it to be set in Alteryx One. |
| FB9 | The Alteryx One page for a connection of an unknown type shows untranslated labels, such as `dc.ConnectionSchemaDoesNotExistWarning`, `dc.Edit` and `dc.AllowCredentialForSdk`. | Add the missing translations, and explain how to fix the connection. |
