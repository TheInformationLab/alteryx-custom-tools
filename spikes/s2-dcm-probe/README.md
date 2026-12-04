# Spike S2: DCM probe tools (Desktop stage)

Throwaway probe tools for [spike S2](../../docs/spikes/s2-dcm.md). Not for release.

Two tool packages, `TilDcmProbeA` and `TilDcmProbeB`, register identical DCM schemas in the
`tildropbox` namespace. Each reads the connection picked in its UI with
`provider.dcm.get_connection` and outputs one redacted record: key paths and value types, the
secret's length and the first 12 hex characters of its SHA-256. Never the value.

## Layout

```text
shared/
  schemas/          single schema source: DataSources/, Credentials/, Connections/
  dcm_probe_core/   Python package bundled into both tools (redaction + plugin base)
  ui/src/           UI source copied into both tools at build time
probe-a/, probe-b/  ayx-plugin-cli 1.4.0 workspaces (thin backends, CLI scaffold)
workflows/          headless test workflow template (placeholders filled by s2_check.py)
scripts/
  build_probes.py   stage, copy schemas into DcmSchemas/<Tool>_<ver>/, build, verify .yxi
  s2_check.py       marker secret, headless engine run, hash check, leak scan
tests/              unit tests (no Designer needed)
```

## Setup

Requires uv, Node 18+ and npm. Run everything from this folder.

```powershell
uv sync                                    # Python 3.13.16 + pinned CLI/SDK in .venv
npm ci --prefix probe-a/ui/TilDcmProbeA
npm ci --prefix probe-b/ui/TilDcmProbeB
```

## Check, test and build

```powershell
uv run ruff check . ; uv run ruff format --check .
uv run pytest
uv run python scripts/build_probes.py      # writes dist/identical/*.yxi and dist/mismatch/*.yxi
```

Each tool takes several minutes to build: the CLI pip-installs the SDK's dependencies and runs
webpack. The build fails if any schema, the namespace, the version or the shared package is
missing from a built `.yxi`.

The CLI template's `tsconfig.json` does not type-check `src/`. To check the UI, after a build:

```powershell
cd build/identical/probe-a/ui/TilDcmProbeA
npx tsc --noEmit --strict --jsx react --esModuleInterop --moduleResolution node --target esnext --module esnext --skipLibCheck src/index.tsx src/dcmClient.ts custom.d.ts
```

## Headless check

See the runbook in [docs/spikes/s2-dcm.md](../../docs/spikes/s2-dcm.md). In short:

```powershell
uv run python scripts/s2_check.py new-marker            # once; writes .local/marker.txt
uv run python scripts/s2_check.py run --from-workflow <saved.yxmd> [--probes A|B|AB]
uv run python scripts/s2_check.py scan                  # leak scan only
```

`.local/` holds the marker and run folders and is gitignored. The marker is a random test
value, never a real token.
