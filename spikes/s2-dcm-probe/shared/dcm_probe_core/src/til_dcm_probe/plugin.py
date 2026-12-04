"""Shared backend for the S2 DCM probe tools.

Each probe package subclasses :class:`DcmProbePlugin` and sets ``TOOL_NAME``.
The plugin asks DCM for the connection chosen in the UI and writes one
redacted record. It never logs or outputs a value from the connection.
"""

from __future__ import annotations

import threading
from typing import Any, NamedTuple

import pyarrow as pa
from ayx_python_sdk.core import PluginV2

from .shape import build_record, extract_connection_id

OUTPUT_ANCHOR = "Output"
GET_CONNECTION_TIMEOUT_SECONDS = 30.0

RECORD_SCHEMA = pa.schema(
    [
        ("tool_name", pa.string()),
        ("connection_id_present", pa.bool_()),
        ("response_received", pa.bool_()),
        ("has_credentials", pa.bool_()),
        ("secret_found", pa.bool_()),
        ("secret_length", pa.int64()),
        ("secret_sha256_12", pa.string()),
        ("error_code", pa.string()),
        ("error_message", pa.string()),
        ("shape", pa.string()),
    ]
)


class DcmProbePlugin(PluginV2):
    """Input tool that reports the redacted shape of one DCM connection."""

    TOOL_NAME = "DcmProbe"

    def __init__(self, provider: Any) -> None:
        """Request the connection now; ``on_complete`` waits for the reply.

        ``provider.dcm.get_connection`` is asynchronous in the PluginV2 API: it
        queues a request and later calls the callback on an executor thread.
        """
        self.provider = provider
        self._response: Any = None
        self._received = threading.Event()
        self._connection_id = extract_connection_id(provider.tool_config)
        if provider.environment.update_only:
            return
        if self._connection_id is None:
            provider.io.warn(f"{self.TOOL_NAME}: no DCM connection selected.")
            return
        provider.dcm.get_connection(self._connection_id, self._on_connection)

    def _on_connection(self, response: Any) -> None:
        self._response = response
        self._received.set()

    def on_incoming_connection_complete(self, anchor: NamedTuple) -> None:
        """Input tools have no incoming connections."""
        raise NotImplementedError("Input tools don't receive batches.")

    def on_record_batch(self, batch: pa.Table, anchor: NamedTuple) -> None:
        """Input tools have no incoming connections."""
        raise NotImplementedError("Input tools don't receive batches.")

    def on_complete(self) -> None:
        """Wait for the DCM reply, then write one redacted record."""
        if self.provider.environment.update_only:
            return
        received = False
        if self._connection_id is not None:
            received = self._received.wait(GET_CONNECTION_TIMEOUT_SECONDS)
            if not received:
                self.provider.io.error(
                    f"{self.TOOL_NAME}: no DCM reply within {GET_CONNECTION_TIMEOUT_SECONDS:.0f} s."
                )
        record = build_record(
            self.TOOL_NAME,
            self._connection_id,
            self._response,
            response_received=received,
        )
        table = pa.Table.from_pylist([record.as_row()], schema=RECORD_SCHEMA)
        self.provider.write_to_anchor(OUTPUT_ANCHOR, table)
        self.provider.io.info(
            f"{self.TOOL_NAME}: response_received={record.response_received} "
            f"has_credentials={record.has_credentials} "
            f"secret_found={record.secret_found}"
        )
