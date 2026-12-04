"""Probe configuration, diagnostics and plugin behaviour with a fake provider."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pytest
from ayx_plugins import probe_support as ps
from ayx_plugins import til_yxdb_probe as probe
from ayx_plugins import yxdb_module
from ayx_python_sdk.core.field import Field, FieldType
from fakes import AlteryxYXDB, add_file, meta, module

ABS = "C:\\data\\f.yxdb"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"Mode": "read", "Path": ABS}, ps.ProbeConfig("read", ABS)),
        (
            {"Mode": {"#text": "WRITE"}, "Path": ABS, "ChunkRows": "5", "ReadMethod": "bulk", "Spatial": "text"},
            ps.ProbeConfig("write", ABS, 5, "bulk", "text"),
        ),
    ],
)
def test_parse_config(raw, expected):
    assert ps.parse_config(raw) == expected


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (None, "Mode"),
        ({"Mode": "read"}, "Path is required"),
        ({"Mode": "read", "Path": "f.yxdb"}, "absolute"),
        ({"Mode": "read", "Path": ABS, "ReadMethod": "x"}, "ReadMethod"),
        ({"Mode": "read", "Path": ABS, "Spatial": "x"}, "Spatial"),
        ({"Mode": "read", "Path": ABS, "ChunkRows": "0"}, "ChunkRows"),
    ],
)
def test_parse_config_rejects(raw, message):
    with pytest.raises(ps.ProbeConfigError, match=message):
        ps.parse_config(raw)


def test_diagnostics_table_and_line():
    diag = {"OK": True, "Records": 3, "Seconds": 1.5, "PeakWorkingSetMB": None, "Path": None}
    table = ps.diagnostics_table(diag)
    assert table.schema.types == [pa.bool_(), pa.int64(), pa.float64(), pa.float64(), pa.string()]
    assert table.column("Path")[0].as_py() == ""
    line = ps.diagnostics_line(diag)
    assert line.startswith(ps.DIAG_PREFIX) and json.loads(line[len(ps.DIAG_PREFIX) :])["Records"] == 3


def test_schema_json_and_file_header(tmp_path):
    schema = pa.schema([Field("a", FieldType.int32, size=4).to_arrow()])
    assert json.loads(ps.schema_json(schema))[0]["meta"]["ayx.type"] == "4"
    path = tmp_path / "h.yxdb"
    path.write_bytes(b"Alteryx e2 Database file\x00\x01")
    assert ps.file_header(str(path)) == "Alteryx e2 Database file"


def test_peak_working_set_is_a_number_on_windows():
    value = ps.peak_working_set_mb()
    assert value is None or value > 0


class Provider:
    def __init__(self, config, install_dir="C:\\Alteryx\\bin"):
        self.tool_config = config
        self.messages: list[tuple[str, str]] = []
        self.written: dict[str, list[pa.Table]] = {}
        self.io = SimpleNamespace(
            info=lambda m: self.messages.append(("info", m)), warn=lambda m: self.messages.append(("warn", m))
        )

        class Env:
            designer_version = "2026.4"

            @property
            def alteryx_install_dir(self):
                if install_dir is None:
                    raise RuntimeError("not received yet")
                return install_dir

        self.environment = Env()

    def write_to_anchor(self, name, table):
        self.written.setdefault(name, []).append(table)

    def diag(self):
        return self.written["Diagnostics"][-1].to_pylist()[0]


@pytest.fixture
def mod(monkeypatch):
    fake = module()
    result = yxdb_module.LoadResult(fake, Path("C:/Alteryx/bin"), "test")
    monkeypatch.setattr(yxdb_module, "load", lambda install_dir=None: result)
    return fake


def test_read_mode_sends_records_and_diagnostics(mod, tmp_path):
    path = add_file(
        tmp_path / "r.yxdb", [meta("n", "int32", 4), meta("d", "fixeddecimal", 19, 6)], [[1, 2.5], [2, None]]
    )
    provider = Provider({"Mode": "read", "Path": path, "ChunkRows": "1"})
    plugin = probe.TilYxdbProbe(provider)
    plugin.on_record_batch(pa.table({"x": [1]}), None)  # ignored in read mode
    plugin.on_complete()
    assert sum(t.num_rows for t in provider.written["Output"]) == 2
    diag = provider.diag()
    assert diag["OK"] and diag["Records"] == 2 and diag["ModuleLoaded"] and diag["BinSource"] == "test"
    assert "FixedDecimal field d" in diag["Warnings"]
    assert any(m.startswith(ps.DIAG_PREFIX) for _, m in provider.messages)


def test_read_mode_failure_reports_and_raises(mod, tmp_path):
    provider = Provider({"Mode": "read", "Path": str(tmp_path / "missing.yxdb")}, install_dir=None)
    plugin = probe.TilYxdbProbe(provider)
    with pytest.raises(Exception, match="not found"):
        plugin.on_complete()
    assert provider.diag()["OK"] is False and "not found" in provider.diag()["Message"]


def test_module_unavailable_is_reported(monkeypatch, tmp_path):
    def unavailable(install_dir=None):
        raise yxdb_module.YxdbModuleUnavailable("no module")

    monkeypatch.setattr(yxdb_module, "load", unavailable)
    provider = Provider({"Mode": "read", "Path": str(tmp_path / "f.yxdb")})
    with pytest.raises(yxdb_module.YxdbModuleUnavailable):
        probe.TilYxdbProbe(provider).on_complete()
    assert provider.diag()["ModuleLoaded"] is False and provider.diag()["CandidatesChecked"]


def batch(n):
    return pa.Table.from_arrays(
        [pa.array(range(n), pa.int32())], schema=pa.schema([Field("n", FieldType.int32, size=4).to_arrow()])
    )


def test_write_mode_streams_batches_and_verifies(mod, tmp_path):
    target = tmp_path / "w.yxdb"
    provider = Provider({"Mode": "write", "Path": str(target)})
    plugin = probe.TilYxdbProbe(provider)
    plugin.on_record_batch(batch(2), None)
    plugin.on_record_batch(batch(3), None)
    plugin.on_incoming_connection_complete(None)
    plugin.on_complete()
    assert target.is_file()
    assert provider.written["Output"][0].to_pylist() == [{"Path": str(target), "RecordsWritten": 5}]
    assert provider.diag()["OK"] and json.loads(provider.diag()["Schema"])[0]["name"] == "n"


def test_write_mode_error_is_raised_once_and_not_swallowed(mod, tmp_path):
    AlteryxYXDB.fail_on_write = RuntimeError("disk full")
    provider = Provider({"Mode": "write", "Path": str(tmp_path / "w.yxdb")})
    plugin = probe.TilYxdbProbe(provider)
    with pytest.raises(RuntimeError, match="disk full"):
        plugin.on_record_batch(batch(2), None)
    plugin.on_record_batch(batch(2), None)
    plugin.on_complete()
    assert len(provider.written["Diagnostics"]) == 1 and provider.diag()["OK"] is False
    assert list(tmp_path.iterdir()) == []


def test_write_mode_without_records_is_an_error(mod, tmp_path):
    provider = Provider({"Mode": "write", "Path": str(tmp_path / "w.yxdb")})
    with pytest.raises(RuntimeError, match="no records"):
        probe.TilYxdbProbe(provider).on_complete()
