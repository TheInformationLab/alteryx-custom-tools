import inspect
import threading

import pytest
from ayx_python_sdk.providers.amp_provider.amp_io_components import ControlIOBuffer
from til_dcm_probe import plugin as plugin_module
from til_dcm_probe.plugin import RECORD_SCHEMA, DcmProbePlugin
from til_dcm_probe.shape import fingerprint

SECRET = "fake-refresh-token-for-tests"
CONFIG = {"Connection": {"@DcmType": "ConnectionId", "#text": "conn-1234"}}


def response():
    return {
        "dataSource": {"host": "api.dropboxapi.com", "parameters": {"appKey": "k"}},
        "credentials": {"oauthTokens": {"secrets": {"refreshToken": {"value": SECRET}}}},
    }


class FakeDcm:
    """Mirrors ControlIOBuffer.get_connection(connection_id, callback_fn): async, no return."""

    def __init__(self, reply=None, delay=0.05):
        self.reply = reply
        self.delay = delay
        self.requested = []

    def get_connection(self, connection_id, callback_fn):
        self.requested.append(connection_id)
        if self.reply is not None:
            threading.Timer(self.delay, callback_fn, args=(self.reply,)).start()


class FakeIo:
    def __init__(self):
        self.messages = []

    def info(self, message):
        self.messages.append(("info", message))

    def warn(self, message):
        self.messages.append(("warn", message))

    def error(self, message):
        self.messages.append(("error", message))


class FakeEnvironment:
    def __init__(self, update_only=False):
        self.update_only = update_only


class FakeProvider:
    def __init__(self, tool_config=CONFIG, reply=None, update_only=False):
        self.tool_config = tool_config
        self.dcm = FakeDcm(reply)
        self.io = FakeIo()
        self.environment = FakeEnvironment(update_only)
        self.written = []

    def write_to_anchor(self, name, data):
        self.written.append((name, data))


class Probe(DcmProbePlugin):
    TOOL_NAME = "TilDcmProbeTest"


def test_fake_dcm_matches_sdk_signature():
    real = inspect.signature(ControlIOBuffer.get_connection)
    fake = inspect.signature(FakeDcm.get_connection)
    assert list(real.parameters) == list(fake.parameters)


def test_waits_for_async_reply_and_writes_fingerprint():
    provider = FakeProvider(reply=response())
    probe = Probe(provider)
    probe.on_complete()

    assert provider.dcm.requested == ["conn-1234"]
    [(anchor, table)] = provider.written
    assert anchor == "Output"
    assert table.schema == RECORD_SCHEMA
    row = table.to_pylist()[0]
    assert row["tool_name"] == "TilDcmProbeTest"
    assert row["has_credentials"] and row["secret_found"]
    assert row["secret_sha256_12"] == fingerprint(SECRET).sha256_prefix
    assert SECRET not in str(row)
    assert all(SECRET not in message for _, message in provider.io.messages)


def test_timeout_reports_error(monkeypatch):
    monkeypatch.setattr(plugin_module, "GET_CONNECTION_TIMEOUT_SECONDS", 0.05)
    provider = FakeProvider(reply=None)
    Probe(provider).on_complete()
    row = provider.written[0][1].to_pylist()[0]
    assert not row["response_received"]
    assert any(level == "error" for level, _ in provider.io.messages)


def test_no_connection_selected_warns_and_skips_dcm():
    provider = FakeProvider(tool_config={}, reply=response())
    Probe(provider).on_complete()
    assert provider.dcm.requested == []
    row = provider.written[0][1].to_pylist()[0]
    assert not row["connection_id_present"]
    assert provider.io.messages[0][0] == "warn"


def test_update_only_does_nothing():
    provider = FakeProvider(reply=response(), update_only=True)
    probe = Probe(provider)
    probe.on_complete()
    assert provider.dcm.requested == []
    assert provider.written == []


def test_input_tool_rejects_batches():
    probe = Probe(FakeProvider(tool_config={}))
    with pytest.raises(NotImplementedError):
        probe.on_record_batch(None, None)
    with pytest.raises(NotImplementedError):
        probe.on_incoming_connection_complete(None)
