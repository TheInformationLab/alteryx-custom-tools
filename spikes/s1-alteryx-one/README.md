# Spike S1: probes for Alteryx One Workspace Execution

Throwaway spike code for [issue #1](https://github.com/TheInformationLab/alteryx-custom-tools/issues/1). It is not shipped.

- **S1a** (`workspace/`, `TilS1Probe.yxi`): an environment probe. It passed on 2026-12-03.
- **S1b** reused probe A from [spike S2](../s2-dcm-probe/README.md) to read a DCM connection on Workspace Execution. It failed on access on 2026-12-04. Only its leak check lives here.

The findings, the runbook and the results table are in [`docs/spikes/s1-alteryx-one.md`](../../docs/spikes/s1-alteryx-one.md).

## What is here

| Path | What it is |
|---|---|
| `pyproject.toml`, `uv.lock`, `.python-version` | Self-contained uv environment: Python 3.13, `ayx-plugin-cli==1.4.0`, `ayx-python-sdk==2.6.1`, `click>=8.1,<8.2`, `pip`, plus pytest and ruff. |
| `workspace/` | The `ayx_plugin_cli` workspace for the `TilS1Probe` package. It holds one input-type tool, `TilEnvProbe`. |
| `workspace/backend/ayx_plugins/probe_record.py` | Pure record-building code: hashing, redaction, env-name selection, the HTTPS check. Unit tested. |
| `workspace/backend/ayx_plugins/til_env_probe.py` | The SDK v2 plugin. It collects facts, writes one record to `Output`, and logs every field to the engine log. |
| `workspace/ui_static/index.html` | A static, settings-free tool UI. `scripts/build.py` adds it to the YXI. |
| `scripts/build.py` | Builds `build/TilS1Probe.yxi` with the build ID baked in, checks its structure, and writes the SHA-256 and `build-info.json`. |
| `scripts/check_no_token.py` | Searches output ZIPs for test secrets in UTF-8 and UTF-16 and prints only match counts. S1b step B12. |
| `scripts/package_yxzp.py` | Zips each workflow into `build/<name>.yxzp`, with the workflow's file name as the zip comment. Designer's import needs that comment to know which workflow to open. |
| `tests/` | Tests for the build scripts. |
| `workflows/S1_step0_baseline.yxmd` | Step 0: Text Input → Formula (`run_utc`, `engine_version`) → Browse and CSV. Standard tools only. |
| `workflows/S1a_probe.yxmd` | TilEnvProbe → Browse and `S1a_probe.csv`. AMP only: E1 is not a target. |

`build/` and `*.yxi` are gitignored.

## Commands

Run these from `spikes/s1-alteryx-one`. Do not create a root `pyproject.toml`.

```powershell
uv sync                                    # .venv with CPython 3.13.16
uv run pytest                              # unit, plugin and packaging tests, no Designer, no network
uv run ruff check . ; uv run ruff format --check .
uv run python scripts/build.py             # build/TilS1Probe.yxi, .sha256, build-info.json
uv run python scripts/package_yxzp.py      # build/*.yxzp
```

- **Build interpreter:** uv-managed CPython **3.13.16** (MSC v.1944, 64-bit). It is pinned in `.python-version` and matches the embedded Python of Designer 2026.4. `ayx_plugin_cli` writes `"version": "3.13"` into the tool's `manifest.json`, so the YXI needs a 2026.1+ engine.
- **Build time:** the first build takes about 6 minutes, because pip bundles roughly 95 MB of dependencies into the YXI. Later builds reuse the CLI cache and take about 4 minutes.
- **Build ID:** `<git short SHA>[-dirty]-<UTC yyyymmddThhmmssZ>`. Build from a clean, committed tree, so the ID does not carry `-dirty`.
- **Do not run `ayx_plugin_cli create-yxi` directly.** A YXI built that way has no `_build_info.py`, and the probe stops with an error that says how to build it properly.
- **Packaging warning:** pip prints a dependency-conflict warning (`ayx-plugin-cli 1.4.0 requires packaging==24.2`). It is about the build environment, not the bundled `site-packages`. The build still succeeds.

## The S1a record

One row. Every column is a string. The S1b record is probe A's; see [section 7.1 of the spike doc](../../docs/spikes/s1-alteryx-one.md#71-set-up).

| Column | Meaning |
|---|---|
| `probe_tool`, `probe_build_id`, `build_git_sha`, `build_utc`, `build_python` | Tie the record to one exact YXI build. |
| `run_utc` | The time the tool ran. |
| `hostname`, `username_sha256_prefix` | The host name. For the user, only the first 12 hex characters of SHA-256(username), never the name itself. |
| `os_platform`, `python_version`, `python_executable`, `ayx_python_sdk_version`, `tool_install_path` | The runtime. |
| `sdk_provider_class`, `engine_version`, `engine_install_dir`, `engine_temp_dir`, `workflow_dir`, `engine_constant_names`, `proxy_configuration_keys` | Engine and AMP indicators from the SDK. Constant and proxy entries are names only. `AMPProviderV2` means the tool ran under AMP. |
| `cloud_env_var_names` | Names, never values, of environment variables that contain markers such as `ALTERYX`, `CEFD`, `CONTAINER`, `AWS`, `AZURE` or `PROXY`. |
| `reach_dropbox_api`, `reach_dropbox_content` | An unauthenticated HTTPS `HEAD` with a 10 s timeout. The result is `HTTP <status>`, or `ERROR <exception class>`. Any HTTP status, including 4xx, proves egress. |
| `probe_warnings` | Fields the SDK could not supply. Each is also raised as a Designer warning. |

Privacy rules: the username is replaced with `<user>` in every path. No environment variable values, request bodies or headers are recorded.

Failure behaviour:

- Missing or incomplete build info is an **error**. So is any unexpected exception. The error message names the cause, and no record is written.
- A single field the SDK cannot supply is a **warning**, and that field is left empty.
