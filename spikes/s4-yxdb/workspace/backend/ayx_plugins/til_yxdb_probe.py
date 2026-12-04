"""Spike S4 probe: read or write YXDB from an SDK v2 tool through Designer's PyYXDBReader.

Not for release. Two modes, set in the tool configuration:

- ``read``: reads ``Path`` and sends its records to the ``Output`` anchor.
- ``write``: writes the records arriving on ``Input`` to ``Path`` and sends one summary
  record to ``Output``.

Both modes send one diagnostics record to the ``Diagnostics`` anchor and log the same
facts as an ``S4DIAG`` message. Any failure is reported as a tool error, never swallowed.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import pyarrow as pa
from ayx_python_sdk.core import PluginV2

from . import yxdb_module
from .probe_support import (
    ProbeConfig,
    base_diagnostics,
    diagnostics_line,
    diagnostics_table,
    file_header,
    parse_config,
    peak_working_set_mb,
    schema_json,
)
from .yxdb_io import YxdbWriter, read_meta, read_tables
from .yxdb_types import precision_warnings

if TYPE_CHECKING:
    from ayx_python_sdk.core.constants import Anchor
    from ayx_python_sdk.providers.amp_provider.amp_provider_v2 import AMPProviderV2

OUTPUT = "Output"
DIAGNOSTICS = "Diagnostics"


class TilYxdbProbe(PluginV2):
    """S4 probe plugin."""

    def __init__(self, provider: AMPProviderV2) -> None:
        """Parse the configuration. An invalid configuration fails the tool at init."""
        self.provider = provider
        self.config: ProbeConfig = parse_config(provider.tool_config)
        self.diag: dict[str, Any] = base_diagnostics(self.config, provider)
        self.started = time.perf_counter()
        self.writer: YxdbWriter | None = None
        self.failed = False

    # --- shared helpers --------------------------------------------------------

    def _install_dir(self) -> str | None:
        try:
            return str(self.provider.environment.alteryx_install_dir)
        except RuntimeError:
            return None

    def _load_module(self) -> Any:
        try:
            result = yxdb_module.load(self._install_dir())
        except yxdb_module.YxdbModuleUnavailable:
            self.diag["CandidatesChecked"] = "; ".join(
                f"{s}: {p}" for s, p in yxdb_module.candidate_dirs(self._install_dir(), self.diag["PythonExecutable"])
            )
            raise
        self.diag.update(
            ModuleLoaded=True,
            ModulePath=str(getattr(result.module, "__file__", "")),
            BinDir=str(result.bin_dir),
            BinSource=result.source,
            CandidatesChecked="; ".join(result.checked),
        )
        return result.module

    def _emit_diagnostics(self, ok: bool, message: str = "") -> None:
        self.diag.update(
            OK=ok,
            Message=message,
            Seconds=round(time.perf_counter() - self.started, 3),
            PeakWorkingSetMB=peak_working_set_mb(),
        )
        self.provider.io.info(diagnostics_line(self.diag))
        self.provider.write_to_anchor(DIAGNOSTICS, diagnostics_table(self.diag))

    def _warn(self, warnings: list[str]) -> None:
        for warning in warnings:
            self.provider.io.warn(warning)
        self.diag["Warnings"] = " | ".join(warnings)

    def _fail(self, exc: BaseException) -> None:
        self.failed = True
        self._emit_diagnostics(False, f"{type(exc).__name__}: {exc}")

    # --- write mode ------------------------------------------------------------

    def on_record_batch(self, batch: pa.Table, anchor: Anchor) -> None:
        """Write mode: append each incoming batch to the YXDB file."""
        if self.config.mode != "write":
            return
        if self.failed:
            return
        try:
            if self.writer is None:
                module = self._load_module()
                self.diag["Schema"] = schema_json(batch.schema)
                self.writer = YxdbWriter(module, self.config.path)
            first = self.writer.fields is None
            self.writer.write(batch)
            if first:
                self._warn(precision_warnings([(f.name, f.type, f.size) for f in self.writer.fields or []]))
        except BaseException as exc:
            if self.writer is not None:
                self.writer.abort()
            self._fail(exc)
            raise

    def on_incoming_connection_complete(self, anchor: Anchor) -> None:
        """Nothing to do: the write is finished in ``on_complete``."""

    def _finish_write(self) -> None:
        if self.writer is None:
            raise RuntimeError("Write mode received no records and no schema; nothing was written")
        count = self.writer.finish()
        self.diag.update(Records=count, FileHeader=file_header(self.config.path))
        summary = pa.table({"Path": [self.config.path], "RecordsWritten": pa.array([count], pa.int64())})
        self.provider.write_to_anchor(OUTPUT, summary)

    # --- read mode -------------------------------------------------------------

    def _read(self) -> None:
        module = self._load_module()
        metas, count = read_meta(module, self.config.path)
        self._warn(precision_warnings([(m["name"], m["type"], m.get("size", 0)) for m in metas]))
        self.diag["FileHeader"] = file_header(self.config.path)
        sent = 0
        for table in read_tables(
            module,
            self.config.path,
            chunk_rows=self.config.chunk_rows,
            bulk=self.config.read_method == "bulk",
            spatial_as_text=self.config.spatial == "text",
        ):
            if not self.diag["Schema"]:
                self.diag["Schema"] = schema_json(table.schema)
            self.provider.write_to_anchor(OUTPUT, table)
            sent += table.num_rows
        if sent != count:
            raise RuntimeError(f"Sent {sent} records but the file holds {count}")
        self.diag["Records"] = sent

    def on_complete(self) -> None:
        """Read mode does its work here; write mode verifies and closes the file."""
        if self.failed:
            return
        try:
            if self.config.mode == "read":
                self._read()
            else:
                self._finish_write()
        except BaseException as exc:
            if self.writer is not None:
                self.writer.abort()
            self._fail(exc)
            raise
        self._emit_diagnostics(True)
        self.provider.io.info(f"TilYxdbProbe {self.config.mode} done: {self.diag['Records']} records")
