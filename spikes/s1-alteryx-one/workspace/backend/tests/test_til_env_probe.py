"""Plugin-level tests using the SDK's in-process test service (no Designer, no network)."""

from __future__ import annotations

import pyarrow as pa
import pytest
from ayx_plugins import TilEnvProbe
from ayx_plugins.probe_record import DROPBOX_ENDPOINTS, RECORD_FIELDS, BuildInfo, ProbeError
from ayx_python_sdk.core.testing import SdkToolTestService

BUILD = BuildInfo(git_sha="abc1234", built_utc="20261201T120000Z", build_python="3.13.16")


def make_service(monkeypatch, *, build_loader=None, reachability=None) -> SdkToolTestService:
    def default_loader() -> BuildInfo:
        return BUILD

    def default_reachability() -> dict[str, str]:
        return {column: "HTTP 400" for column in DROPBOX_ENDPOINTS}

    monkeypatch.setattr(
        TilEnvProbe, "build_info_loader", staticmethod(build_loader or default_loader)
    )
    monkeypatch.setattr(
        TilEnvProbe, "reachability_checker", staticmethod(reachability or default_reachability)
    )
    return SdkToolTestService(
        plugin_class=TilEnvProbe,
        config_mock="<Configuration/>",
        input_anchor_config={},
        output_anchor_config={"Output": pa.schema([])},
    )


def test_on_complete_writes_one_string_record(monkeypatch):
    service = make_service(monkeypatch)

    service.run_on_complete()

    batches = service.data_streams["Output"]
    table = pa.Table.from_batches(batches)
    assert table.num_rows == 1
    assert tuple(table.column_names) == RECORD_FIELDS
    assert all(pa.types.is_string(field.type) for field in table.schema)
    row = table.to_pylist()[0]
    assert row["probe_build_id"] == "abc1234-20261201T120000Z"
    assert row["sdk_provider_class"] == "AMPProviderV2"
    assert row["reach_dropbox_api"] == "HTTP 400"


def test_on_complete_logs_every_field_and_warns_about_missing_engine_constants(monkeypatch):
    service = make_service(monkeypatch)

    service.run_on_complete()

    infos = [line for line in service.io_stream if line.startswith("INFO:TilEnvProbe ")]
    for field in RECORD_FIELDS:
        assert any(line.startswith(f"INFO:TilEnvProbe {field}=") for line in infos), field
    # The test service sends no engine constants, so engine fields are reported as warnings.
    assert "WARN:TilEnvProbe engine_version unavailable: AttributeError" in service.io_stream
    assert service.io_stream[-1] == "INFO:TilEnvProbe done: 1 record written."


def test_missing_build_info_fails_loudly_without_output(monkeypatch):
    def broken_loader() -> BuildInfo:
        raise ProbeError("no build info")

    service = make_service(monkeypatch, build_loader=broken_loader)

    service.run_on_complete()

    assert service.data_streams == {}
    assert "ERROR:TilEnvProbe failed: no build info" in service.io_stream


def test_unexpected_error_is_reported_with_its_type(monkeypatch):
    def exploding_reachability() -> dict[str, str]:
        raise ValueError("boom")

    service = make_service(monkeypatch, reachability=exploding_reachability)

    service.run_on_complete()

    assert service.data_streams == {}
    assert "ERROR:TilEnvProbe failed unexpectedly: ValueError: boom" in service.io_stream


@pytest.mark.parametrize("method", ["run_on_incoming_connection_complete"])
def test_input_callbacks_are_rejected(monkeypatch, method):
    service = make_service(monkeypatch)

    getattr(service, method)(None)

    assert any("takes no input" in line for line in service.io_stream)
