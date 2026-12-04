"""Bounded YXDB reads and verified YXDB writes on top of ``PyYXDBReader``.

Both classes take the loaded module (or a fake with the same surface) so they can be
unit-tested without Designer.
"""

from __future__ import annotations

import os
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pyarrow as pa

from .yxdb_types import (
    ColumnPayload,
    WriteField,
    column_payload,
    columns_to_table,
    normalise_struct,
    rows_to_table,
    write_field,
)

DEFAULT_CHUNK_ROWS = 100_000
PARTIAL_INFIX = ".partial"  # the module picks the format from the extension, so keep .yxdb last


class YxdbReadError(RuntimeError):
    """The file could not be read completely."""


class YxdbWriteError(RuntimeError):
    """The file could not be written completely."""


def iter_row_chunks(reader: Any, chunk_rows: int = DEFAULT_CHUNK_ROWS) -> Iterator[list]:
    """Yield ``read_records`` chunks, bounded by ``get_num_records()``.

    ``read_records(n)`` never signals end of file: past the last record it pads the
    result with empty lists, and it always returns ``n`` entries. The loop therefore
    asks only for what remains, trims any extra entries and treats an empty row as a
    short file.
    """
    if chunk_rows < 1:
        raise ValueError("chunk_rows must be at least 1")
    total = int(reader.get_num_records())
    done = 0
    while done < total:
        want = min(chunk_rows, total - done)
        chunk = list(reader.read_records(want))[:want]
        if len(chunk) < want or any(len(row) == 0 for row in chunk):
            got = done + sum(1 for row in chunk if len(row))
            raise YxdbReadError(f"File ended early: read {got} of {total} records")
        done += want
        yield chunk


def open_reader(module: Any, path: str | os.PathLike) -> Any:
    """Open a YXDB file with the module and return the reader.

    The module rejects relative paths, so the path is always made absolute.
    """
    path = Path(path).resolve()
    if not path.is_file():
        raise YxdbReadError(f"YXDB file not found: {path}")
    reader = module.AlteryxYXDB()
    reader.open(str(path))
    return reader


def read_tables(
    module: Any,
    path: str | os.PathLike,
    chunk_rows: int = DEFAULT_CHUNK_ROWS,
    bulk: bool = False,
    spatial_as_text: bool = False,
) -> Iterator[pa.Table]:
    """Yield the file as arrow tables: chunked via ``read_records`` or bulk via ``read_nparrays``."""
    reader = open_reader(module, path)
    try:
        metas = reader.get_record_meta()
        if bulk:
            total = int(reader.get_num_records())
            columns = [normalise_struct(s) for s in reader.read_nparrays()]
            lengths = {len(c) for c in columns}
            if columns and lengths != {total}:
                raise YxdbReadError(f"read_nparrays returned {sorted(lengths)} rows; expected {total}")
            yield columns_to_table(metas, columns, spatial_as_text)
            return
        yielded = False
        for rows in iter_row_chunks(reader, chunk_rows):
            yielded = True
            yield rows_to_table(metas, rows, spatial_as_text)
        if not yielded:
            yield rows_to_table(metas, [], spatial_as_text)
    finally:
        reader.close()


def read_meta(module: Any, path: str | os.PathLike) -> tuple[list[dict], int]:
    """Return the file's field metadata and record count."""
    reader = open_reader(module, path)
    try:
        return list(reader.get_record_meta()), int(reader.get_num_records())
    finally:
        reader.close()


class YxdbWriter:
    """Write arrow tables to a YXDB file in chunks, then verify the record count.

    Data goes to ``<stem>.partial.yxdb`` and is renamed only after the count check passes, so
    a failed write never leaves a file that looks complete. Errors are never swallowed.
    """

    def __init__(self, module: Any, path: str | os.PathLike) -> None:
        self.module = module
        self.path = Path(path).resolve()
        self.partial = self.path.with_name(self.path.stem + PARTIAL_INFIX + self.path.suffix)
        self.fields: list[WriteField] | None = None
        self.rows_written = 0
        self._handle: Any = None

    def _open(self, schema: pa.Schema) -> None:
        self.fields = [write_field(f) for f in schema]
        meta = [
            {"name": f.name, "type": getattr(self.module.FieldType, f.type), "size": f.size, "scale": f.scale}
            for f in self.fields
        ]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.partial.unlink(missing_ok=True)
        handle = self.module.AlteryxYXDB()
        handle.create_from_list(str(self.partial), meta)
        self._handle = handle

    def _struct(self, payload: ColumnPayload) -> Any:
        struct = self.module.Numpy_Struct()
        struct.is_numpy = payload.is_numpy
        struct.numpy_array = payload.numpy_array
        struct.list_data = payload.list_data
        struct.has_missing_mask = payload.missing_mask is not None
        struct.missing_mask = payload.missing_mask
        return struct

    def write(self, table: pa.Table) -> None:
        """Append one table. The first table fixes the schema."""
        if self._handle is None:
            self._open(table.schema)
        names = [f.name for f in self.fields or []]
        if table.schema.names != names:
            raise YxdbWriteError(f"Schema changed between batches: {table.schema.names} vs {names}")
        if table.num_rows == 0:
            return
        payloads = [column_payload(f, table.column(i)) for i, f in enumerate(self.fields or [])]
        bad = {f.name: len(p) for f, p in zip(self.fields or [], payloads, strict=True) if len(p) != table.num_rows}
        if bad:
            raise YxdbWriteError(f"Column lengths differ from {table.num_rows} rows: {bad}")
        self._handle.write_nparrays([self._struct(p) for p in payloads])
        self.rows_written += table.num_rows

    def finish(self) -> int:
        """Close, verify the record count and move the file into place. Returns the count."""
        if self._handle is None:
            raise YxdbWriteError("No schema received, so there is nothing to write")
        self._handle.close()
        self._handle = None
        _, count = read_meta(self.module, self.partial)
        if count != self.rows_written:
            raise YxdbWriteError(f"Wrote {self.rows_written} records but the file holds {count}")
        os.replace(self.partial, self.path)
        return count

    def abort(self) -> None:
        """Close and delete the partial file after a failure."""
        handle, self._handle = self._handle, None
        try:
            if handle is not None:
                handle.close()
        finally:
            self.partial.unlink(missing_ok=True)


def write_tables(module: Any, path: str | os.PathLike, tables: Sequence[pa.Table]) -> int:
    """Write tables to ``path`` and return the verified record count."""
    writer = YxdbWriter(module, path)
    try:
        for table in tables:
            writer.write(table)
        return writer.finish()
    except BaseException:
        writer.abort()
        raise
