"""Test doubles for PyYXDBReader that reproduce the behaviour seen in Designer 2026.4.

- ``read_records(n)`` always returns ``n`` entries and pads with ``[]`` past the end;
  it never returns an empty list, so an unbounded loop never stops.
- ``open`` rejects relative paths and files that do not end in ``.yxdb``.
- ``create_from_list`` needs ``FieldType`` enum members, not strings or ints.
- ``write_nparrays`` rejects a numpy dtype that does not match the field type.
"""

from __future__ import annotations

import enum
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np

FieldType = enum.Enum(
    "FieldType",
    "bool byte int16 int32 int64 fixeddecimal float double string wstring v_string v_wstring "
    "date time datetime blob spatialobj",
)
NUMPY_DTYPES = {
    "bool": "bool",
    "byte": "uint8",
    "int16": "int16",
    "int32": "int32",
    "int64": "int64",
    "float": "float64",
    "double": "float64",
    "fixeddecimal": "float64",
    "date": "datetime64[D]",
    "time": "timedelta64[s]",
    "datetime": "datetime64[s]",
}
FILES: dict[str, dict] = {}


class Numpy_Struct:  # noqa: N801 - mirrors the module's class name
    def __init__(self, is_numpy=True, numpy_array=None, list_data=None, missing_mask=None):
        self.is_numpy = is_numpy
        self.numpy_array = numpy_array
        self.list_data = list_data if list_data is not None else []
        self.has_missing_mask = missing_mask is not None
        self.missing_mask = missing_mask


def _check_path(path: str) -> None:
    if not os.path.isabs(path):
        raise RuntimeError(f'Invalid Path: "{path}"')
    if not path.lower().endswith(".yxdb"):
        raise RuntimeError("The filename or connection string does not identify a known format.")


class AlteryxYXDB:
    """In-memory fake. ``FILES[path]`` holds meta, rows and an optional count override."""

    count_override: int | None = None
    fail_on_write: Exception | None = None

    def __init__(self):
        self.path = None
        self.pos = 0
        self.calls = 0

    # read side
    def open(self, path):
        _check_path(path)
        if path not in FILES:
            raise RuntimeError("file not found")
        self.path, self.pos = path, 0

    def get_record_meta(self):
        return [dict(m) for m in FILES[self.path]["meta"]]

    def get_num_records(self):
        data = FILES[self.path]
        return data.get("count", len(data["rows"]))

    def read_records(self, n):
        self.calls += 1
        if self.calls > 10_000:
            raise AssertionError("unbounded read loop")
        rows = FILES[self.path]["rows"][self.pos : self.pos + n]
        self.pos += len(rows)
        return [list(r) for r in rows] + [[] for _ in range(n - len(rows))]

    def read_nparrays(self):
        return FILES[self.path]["structs"]

    # write side
    def create_from_list(self, path, meta):
        _check_path(path)
        for m in meta:
            if not isinstance(m["type"], FieldType):
                raise TypeError("No registered converter was able to produce a C++ rvalue of type enum")
        self.path = path
        FILES[path] = {"meta": meta, "rows": []}
        Path(path).write_bytes(b"Alteryx Database File\x00")

    def write_nparrays(self, structs):
        if AlteryxYXDB.fail_on_write:
            raise AlteryxYXDB.fail_on_write
        meta = FILES[self.path]["meta"]
        for i, (m, s) in enumerate(zip(meta, structs, strict=True)):
            expected = NUMPY_DTYPES.get(m["type"].name)
            if s.is_numpy and (expected is None or str(s.numpy_array.dtype) != expected):
                raise RuntimeError(f'Metadata and dtype mismatch at index "{i}".')
        length = len(structs[0].numpy_array) if structs[0].is_numpy else len(structs[0].list_data)
        FILES[self.path]["rows"].extend([None] * length)
        if AlteryxYXDB.count_override is not None:
            FILES[self.path]["count"] = AlteryxYXDB.count_override

    def close(self):
        pass


def module() -> SimpleNamespace:
    """A fresh fake module namespace."""
    FILES.clear()
    AlteryxYXDB.count_override = None
    AlteryxYXDB.fail_on_write = None
    return SimpleNamespace(AlteryxYXDB=AlteryxYXDB, Numpy_Struct=Numpy_Struct, FieldType=FieldType, __file__="fake.pyd")


def add_file(path: str | Path, meta: list[dict], rows: list[list], **extra) -> str:
    key = str(Path(path).resolve())
    Path(key).write_bytes(b"Alteryx Database File\x00")
    FILES[key] = {"meta": meta, "rows": rows, **extra}
    return key


def meta(name: str, type_name: str, size: int = 0, scale: int = -1) -> dict:
    return {"name": name, "type": FieldType[type_name], "size": size, "scale": scale, "source": "", "description": ""}


def int_struct(values, mask=None) -> Numpy_Struct:
    return Numpy_Struct(True, np.array(values, dtype=np.int32), None, None if mask is None else np.array(mask))
