"""T0c: exercise the probe's read/write code against the real PyYXDBReader, outside Designer.

Reads each fixture chunked (tiny chunks for small files, to cross chunk
boundaries) and bulk, checks both give the same arrow table, writes it
back with ``YxdbWriter`` and leaves the result for an AMP verify workflow. This proves
the mapping code with the real module; it does not prove the Designer <-> arrow bridge.

Run with the uv interpreter, which must be Python 3.13.16 or later.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "workspace" / "backend"))

from ayx_plugins import yxdb_module  # noqa: E402
from ayx_plugins.yxdb_io import DEFAULT_CHUNK_ROWS, read_meta, read_tables, write_tables  # noqa: E402

SMALL_FILE_ROWS = 1000


def check(module, fixture: Path, target: Path, chunk_rows: int) -> str:
    _, count = read_meta(module, fixture)
    if count > SMALL_FILE_ROWS:
        chunk_rows = DEFAULT_CHUNK_ROWS
    chunked = list(read_tables(module, fixture, chunk_rows=chunk_rows))
    bulk = list(read_tables(module, fixture, bulk=True))
    import pyarrow as pa

    chunked_table = pa.concat_tables(chunked)
    if not chunked_table.equals(bulk[0], check_metadata=True):
        return f"FAIL chunked and bulk reads differ for {fixture.name}"
    count = write_tables(module, target, chunked)
    return f"OK   {fixture.name}: {chunked_table.num_rows} rows in {len(chunked)} chunks; wrote {count}"


def main(argv: list[str]) -> int:
    fixtures, out = Path(argv[1]), Path(argv[2])
    chunk_rows = int(argv[3]) if len(argv) > 3 else 2
    module = yxdb_module.load().module
    failed = False
    for fixture in sorted(fixtures.glob("*.yxdb")):
        try:
            line = check(module, fixture, out / f"offline_{fixture.name}", chunk_rows)
        except Exception as exc:  # report every fixture, then fail overall
            line = f"FAIL {fixture.name}: {type(exc).__name__}: {exc}"
        failed |= line.startswith("FAIL")
        print(line, flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
