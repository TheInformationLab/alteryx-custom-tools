"""Unit tests for the pure record-building code."""

from __future__ import annotations

import hashlib
import sys
import types
import urllib.error
from dataclasses import replace

import pytest
from ayx_plugins.probe_record import (
    DROPBOX_ENDPOINTS,
    RECORD_FIELDS,
    REDACTED_USER,
    BuildInfo,
    ProbeError,
    ProbeFacts,
    build_record,
    check_all_endpoints,
    check_https,
    hash_username,
    load_build_info,
    redact_username,
    select_cloud_env_names,
)

USERNAME = "ExampleUser"
BUILD = BuildInfo(git_sha="abc1234", built_utc="20261201T120000Z", build_python="3.13.16")


@pytest.fixture
def facts() -> ProbeFacts:
    return ProbeFacts(
        build=BUILD,
        run_utc="2026-12-01T12:30:00Z",
        hostname="node-01",
        username=USERNAME,
        os_platform="Windows-10-10.0.20348-SP0",
        python_version="3.13.16 (main) [MSC v.1944 64 bit (AMD64)]",
        python_executable=r"C:\Users\exampleuser\AppData\Local\Alteryx\bin\Python\python.exe",
        ayx_python_sdk_version="2.6.1",
        tool_install_path=r"C:\Users\ExampleUser\AppData\Roaming\Alteryx\Tools\TilEnvProbe_1_0",
        sdk_provider_class="AMPProviderV2",
        engine_version="2026.3.1.123",
        engine_install_dir=r"C:\Program Files\Alteryx\bin",
        engine_temp_dir=r"C:\Users\EXAMPLEUSER\AppData\Local\Temp\Engine_1",
        workflow_dir=r"D:\work",
        engine_constant_names=("Engine.Version", "AlteryxExecutable"),
        proxy_configuration_keys=("ProxyRequiresCredentials",),
        environ_names=("PATH", "ALTERYX_HOME", "aws_region", "COMPUTERNAME", "HTTPS_PROXY"),
        reachability={column: "HTTP 400" for column in DROPBOX_ENDPOINTS},
        warnings=(r"workflow_dir unavailable: RuntimeError at C:\Users\ExampleUser",),
    )


class FakeResponse:
    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def opener_returning(status: int):
    calls = []

    def opener(request, timeout):
        calls.append((request.full_url, request.get_method(), timeout, dict(request.headers)))
        return FakeResponse(status)

    opener.calls = calls
    return opener


def opener_raising(exc: BaseException):
    def opener(request, timeout):
        raise exc

    return opener


class TestHashUsername:
    def test_returns_twelve_hex_character_sha256_prefix(self):
        expected = hashlib.sha256(USERNAME.encode()).hexdigest()[:12]

        assert hash_username(USERNAME) == expected

    def test_empty_username_gives_empty_string(self):
        assert hash_username("") == ""


class TestRedactUsername:
    def test_replaces_all_occurrences_case_insensitively(self):
        text = r"C:\Users\exampleuser\a;C:\Users\EXAMPLEUSER\b"

        assert (
            redact_username(text, USERNAME)
            == rf"C:\Users\{REDACTED_USER}\a;C:\Users\{REDACTED_USER}\b"
        )

    def test_treats_username_as_literal_not_regex(self):
        assert redact_username("a.b and axb", "a.b") == f"{REDACTED_USER} and axb"

    def test_empty_username_leaves_text_unchanged(self):
        assert redact_username("C:/x", "") == "C:/x"


class TestSelectCloudEnvNames:
    def test_keeps_only_marker_names_sorted_case_insensitively(self):
        names = ["PATH", "ALTERYX_HOME", "aws_region", "COMPUTERNAME", "HTTPS_PROXY", "AYX_X"]

        assert select_cloud_env_names(names) == (
            "ALTERYX_HOME",
            "aws_region",
            "AYX_X",
            "HTTPS_PROXY",
        )

    def test_deduplicates(self):
        assert select_cloud_env_names(["AZURE_X", "AZURE_X"]) == ("AZURE_X",)


class TestCheckHttps:
    def test_success_reports_status_and_sends_unauthenticated_head_with_timeout(self):
        opener = opener_returning(200)

        result = check_https("https://api.dropboxapi.com", opener=opener, timeout=10)

        assert result == "HTTP 200"
        url, method, timeout, headers = opener.calls[0]
        assert (url, method, timeout) == ("https://api.dropboxapi.com", "HEAD", 10)
        assert "Authorization" not in headers

    def test_http_error_status_still_proves_reachability(self):
        error = urllib.error.HTTPError("https://x", 404, "Not Found", hdrs=None, fp=None)

        assert check_https("https://x", opener=opener_raising(error)) == "HTTP 404"

    def test_url_error_reports_reason_class_only(self):
        error = urllib.error.URLError(TimeoutError("secret detail"))

        assert (
            check_https("https://x", opener=opener_raising(error)) == "ERROR URLError: TimeoutError"
        )

    def test_url_error_with_string_reason(self):
        error = urllib.error.URLError("no route")

        assert check_https("https://x", opener=opener_raising(error)) == "ERROR URLError: str"

    def test_socket_level_error_reports_class(self):
        assert (
            check_https("https://x", opener=opener_raising(TimeoutError())) == "ERROR TimeoutError"
        )

    def test_refuses_non_https(self):
        with pytest.raises(ProbeError, match="HTTPS only"):
            check_https("http://api.dropboxapi.com", opener=opener_returning(200))

    def test_check_all_endpoints_covers_both_dropbox_hosts(self):
        opener = opener_returning(400)

        results = check_all_endpoints(opener=opener)

        assert results == {column: "HTTP 400" for column in DROPBOX_ENDPOINTS}
        assert sorted(call[0] for call in opener.calls) == [
            "https://api.dropboxapi.com",
            "https://content.dropboxapi.com",
        ]
        assert {call[2] for call in opener.calls} == {10.0}


class TestLoadBuildInfo:
    def test_missing_module_fails_with_build_instructions(self):
        with pytest.raises(ProbeError, match="scripts/build.py"):
            load_build_info("ayx_plugins._no_such_build_info")

    def test_incomplete_module_names_missing_constants(self, monkeypatch):
        module = types.ModuleType("fake_build_info")
        module.GIT_SHA = "abc1234"
        module.BUILT_UTC = ""
        monkeypatch.setitem(sys.modules, "fake_build_info", module)

        with pytest.raises(ProbeError, match=r"\['BUILD_PYTHON', 'BUILT_UTC'\]"):
            load_build_info("fake_build_info")

    def test_complete_module_returns_build_id(self, monkeypatch):
        module = types.ModuleType("fake_build_info_ok")
        module.GIT_SHA, module.BUILT_UTC, module.BUILD_PYTHON = "abc1234", "20261201T1Z", "3.13.16"
        monkeypatch.setitem(sys.modules, "fake_build_info_ok", module)

        assert load_build_info("fake_build_info_ok").build_id == "abc1234-20261201T1Z"


class TestBuildRecord:
    def test_has_exactly_the_record_fields_in_order(self, facts):
        record = build_record(facts)

        assert tuple(record) == RECORD_FIELDS
        assert all(isinstance(value, str) for value in record.values())

    def test_identifies_build(self, facts):
        record = build_record(facts)

        assert record["probe_tool"] == "TilEnvProbe"
        assert record["probe_build_id"] == "abc1234-20261201T120000Z"
        assert record["build_python"] == "3.13.16"

    def test_never_contains_raw_username(self, facts):
        record = build_record(facts)

        joined = "\n".join(record.values()).lower()
        assert USERNAME.lower() not in joined
        assert record["username_sha256_prefix"] == hash_username(USERNAME)
        assert REDACTED_USER in record["python_executable"]
        assert REDACTED_USER in record["tool_install_path"]
        assert REDACTED_USER in record["engine_temp_dir"]
        assert REDACTED_USER in record["probe_warnings"]

    def test_lists_names_only_joined_and_sorted(self, facts):
        record = build_record(facts)

        assert record["engine_constant_names"] == "AlteryxExecutable;Engine.Version"
        assert record["proxy_configuration_keys"] == "ProxyRequiresCredentials"
        assert record["cloud_env_var_names"] == "ALTERYX_HOME;aws_region;HTTPS_PROXY"

    def test_includes_reachability(self, facts):
        record = build_record(
            replace(
                facts,
                reachability={
                    "reach_dropbox_api": "HTTP 400",
                    "reach_dropbox_content": "ERROR URLError: gaierror",
                },
            )
        )

        assert record["reach_dropbox_api"] == "HTTP 400"
        assert record["reach_dropbox_content"] == "ERROR URLError: gaierror"

    def test_missing_reachability_fails_loudly(self, facts):
        with pytest.raises(ProbeError, match="reach_dropbox_content"):
            build_record(replace(facts, reachability={"reach_dropbox_api": "HTTP 400"}))
