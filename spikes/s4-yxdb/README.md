# Spike S4: YXDB probe tool

Throwaway SDK v2 tool that tests whether Designer's `PyYXDBReader` module loads and round-trips YXDB correctly inside a real out-of-process SDK v2 tool, on the original engine (E1) and on AMP. Findings, recommendation and the human runbook are in [docs/spikes/s4-yxdb.md](../../docs/spikes/s4-yxdb.md).

Not for release. Do not reuse this code without review: it exists to answer decision D8.

## Layout

| Path | What it is |
|---|---|
| `pyproject.toml`, `uv.lock` | Self-contained uv project: Python 3.13, `ayx-plugin-cli==1.4.0`, `ayx-python-sdk==2.6.1`, `click<8.2`, `pip`. Not part of any root workspace. |
| `workspace/` | `ayx_plugin_cli` workspace for the `TilYxdbProbe` tool. |
| `workspace/backend/ayx_plugins/til_yxdb_probe.py` | The plugin: `read` and `write` modes plus a diagnostics output. |
| `workspace/backend/ayx_plugins/yxdb_module.py` | Finds the Designer `bin` folder and lazily imports `PyYXDBReader`. |
| `workspace/backend/ayx_plugins/yxdb_types.py` | YXDB ↔ pyarrow type mapping, with write-side validation. |
| `workspace/backend/ayx_plugins/yxdb_io.py` | Bounded chunked reads and verified chunked writes. |
| `workspace/ui-src/TilYxdbProbe/index.html` | Minimal hand-written UI: mode, path, chunk size, read method, spatial output. |
| `scripts/build_yxi.py` | Builds `workspace/build/yxi/TilYxdbProbe.yxi` (gitignored). Installs nothing. |
| `scripts/s4_workflows.py` | Generates fixture, T1, T2 and verify workflows. |
| `scripts/offline_check.py` | T0c: runs the probe's read/write code against the real module, outside Designer. |
| `scripts/run_s4.py` | Runs everything headlessly with `AlteryxEngineCmd.exe` and writes `out/results/summary.md`. |
| `tests/` | Unit tests with a fake `PyYXDBReader` that reproduces the real module's quirks. |
| `out/` | Generated at run time (fixtures, workflows, logs, results). Gitignored, because the workflows hold local paths. |

## Commands

Run these from this folder.

```powershell
uv sync
uv run pytest --cov=ayx_plugins          # unit tests
uv run ruff check . ; uv run ruff format --check .
uv run python scripts/build_yxi.py       # build the .yxi
uv run python scripts/run_s4.py --offline-only   # fixtures + T0c, no probe needed
uv run python scripts/run_s4.py          # full run; needs the probe installed in Designer
uv run python scripts/run_s4.py --large-rows 10000000   # adds the large-file case
```

`offline_check.py` imports `PyYXDBReader` from the local Designer install. It therefore needs the uv interpreter to be Python 3.13.16 or later; the module fails to import on 3.13.5.

## Tool configuration

| Setting | Values | Notes |
|---|---|---|
| `Mode` | `read`, `write` | `read` sends the file's records to `O`. `write` writes the records arriving on `I` and sends a summary record to `O`. |
| `Path` | absolute path to a `.yxdb` | `PyYXDBReader` rejects relative paths. |
| `ChunkRows` | positive integer, default 100000 | Chunk size for chunked reads. |
| `ReadMethod` | `chunked` (default), `bulk` | `chunked` uses `read_records`, bounded by `get_num_records()`. `bulk` uses `read_nparrays`. |
| `Spatial` | `spatialobj` (default), `text` | `text` outputs spatial values as GeoJSON `V_WString`, for use if Designer rejects the SpatialObj arrow mapping. |

The `D` anchor outputs one diagnostics record. The same facts are logged as an `S4DIAG {json}` message: Python version and executable, `sys.path`, the module path and how `bin` was found, numpy/pyarrow/SDK versions, record count, timing, peak working set, the arrow schema with `ayx.*` metadata, and the YXDB header.
