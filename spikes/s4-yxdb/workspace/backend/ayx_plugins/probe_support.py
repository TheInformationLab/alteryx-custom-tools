"""Configuration and diagnostics for the S4 probe tool."""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Any

import pyarrow as pa

from .yxdb_io import DEFAULT_CHUNK_ROWS

MODES = ("read", "write")
READ_METHODS = ("chunked", "bulk")
SPATIAL_OPTIONS = ("spatialobj", "text")
DIAG_PREFIX = "S4DIAG "


class ProbeConfigError(ValueError):
    """The tool configuration is invalid."""


@dataclass(frozen=True)
class ProbeConfig:
    """Parsed tool configuration."""

    mode: str
    path: str
    chunk_rows: int = DEFAULT_CHUNK_ROWS
    read_method: str = "chunked"
    spatial: str = "spatialobj"


def _text(value: Any) -> str:
    if isinstance(value, Mapping):
        value = value.get("#text") or value.get("@value")
    return "" if value is None else str(value).strip()


def parse_config(raw: Mapping[str, Any] | None) -> ProbeConfig:
    """Validate the ``<Configuration>`` dictionary the SDK passes in."""
    raw = raw or {}
    mode = _text(raw.get("Mode")).lower()
    path = _text(raw.get("Path"))
    method = _text(raw.get("ReadMethod")).lower() or "chunked"
    spatial = _text(raw.get("Spatial")).lower() or "spatialobj"
    chunk_text = _text(raw.get("ChunkRows")) or str(DEFAULT_CHUNK_ROWS)
    if mode not in MODES:
        raise ProbeConfigError(f"Mode must be one of {MODES}; got {mode!r}")
    if not path:
        raise ProbeConfigError("Path is required")
    if not PureWindowsPath(path).is_absolute():
        raise ProbeConfigError(f"Path must be absolute; got {path!r}")
    if method not in READ_METHODS:
        raise ProbeConfigError(f"ReadMethod must be one of {READ_METHODS}; got {method!r}")
    if spatial not in SPATIAL_OPTIONS:
        raise ProbeConfigError(f"Spatial must be one of {SPATIAL_OPTIONS}; got {spatial!r}")
    if not chunk_text.isdigit() or int(chunk_text) < 1:
        raise ProbeConfigError(f"ChunkRows must be a positive whole number; got {chunk_text!r}")
    return ProbeConfig(mode, path, int(chunk_text), method, spatial)


def peak_working_set_mb() -> float | None:
    """Return this process's peak working set in MB on Windows, else None."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.WinDLL("psapi")
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return round(counters.PeakWorkingSetSize / 2**20, 1)


def schema_json(schema: pa.Schema) -> str:
    """Describe an arrow schema, including ``ayx.*`` field metadata, as JSON."""
    fields = []
    for f in schema:
        meta = {k.decode(): v.decode(errors="replace") for k, v in (f.metadata or {}).items()}
        fields.append({"name": f.name, "arrow": str(f.type), "meta": meta})
    return json.dumps(fields, ensure_ascii=False)


def base_diagnostics(config: ProbeConfig | None, provider: Any) -> dict[str, Any]:
    """Collect interpreter and environment facts before any YXDB work."""
    import numpy
    from ayx_python_sdk.version import version as sdk_version

    env = getattr(provider, "environment", None)

    def env_value(name: str) -> str:
        try:
            return str(getattr(env, name))
        except Exception as exc:  # diagnostics must not stop the probe
            return f"<{type(exc).__name__}: {exc}>"

    return {
        "Mode": config.mode if config else "",
        "Path": config.path if config else "",
        "OK": False,
        "Message": "",
        "PythonVersion": sys.version.split()[0],
        "PythonExecutable": sys.executable,
        "PythonBasePrefix": sys.base_prefix,
        "SysPath": ";".join(sys.path),
        "DesignerVersion": env_value("designer_version"),
        "SdkInstallDir": env_value("alteryx_install_dir"),
        "NumpyVersion": numpy.__version__,
        "PyarrowVersion": pa.__version__,
        "SdkVersion": str(sdk_version),
        "ModuleLoaded": False,
        "ModulePath": "",
        "BinDir": "",
        "BinSource": "",
        "CandidatesChecked": "",
        "Records": 0,
        "Seconds": 0.0,
        "PeakWorkingSetMB": None,
        "Schema": "",
        "FileHeader": "",
        "Warnings": "",
    }


def file_header(path: str) -> str:
    """Return the readable start of a YXDB header ("Alteryx Database File" or "Alteryx e2 ...")."""
    with open(path, "rb") as handle:
        return handle.read(64).split(b"\x00")[0].decode("ascii", errors="replace")


def diagnostics_table(diag: Mapping[str, Any]) -> pa.Table:
    """One-row diagnostics table with stable column types."""
    columns, fields = [], []
    for key, value in diag.items():
        if key in ("OK", "ModuleLoaded"):
            arrow_type = pa.bool_()
        elif key == "Records":
            arrow_type = pa.int64()
        elif key in ("Seconds", "PeakWorkingSetMB"):
            arrow_type = pa.float64()
        else:
            arrow_type, value = pa.string(), "" if value is None else str(value)
        fields.append(pa.field(key, arrow_type))
        columns.append(pa.array([value], arrow_type))
    return pa.Table.from_arrays(columns, schema=pa.schema(fields))


def diagnostics_line(diag: Mapping[str, Any]) -> str:
    """Single log line the headless runner parses from the engine output."""
    return DIAG_PREFIX + json.dumps(dict(diag), ensure_ascii=True, default=str)
