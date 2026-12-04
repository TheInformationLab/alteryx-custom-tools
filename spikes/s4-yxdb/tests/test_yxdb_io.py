"""Bounded reads and verified writes, against a fake PyYXDBReader."""

from __future__ import annotations

import numpy as np
import pyarrow as pa
import pytest
from ayx_plugins import yxdb_io as io
from ayx_python_sdk.core.field import Field, FieldType
from fakes import AlteryxYXDB, add_file, int_struct, meta, module


@pytest.fixture
def mod():
    return module()


def rows(n):
    return [[i] for i in range(n)]


def test_iter_row_chunks_is_bounded_by_record_count(mod, tmp_path):
    path = add_file(tmp_path / "a.yxdb", [meta("n", "int32", 4)], rows(5))
    reader = io.open_reader(mod, path)
    chunks = list(io.iter_row_chunks(reader, 2))
    assert [len(c) for c in chunks] == [2, 2, 1]
    assert [r[0] for c in chunks for r in c] == list(range(5))
    assert reader.calls == 3


def test_iter_row_chunks_trims_an_overfull_last_chunk(tmp_path):
    reader = type("R", (), {"get_num_records": lambda s: 3, "read_records": lambda s, n: [[1]] * (n + 2)})()
    assert sum(len(c) for c in io.iter_row_chunks(reader, 2)) == 3


def test_iter_row_chunks_reports_a_short_file(mod, tmp_path):
    path = add_file(tmp_path / "a.yxdb", [meta("n", "int32", 4)], rows(3), count=5)
    with pytest.raises(io.YxdbReadError, match="read 3 of 5"):
        list(io.iter_row_chunks(io.open_reader(mod, path), 2))


def test_iter_row_chunks_rejects_zero_chunk(mod, tmp_path):
    path = add_file(tmp_path / "a.yxdb", [meta("n", "int32", 4)], rows(1))
    with pytest.raises(ValueError):
        list(io.iter_row_chunks(io.open_reader(mod, path), 0))


def test_read_tables_chunked(mod, tmp_path):
    path = add_file(tmp_path / "a.yxdb", [meta("n", "int32", 4)], rows(5))
    tables = list(io.read_tables(mod, path, chunk_rows=2))
    assert [t.num_rows for t in tables] == [2, 2, 1]
    assert pa.concat_tables(tables).column("n").to_pylist() == list(range(5))


def test_read_tables_empty_file_yields_schema_only(mod, tmp_path):
    path = add_file(tmp_path / "a.yxdb", [meta("n", "int32", 4)], [])
    (table,) = io.read_tables(mod, path)
    assert table.num_rows == 0 and table.column_names == ["n"]


def test_read_tables_bulk(mod, tmp_path):
    path = add_file(tmp_path / "a.yxdb", [meta("n", "int32", 4)], rows(2), structs=[int_struct([4, 0], [False, True])])
    (table,) = io.read_tables(mod, path, bulk=True)
    assert table.column("n").to_pylist() == [4, None]


def test_read_tables_bulk_length_mismatch(mod, tmp_path):
    path = add_file(tmp_path / "a.yxdb", [meta("n", "int32", 4)], rows(3), structs=[int_struct([4, 0])])
    with pytest.raises(io.YxdbReadError, match="expected 3"):
        list(io.read_tables(mod, path, bulk=True))


def test_open_reader_missing_file(mod, tmp_path):
    with pytest.raises(io.YxdbReadError, match="not found"):
        io.open_reader(mod, tmp_path / "missing.yxdb")


def test_open_reader_resolves_relative_paths(mod, tmp_path, monkeypatch):
    add_file(tmp_path / "a.yxdb", [meta("n", "int32", 4)], rows(1))
    monkeypatch.chdir(tmp_path)
    assert io.read_meta(mod, "a.yxdb")[1] == 1


def table(n=3):
    fields = [Field("n", FieldType.int32, size=4).to_arrow(), Field("s", FieldType.v_wstring, size=10).to_arrow()]
    return pa.Table.from_arrays([pa.array(range(n), pa.int32()), pa.array(["x"] * n)], schema=pa.schema(fields))


def test_write_tables_writes_partial_then_moves_into_place(mod, tmp_path):
    target = tmp_path / "out" / "w.yxdb"
    assert io.write_tables(mod, target, [table(2), table(0), table(3)]) == 5
    assert target.is_file() and not (tmp_path / "out" / "w.partial.yxdb").exists()


def test_writer_partial_name_keeps_yxdb_extension(mod, tmp_path):
    assert io.YxdbWriter(mod, tmp_path / "w.yxdb").partial.name == "w.partial.yxdb"


def test_write_error_propagates_and_removes_partial(mod, tmp_path):
    AlteryxYXDB.fail_on_write = RuntimeError("disk full")
    with pytest.raises(RuntimeError, match="disk full"):
        io.write_tables(mod, tmp_path / "w.yxdb", [table()])
    assert list(tmp_path.iterdir()) == []


def test_write_count_mismatch_is_an_error(mod, tmp_path):
    AlteryxYXDB.count_override = 2
    with pytest.raises(io.YxdbWriteError, match="file holds 2"):
        io.write_tables(mod, tmp_path / "w.yxdb", [table(3)])
    assert not (tmp_path / "w.yxdb").exists()


def test_write_schema_change_is_an_error(mod, tmp_path):
    other = pa.table({"other": pa.array([1])})
    with pytest.raises(io.YxdbWriteError, match="Schema changed"):
        io.write_tables(mod, tmp_path / "w.yxdb", [table(), other])


def test_write_column_length_mismatch_is_caught_before_writing(mod, tmp_path, monkeypatch):
    short = io.ColumnPayload(True, np.array([1], dtype=np.int32), [], None)
    monkeypatch.setattr(io, "column_payload", lambda field, column: short)
    with pytest.raises(io.YxdbWriteError, match="Column lengths"):
        io.write_tables(mod, tmp_path / "w.yxdb", [table(3)])


def test_finish_without_data_is_an_error(mod, tmp_path):
    with pytest.raises(io.YxdbWriteError, match="No schema"):
        io.write_tables(mod, tmp_path / "w.yxdb", [])


def test_writer_passes_field_type_enums_to_the_module(mod, tmp_path):
    writer = io.YxdbWriter(mod, tmp_path / "w.yxdb")
    writer.write(table())
    created = next(v for k, v in __import__("fakes").FILES.items() if k.endswith("w.partial.yxdb"))
    assert [m["type"].name for m in created["meta"]] == ["int32", "v_wstring"]
    writer.abort()
