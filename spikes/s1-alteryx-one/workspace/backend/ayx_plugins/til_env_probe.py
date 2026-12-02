"""TilEnvProbe: spike S1a environment probe (input-type tool, one output record).

The tool takes no input and writes one record describing where it ran, so a run on an
Alteryx One Workspace Execution node can be told apart from a local Designer run.
Every field is also written to the engine log with ``provider.io.info``.
"""

from __future__ import annotations

import getpass
import importlib.metadata
import os
import platform
import socket
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import pyarrow as pa
from ayx_python_sdk.core import PluginV2

from .probe_record import (
    RECORD_FIELDS,
    BuildInfo,
    ProbeError,
    ProbeFacts,
    build_record,
    check_all_endpoints,
    load_build_info,
)

if TYPE_CHECKING:
    from ayx_python_sdk.providers.amp_provider.amp_provider_v2 import AMPProviderV2

OUTPUT_ANCHOR = "Output"
OUTPUT_SCHEMA = pa.schema([(field, pa.string()) for field in RECORD_FIELDS])


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class TilEnvProbe(PluginV2):
    """Write one environment record on the Output anchor."""

    # Seams for tests; production uses the real implementations.
    reachability_checker: Callable[[], dict[str, str]] = staticmethod(check_all_endpoints)
    build_info_loader: Callable[[], BuildInfo] = staticmethod(load_build_info)

    def __init__(self, provider: AMPProviderV2) -> None:
        self.provider = provider
        self.provider.io.info("TilEnvProbe initialised.")

    def on_record_batch(self, batch: pa.Table, anchor: NamedTuple) -> None:
        raise NotImplementedError("TilEnvProbe is an input tool and takes no input.")

    def on_incoming_connection_complete(self, anchor: NamedTuple) -> None:
        raise NotImplementedError("TilEnvProbe is an input tool and takes no input.")

    def on_complete(self) -> None:
        try:
            record = build_record(self._collect_facts())
        except ProbeError as exc:
            self.provider.io.error(f"TilEnvProbe failed: {exc}")
            raise
        except Exception as exc:
            self.provider.io.error(f"TilEnvProbe failed unexpectedly: {type(exc).__name__}: {exc}")
            raise

        for field in RECORD_FIELDS:
            self.provider.io.info(f"TilEnvProbe {field}={record[field]}")
        table = pa.Table.from_pylist([record], schema=OUTPUT_SCHEMA)
        self.provider.write_to_anchor(OUTPUT_ANCHOR, table)
        self.provider.io.info("TilEnvProbe done: 1 record written.")

    def _collect_facts(self) -> ProbeFacts:
        warnings: list[str] = []
        build = self.build_info_loader()
        environment = self.provider.environment

        def read(label: str, getter: Callable[[], Any]) -> str:
            try:
                value = getter()
            except Exception as exc:  # noqa: BLE001 - every failure is reported as a warning
                message = f"{label} unavailable: {type(exc).__name__}"
                warnings.append(message)
                self.provider.io.warn(f"TilEnvProbe {message}")
                return ""
            return "" if value is None else str(value)

        values = {
            "hostname": read("hostname", socket.gethostname),
            "username": read("username", getpass.getuser),
            "os_platform": read("os_platform", platform.platform),
            "ayx_python_sdk_version": read(
                "ayx_python_sdk_version", lambda: importlib.metadata.version("ayx-python-sdk")
            ),
            "engine_version": read("engine_version", lambda: environment.designer_version),
            "engine_install_dir": read(
                "engine_install_dir", lambda: environment.alteryx_install_dir
            ),
            "engine_temp_dir": read("engine_temp_dir", lambda: environment.temp_dir),
            "workflow_dir": read("workflow_dir", lambda: environment.workflow_dir),
        }
        raw_constants = getattr(environment, "raw_constants", None) or {}
        proxy_configuration = getattr(environment, "proxy_configuration", None) or {}

        return ProbeFacts(
            build=build,
            run_utc=_utc_now(),
            python_version=sys.version.replace("\n", " "),
            python_executable=sys.executable,
            tool_install_path=str(Path(__file__).resolve().parent),
            sdk_provider_class=type(self.provider).__name__,
            engine_constant_names=tuple(str(name) for name in raw_constants),
            proxy_configuration_keys=tuple(str(key) for key in proxy_configuration),
            environ_names=tuple(os.environ),
            reachability=self.reachability_checker(),
            warnings=tuple(warnings),
            **values,
        )
