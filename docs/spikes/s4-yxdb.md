# Spike S4: YXDB from an out-of-process SDK v2 tool

- Issue: #4. Plan: [dropbox-connector-plan.md](../plans/dropbox-connector-plan.md), decisions D1, D2 and D8.
- Host evidence: Designer 2026.4.0.24908, per-user install, Python 3.13.16 embedded. ayx-python-sdk 2.6.1, ayx-plugin-cli 1.4.0.
- Probe code: [spikes/s4-yxdb](../../spikes/s4-yxdb/README.md).
- Status: offline evidence complete. **T1 and T2 inside Designer are pending.** They need the probe tool installed by a person (see the runbook).

## Verdict so far

**Conditional pass, waiting on T1 and T2.**

Designer 2026.4 ships its own YXDB extension module, `PyYXDBReader.pyd`, in the install `bin` folder. Outside Designer, on the same Python 3.13.16 interpreter, it reads and writes YXDB with exact parity. That covers all 17 field types, nulls, the original and AMP file formats, and 1,000,000 rows.

The probe tool's own code was also run against the real module (test T0c), with the Designer engine checking the results. It round-trips every gating fixture exactly.

The open question is the same as before this spike: whether the module loads inside an SDK v2 tool process that Designer launches, and whether Designer's arrow bridge carries every type unchanged. The probe tool and headless tests in this spike answer that once the tool is installed.

## Recommendation for D8

1. **Keep YXDB in v1, using Designer's `PyYXDBReader` from the user's install, if T1 and T2 pass on both engines.** Do not bundle any third-party YXDB library.
2. **If T1 or T2 fails** because of an import error, a DLL load failure or a crash, move YXDB out of v1 as D8 says. Ship a format-agnostic **file passthrough** mode instead:
   - Dropbox Input downloads to a temp path and outputs that path, so a Dynamic Input tool can read the file.
   - Dropbox Output uploads a local file that an Output Data tool wrote, sequenced with a Control Container.
3. **If only one type's arrow mapping fails** (for example DateTime or SpatialObj), treat it as a fix in the mapping table, not a blocker. The T2 diagnostics record the arrow types Designer actually sends, which gives the mapping to use.
4. Document the FixedDecimal limit (section 4) in v1, or have v1 refuse FixedDecimal fields wider than 15 significant digits.
5. Add a plan risk: "`PyYXDBReader` is an undocumented Designer internal. It may change or disappear in a Designer upgrade." Mitigation: run `run_s4.py` against every supported Designer version before release.
6. Get an answer to the licence question below before v1 ships with YXDB.

## Licence question for a person

Is The Information Lab allowed to publish a tool that loads Designer's undocumented `PyYXDBReader.pyd` from the user's own Designer install?

- The tool never redistributes the module. It only imports it at run time from the install that the user already licenses.
- The module is not part of the published SDK, and no documentation or licence covers third-party use of it.
- The Alteryx SDK and API licence agreement covers the SDK, so a written answer from an Alteryx partner contact is the safest basis.
- If the answer is no, use the file passthrough fallback.

## 1. How the old connector (v1.1.2) handled YXDB

- It ran **in process** on the legacy Python SDK (`EngineDll="Python"`, `ayx_plugin_sdk==0.1b4`, Python 3.8), where the engine's `bin` folder is already importable.
- It imported `PyYXDBReader`. If that failed, it read `HKCU\Software\SRC\Alteryx\LastInstallDir`, added it to `PATH` and `sys.path`, and tried again.
- **Read:** it wrote the download to a temp `.yxdb`, called `read_nparrays()` and built a pandas DataFrame. A comment says datetime columns raised `SystemError` and were skipped. That does not happen in 2026.4.
- **Write:** it mapped pandas dtypes to 10 YXDB types and did not write FixedDecimal, fixed-width strings, Blob or SpatialObj. Its `write_nparrays()` wrapper caught **every exception** and carried on, so a failed write could upload an empty or partial file.
- `utilities/metadata.py` says it was taken from an internal Alteryx repository. Reuse under D2 should stay limited to the idea of a dtype mapping.

## 2. What Designer 2026.4 and SDK 2.6.1 provide

| Item | Finding |
|---|---|
| `bin\PyYXDBReader.pyd` | A Boost.Python extension built for Python 3.13 and the NumPy 2 C API. It depends on `AyxData.dll`, `Base.dll`, `RecordLib.dll`, `SrcDataWrap2.dll` and `python313.dll`. Designer's own Python tool (`ayx` 1.0.70) uses it, so Alteryx rebuilds it for each Designer Python. |
| Interpreter for SDK v2 tools | A v2 tool's `manifest.json` asks for `"version": "3.13"`. `bin\Python\manifest.json` maps `3.13` to `python-3.13.16-embed-amd64\python.exe`. The tool's `main.pyz` bootstrap adds the tool's own `site-packages` with `site.addsitedir`. The tool therefore runs on Designer's embedded 3.13.16 with its own NumPy. A static search of the engine DLLs did not find the launch code. **T1 records the real `sys.executable` and version** in the probe diagnostics. |
| Import path | `bin` is not on a v2 tool's `sys.path` or DLL search path. The probe adds it with `os.add_dll_directory(bin)` and `sys.path.append(bin)`. It finds `bin` from, in order: the SDK's `environment.alteryx_install_dir`, `Path(sys.executable).parents[2]`, then `LastInstallDir` in HKCU and HKLM. |
| Python patch level | The module imports on CPython 3.13.16. It fails on 3.13.5 with "DLL load failed ... The specified procedure could not be found", so it needs 3.13.16 or later. |
| ayx-python-sdk 2.6.1 | No YXDB support. Plugins exchange pyarrow tables. `Field.arrow_type()` defines the SDK's type mapping, which the probe reuses: DateTime is `date64`, Time is `time64[us]`, FixedDecimal is `decimal256(76,36)`, and SpatialObj is a string. Licence: the proprietary Alteryx SDK and API licence. |
| Expect Equal | **AMP only** in 2026.4. On E1 it raises "The Expect Equal tool is not supported in the original engine". The test design works around this (section 6). |

## 3. Survey of YXDB libraries

| Library | Licence | Read | Write | AMP (E2) files | Types | Verdict |
|---|---|---|---|---|---|---|
| **`PyYXDBReader`** (Designer `bin`) | Proprietary. It ships with Designer; the tool would load it, not redistribute it. | Yes | Yes (writes E1) | Reads E2: verified | All 17. Spatial is GeoJSON text; FixedDecimal passes through float64. | **Use, if T1 and T2 pass** |
| [`yxdb`](https://pypi.org/project/yxdb/) 1.1.1 | MIT | Yes | No | No: the header check rejects E2 | No Time type, so types files fail as "not a valid YXDB" | Reader only and incomplete |
| [`sigilyx`](https://pypi.org/project/sigilyx/) 0.4.2 | Apache-2.0 | Yes | Yes (E1) | Failed on both 2026.4 E2 files | Default writes drift the schema: Byte becomes Int16, string sizes shrink, **SpatialObj becomes Blob**. With overrides, it **silently corrupted spatial values**. | Rejected |
| [`openyxdb`](https://pypi.org/project/openyxdb/) 2.0.0 | **GPL-3.0-only** | Yes | Yes (E1) | Failed on both 2026.4 E2 files | Schema drift: FixedDecimal becomes Double, all strings become V_WString, SpatialObj becomes Blob | Rejected: the licence conflicts with bundling the proprietary SDK |
| goyxdb, yxdb-java, yxdb-net | various | Yes | No | not tested | | Not Python, readers only |

SigilYX's README describes the upstream `alteryx/OpenYXDB` as MIT, but the GitHub licence API reports GPL-3.0 for that repository.

## 4. `PyYXDBReader` behaviour that matters for the tool

Found by probing the module directly on 3.13.16. Each row is either handled by the probe code or is a limit to document.

| Behaviour | Consequence | Handling in the probe |
|---|---|---|
| `read_records(n)` always returns `n` entries and pads with `[]` past the end. It never returns an empty list. | An unbounded `while batch:` loop never ends, and the last chunk is over-full. | Reads are bounded by `get_num_records()`, extra entries are trimmed, and an empty row is reported as a short file. |
| `read_records` returns Python rows: dates as `'YYYY-MM-DD'` strings, times as `'HH:MM:SS'`, blobs as `bytearray`, nulls as `None`. `read_nparrays` returns columns. | Two read paths with different shapes. | Both are normalised to the same arrow table. T0c checks the two paths give identical tables. |
| Nulls differ by type in `read_nparrays`: a missing mask for integers and bool, NaN for float and FixedDecimal, NaT for date and time, `None` for strings, blobs and spatial. | Reading only the mask loses nulls for half the types. | `normalise_struct` handles every encoding. |
| **Paths must be absolute** ("Invalid Path"). **The format comes from the extension**, so a `.partial` file fails with "does not identify a known format". | Relative or temp names fail. | Paths are resolved. The config requires an absolute path. Partial files are named `<name>.partial.yxdb`. |
| `create_from_list` needs `PyYXDBReader.FieldType` members; strings and ints raise `TypeError`. | | The writer maps type names to the module's enum. |
| `write_nparrays` needs exact dtypes: `uint8` for Byte, `float64` even for Float, `datetime64[s]` for DateTime (`[ms]` raises "Year is out of valid range"). | | The payload builder casts to the exact dtype and refuses sub-second times rather than truncating them. |
| `list_data` for FixedDecimal or Date **crashes the process** (access violation). | One bad payload kills the tool, with no error message. | Numeric and temporal types are always sent as numpy arrays. |
| **Columns of different lengths are written without error.** The short column is filled with garbage. | Silent corruption. | Column lengths are checked before every write. |
| **A WKT spatial value is written as null.** Only GeoJSON is accepted. | Silent data loss. | Non-GeoJSON spatial values raise an error. |
| **A FixedDecimal value too wide for the field is written as null.** | Silent data loss. | Overflow raises an error. |
| **FixedDecimal passes through float64 in both directions.** In T0c, `123456789012.345678` (19.6) came back as `123456789012.345673`. | Values over 15 significant digits change silently, even on a plain read. | Probe warns for FixedDecimal fields wider than 15 digits. v1 needs a decision (recommendation 4). |
| A string longer than a fixed `String` size is truncated without a warning. | Designer truncates too, but it warns. | Not handled in the probe; v1 should warn. |
| Writes always produce the original (E1) format, even from an AMP source. | Expected; Designer reads both. | None needed. |

## 5. Evidence gathered so far (offline)

All of these ran on the local machine with `scripts/run_s4.py --offline-only --large-rows 1000000`. The engine ran only standard tools. Nothing was installed into Designer, and no Designer settings were changed.

| Test | What it proves | Result |
|---|---|---|
| T0 fixtures | Designer writes `types` (18 fields: all 17 types, with row 3 all null), `edge` and `large` (1M rows) fixtures, once with E1 and once with AMP. | PASS, both engines |
| Harness self-check | Verify workflows pass for identical files and catch real differences. | A file compared with itself passes. The E1 and AMP `types` files differ only in `id` (Byte vs Int32), and only the Field Info metadata check caught it, because Expect Equal treats all integer types as equal. |
| T0c `types_e1`, `types_amp` | The probe's chunked (chunks of 2) and bulk reads give identical arrow tables. `YxdbWriter` writes them back. Designer's AMP verify finds no difference in values, nulls, field names, types, sizes or scales. | **PASS** |
| T0c `large_e1`, `large_amp` (1M rows) | The same at scale. 100k-row chunks. | PASS. The whole offline run took about 30 s. |
| T0c `edge_*` (informational) | Int64 max, empty string vs null, a 100,000-character string, a line geometry, `1e-300`, and an 18-digit FixedDecimal. | Everything passes **except `e_fixed_big`** (float64 precision loss, see section 4). |

## 6. Test design for T1 and T2

Expect Equal only runs on AMP, so each test has two steps:

1. **Probe step, on the engine under test (E1 or AMP).**
   - T1: the probe reads the fixture, and a native Output Data tool saves what the probe produced.
   - T2: a native Input Data tool reads the fixture and the probe writes it to a new YXDB file.
   - The probe's diagnostics record goes to a CSV file, and its `S4DIAG` message goes to the engine log.
2. **Verify step, always on AMP.**
   - A native Input Data tool reads the fixture (expected) and the result file (actual).
   - The verify workflow then runs three checks:
     - Expect Equal on the whole stream.
     - Expect Equal on Field Info output (name, type, size and scale), to catch type and size drift that Expect Equal ignores.
     - One Expect Equal per field, so a failure names the type that broke.

Every fixture runs on both engines. T1 runs with both `chunked` and `bulk` reads for the `types` fixtures. The runner maps each error to its check, for example `[EE field f_datetime] ...`.

**Gating:** the `types` fixtures only. `edge` rows are informational. The large-file rows decide T5.

## 7. Runbook

### Agent

From `spikes/s4-yxdb`:

```powershell
uv sync
uv run pytest
uv run python scripts/build_yxi.py   # prints the .yxi path; check that PyYXDBReader is not bundled
```

### Person: install the probe

1. Close any open workflows you care about in Designer.
2. Double-click `spikes\s4-yxdb\workspace\build\yxi\TilYxdbProbe.yxi`.
3. Install for the current user. It appears as **TIL YXDB Probe (S4 spike)** in the **TIL Spikes** category.
4. Optional UI check: drag the tool onto a canvas and confirm the five settings show, save and reload. Record the outcome in the results table.
5. Tell the agent the probe is installed.

### Agent: run the tests

```powershell
uv run python scripts/run_s4.py                          # T0, T0c, T1 and T2 on both engines
uv run python scripts/run_s4.py --large-rows 10000000    # adds the 10M-row case (about 170 MB)
uv run python scripts/run_s4.py --large-rows 130000000   # over 2 GB; slow, run once
```

Then:

1. Copy rows from `out/results/summary.md` into the table below. The summary replaces home-folder paths with placeholders, but check it before pasting.
2. Engine logs are in `out/logs/`. Diagnostics CSV files are in `out/results/`.
3. From the T2 diagnostics `Schema` column, record the arrow types Designer sends for each Alteryx type.

### Person: uninstall

With Designer closed, delete `%APPDATA%\Alteryx\Tools\TilYxdbProbe_1_0`.

### Pass and fail criteria

| Outcome | Condition | D8 action |
|---|---|---|
| **Pass** | Every gating row passes: T0, T0c, T1 (chunked and bulk) and T2 for `types_e1` and `types_amp`, on both engines. Diagnostics show `ModuleLoaded` true and Python 3.13.16 or later. The large-file rows complete with equal counts and no out-of-memory error. | Keep YXDB in v1 (recommendation 1). |
| **Fixable** | Only individual per-field or metadata checks fail, for example DateTime or SpatialObj, and the T2 `Schema` shows a different arrow type. | Change the mapping in `yxdb_types.py`, rebuild, reinstall and rerun. Try `Spatial=text` for spatial. |
| **Fail** | The probe reports `YxdbModuleUnavailable`, an import or DLL error, the tool process crashes, or records are lost or corrupted on an engine. | YXDB leaves v1, and the file passthrough fallback ships instead (recommendation 2). |
| Informational | `edge` rows: `e_fixed_big` is expected to fail. Any other `edge` failure is a new limit to document. | Document it. |

## 8. Results (to be filled in)

Designer version: ______  Date: ______  Run by: agent (headless) / person (UI)

| Test | Fixture | Engine | Read method | Result | Python (diag) | Records | Seconds | Peak MB | Notes |
|---|---|---|---|---|---|---|---|---|---|
| T1 read | types_e1 | E1 | chunked | | | | | | |
| T1 read | types_e1 | E1 | bulk | | | | | | |
| T1 read | types_e1 | AMP | chunked | | | | | | |
| T1 read | types_e1 | AMP | bulk | | | | | | |
| T1 read | types_amp | E1 | chunked | | | | | | |
| T1 read | types_amp | E1 | bulk | | | | | | |
| T1 read | types_amp | AMP | chunked | | | | | | |
| T1 read | types_amp | AMP | bulk | | | | | | |
| T2 write | types_e1 | E1 | – | | | | | | |
| T2 write | types_e1 | AMP | – | | | | | | |
| T2 write | types_amp | E1 | – | | | | | | |
| T2 write | types_amp | AMP | – | | | | | | |
| T1/T2 | edge_* (informational) | both | chunked | | | | | | |
| T5 large | large, 10M rows | E1 | chunked | | | | | | |
| T5 large | large, 10M rows | AMP | chunked | | | | | | |
| T5 large | large, > 2 GB | E1 | chunked | | | | | | |
| T5 large | large, > 2 GB | AMP | chunked | | | | | | |
| UI | tool opens, saves and reloads its settings | – | – | | – | – | – | – | |

Interpreter facts from the diagnostics:

| Fact | E1 | AMP |
|---|---|---|
| `PythonVersion` | | |
| `PythonExecutable` (scrubbed) | | |
| `BinSource` (how `bin` was found) | | |
| `NumpyVersion` / `PyarrowVersion` | | |
| Arrow types Designer sends (T2 `Schema`): DateTime, Time, Date, FixedDecimal, SpatialObj, Blob | | |

## Sources

- Local inspection of the Designer 2026.4 install: `bin\PyYXDBReader.pyd`, `bin\Python\manifest.json`, the `DesignerBaseTools_vEnv` package `ayx` 1.0.70, an installed v2 tool's `manifest.json`, the Expect Equal help page and sample workflow shipped with Designer.
- ayx-python-sdk 2.6.1: https://pypi.org/project/ayx-python-sdk/2.6.1/ (`core/field.py`, `providers/amp_provider`).
- ayx-plugin-cli 1.4.0: https://pypi.org/project/ayx-plugin-cli/1.4.0/ (`create-yxi`, `yxi_bootstrap.py`).
- yxdb-py: https://github.com/tlarsendataguy-yxdb/yxdb-py
- SigilYX: https://github.com/Sigilweaver/SigilYX
- OpenYXDB fork: https://github.com/Sigilweaver/OpenYXDB. Upstream: https://github.com/alteryx/OpenYXDB.
- AMP and YXDB compatibility: https://help.alteryx.com/current/en/designer/workflows/alteryx-amp-engine/alteryx-engine-and-amp--main-differences.html
