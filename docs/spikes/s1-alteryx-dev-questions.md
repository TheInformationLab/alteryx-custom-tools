# Spike S1: Questions for the Alteryx Development Team (Custom DCM in Alteryx One)

- **Related spike:** [s1-alteryx-one.md](s1-alteryx-one.md) (S1a and S1b), issue #1
- **Related plan:** [dropbox-connector-plan.md](../plans/dropbox-connector-plan.md) (section 5)
- **General feedback list:** [s1-alteryx-one-feedback.md](s1-alteryx-one-feedback.md)
- **Status:** **Blocked — needs Alteryx clarification and fixing.** Custom-schema DCM support for SDK v2 `.yxi` tools uploaded via Environment Customization does not work in Alteryx One Workspace Execution as of 2026-12-04.

## 1. Summary of what was observed

Tested with Designer `2026.4.0.24908`, `ayx-python-sdk==2.6.1`, `ayx-plugin-cli==1.4.0`, Python `3.13.16`, and AMP (`AMPProviderV2`).

### What works

- **Desktop DCM (`tildropbox` custom namespace):** `DcmSchemas/{DataSources,Credentials,Connections}/*.json` packaged in the `.yxi` install cleanly in Designer 2026.4. Connections can be created, **Allow connection for SDK** can be ticked, and `provider.dcm.get_connection(connection_id, callback)` returns the credentials (spikes S2 and S1b).
- **Environment Customization (EC) execution (S1a, 2026-12-03):** An SDK v2 `.yxi` uploaded through EC installs machine-wide on Workspace Execution containers (`C:\ProgramData\Alteryx\Tools\`), runs under AMP on Windows Server 2022 (`2026.4` engine, job type `CEFD_DESKTOP`), and has outbound HTTPS access.

### Where DCM fails in Alteryx One (S1b, 2026-12-04)

1. **Sync keeps the ID, but Alteryx One does not know the schema:** Saving to Alteryx One with **Sync Designer Connections** ticked (from a healthy local DCM store) syncs the connection with the same ID (`c.cid.<GUID>`). In Alteryx One, the connection displays **Connection is broken**, Technology **Unknown**, and warning `dc.ConnectionSchemaDoesNotExistWarning`. Data source/credential fields are not shown, **Edit** is disabled, and **Allow connection for SDK** is unticked.
2. **EC does not register `DcmSchemas` with Alteryx One's DCM service:** EC unpacks the `.yxi` on the execution nodes only; Alteryx One's central DCM service never registers the tool's `DcmSchemas`.
3. **Node lookup is refused with `Access denied.`:** At run time, the node runs DCM in `dcmserviceworker` mode and queries `/dcm/api/v5/exec/connections/lookup` (requesting credentials, data source, and secret values). The service locates the connection (`tildropbox.dropbox-oauth`, `StandaloneConnection`) and refuses it: `Access denied.` (*"is not accessible from this context"*, no `errorCode`). Because sync drops **Allow connection for SDK** and **Edit** is disabled, there is no way to grant SDK access in Alteryx One.

## 2. Questions for the Alteryx Development team

### Q1. Custom `DcmSchemas` registration in Alteryx One (needs clarification / fix)

EC installs our `.yxi` (including `DcmSchemas/<Tool>_<ver>/`) onto Workspace Execution nodes, yet Alteryx One's central DCM service reports `dc.ConnectionSchemaDoesNotExistWarning` for the `tildropbox` namespace.

- Is there a supported schema definition, `.yxi` metadata property, Workspace Admin / Data Plane setting, API, or Marketplace/Partner registration step required so Alteryx One's DCM service recognizes a third-party tool's `DcmSchemas`?
- Or is EC currently limited to unpacking `.yxi` files on worker nodes without registering `DcmSchemas` in Alteryx One's DCM service—and if so, is registering EC tool schemas on the roadmap?

### Q2. `Allow connection for SDK` and SDK Tools Support in Alteryx One (needs clarification / fix)

On Alteryx Server, admins configure **SDK Tools Support** (`Allow` or `AllowAll`) and enable **Allow in SDKs** per connection. In Alteryx One:

- Why does Alteryx Links sync drop **Allow connection for SDK** when syncing a connection from Designer?
- Where in Alteryx One / Data Plane is workspace-level **SDK Tools Support** (`Allow` / `AllowAll`) configured, and how is a synced connection expected to receive or keep **Allow connection for SDK**?

### Q3. Short-term workaround check: built-in / generic DCM schema

If custom `DcmSchemas` are not yet supported in Alteryx One's DCM service:

- Can a third-party SDK v2 tool uploaded through EC read a **built-in or generic** DCM connection schema that Alteryx One already knows (so **Edit** stays enabled and SDK access can potentially be toggled)?
- Or does `/dcm/api/v5/exec/connections/lookup` refuse *all* EC-uploaded third-party SDK tools regardless of schema?

### Q4. Related sync and UI bugs observed during S1b (for engineering triage)

1. **Orphaned shared connections break sync globally:** A single broken shared connection in the local DCM store (*"Missing (controlling) private connection portion for shareable connection portion"*) causes **Synchronize** to fail for the entire store without naming the offending connection, and appears to make save-time sync fail silently. Users cannot delete orphaned shares in Designer, and DCM Backup/Restore brings them back.
2. **Missing dependency visibility:** **Manage Dependencies** when saving to Alteryx One lists input/output files, not DCM connections referenced by SDK tools.
3. **Untranslated keys:** Connections with an unknown schema show raw keys (`dc.ConnectionSchemaDoesNotExistWarning`, `dc.Edit`, `dc.AllowCredentialForSdk`).

## 3. Ready-to-send summary for the partner / dev channel

> We tested a Python SDK v2 `.yxi` (built with `ayx-python-sdk 2.6.1`, `ayx-plugin-cli 1.4.0`, Python `3.13.16`) on Alteryx One Workspace Execution (`2026.4` engine) via Environment Customization.
>
> - A non-DCM probe tool installs and runs under AMP (`CEFD_DESKTOP`) and reaches external HTTPS endpoints.
> - However, a tool using custom `DcmSchemas` (`DcmSchemas/<Tool>_<ver>/`) fails to read its synced DCM connection in Workspace Execution:
>   1. Alteryx Links syncs the connection with the same ID (`c.cid.<GUID>`), but Alteryx One shows *Connection is broken*, Technology `Unknown` (`dc.ConnectionSchemaDoesNotExistWarning`), and disables Edit.
>   2. The sync drops **Allow connection for SDK**, and with Edit disabled it cannot be turned back on in Alteryx One.
>   3. At run time, `dcmserviceworker` calls `/dcm/api/v5/exec/connections/lookup`, finds the connection, and fails with `Access denied.` (*"is not accessible from this context"*).
>
> **Questions:**
> 1. Is there a supported way for an EC-uploaded `.yxi` to register custom `DcmSchemas` with Alteryx One's DCM service, or does EC need a platform fix for this?
> 2. How is **SDK Tools Support** (`Allow` / `AllowAll`) configured in Alteryx One, and how should **Allow connection for SDK** survive Alteryx Links sync?
> 3. Until custom schemas are supported, can an EC-uploaded SDK v2 tool read a built-in/generic DCM schema in Workspace Execution, or are all third-party EC SDK tools blocked from DCM lookups?

## 4. Re-test criteria (S1c)

Workspace Execution stays **not supported yet** for DCM-backed tools until Alteryx clarifies or ships a fix and a follow-up test (S1c) confirms:

1. A synced connection's schema is recognized in Alteryx One (or a supported schema/workaround is confirmed) and **Allow connection for SDK** can be retained or enabled.
2. A Workspace Execution run (`CEFD_DESKTOP`) retrieves the credential via `provider.dcm.get_connection` with `has_credentials = true` and zero secret leakage in outputs or logs.
