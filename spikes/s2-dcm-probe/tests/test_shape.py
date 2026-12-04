import base64
import hashlib
import json

import pytest
from til_dcm_probe.shape import (
    build_record,
    describe_shape,
    error_summary,
    extract_connection_id,
    find_secret,
    fingerprint,
    has_credentials,
    is_error_response,
)

# Fake values only. Shapes follow the dicts Alteryx's own tools parse.
SECRET = "fake-refresh-token-0123456789abcdef"
APP_KEY = "fake-app-key"
EMAIL = "someone@example.invalid"


def connection(secret=SECRET):
    return {
        "dataSource": {
            "host": "api.dropboxapi.com",
            "parameters": {"appKey": APP_KEY, "pathRoot": "home"},
        },
        "credentials": {
            "oauthTokens": {
                "parameters": {"accountEmail": EMAIL},
                "secrets": {"refreshToken": {"value": secret, "expiresOn": ""}},
            }
        },
    }


def all_values(record):
    return " ".join(str(v) for v in record.as_row().values())


class TestExtractConnectionId:
    def test_reads_dcm_type_element(self):
        config = {"Connection": {"@DcmType": "ConnectionId", "#text": " abc-123 "}}
        assert extract_connection_id(config) == "abc-123"

    def test_reads_plain_element(self):
        assert extract_connection_id({"Connection": "abc-123"}) == "abc-123"

    @pytest.mark.parametrize(
        "config",
        [
            None,
            {},
            {"Connection": ""},
            {"Connection": None},
            {"Connection": {"@DcmType": "ConnectionId"}},
            {"Connection": {"@DcmType": "ConnectionId", "#text": "__CONNECTION_ID__"}},
            {"Connection": {"@DcmType": "Other", "#text": "abc-123"}},
        ],
    )
    def test_missing_blank_placeholder_or_wrong_type_is_none(self, config):
        assert extract_connection_id(config) is None


class TestDescribeShape:
    def test_lists_paths_and_types_without_values(self):
        lines = describe_shape(connection())
        text = "\n".join(lines)
        assert "credentials.oauthTokens.secrets.refreshToken.value: str" in lines
        assert "dataSource.parameters.appKey: str" in lines
        assert "credentials.oauthTokens.secrets.refreshToken.expiresOn: str(empty)" in lines
        for value in (SECRET, APP_KEY, EMAIL, "api.dropboxapi.com", "home"):
            assert value not in text

    def test_is_sorted(self):
        lines = describe_shape(connection())
        assert lines == sorted(lines)

    def test_handles_lists_scalars_and_objects(self):
        class Opaque:
            pass

        lines = describe_shape({"a": [1, "x"], "b": [{"c": True}], "d": [], "e": Opaque()})
        assert lines == ["a: list[int|str]", "b[].c: bool", "d: list(empty)", "e: Opaque"]

    def test_non_mapping_root(self):
        assert describe_shape(None) == ["<root>: null"]

    def test_depth_is_bounded(self):
        deep = current = {}
        for _ in range(20):
            current["k"] = {}
            current = current["k"]
        assert any("<max depth>" in line for line in describe_shape(deep))


class TestFindSecret:
    def test_standard_path(self):
        assert find_secret(connection()) == SECRET

    def test_pascal_case_keys(self):
        response = {
            "Credentials": {"OauthTokens": {"Secrets": {"RefreshToken": {"Value": SECRET}}}}
        }
        assert find_secret(response) == SECRET

    def test_other_role_name_falls_back(self):
        response = {"credentials": {"tokens": {"secrets": {"refreshToken": {"value": SECRET}}}}}
        assert find_secret(response) == SECRET

    def test_bare_string_secret(self):
        response = {"credentials": {"oauthTokens": {"secrets": {"refreshToken": SECRET}}}}
        assert find_secret(response) == SECRET

    def test_base64_data_blob(self):
        blob = base64.b64encode(json.dumps(connection()).encode()).decode()
        assert find_secret({"data": blob}) == SECRET
        assert has_credentials({"data": blob})

    def test_invalid_data_blob_is_ignored(self):
        assert find_secret({"data": "not base64!"}) is None

    @pytest.mark.parametrize(
        "response",
        [
            None,
            "text",
            {},
            {"dataSource": {}},  # "Allow connection for SDK" not ticked
            {"credentials": {"oauthTokens": {"secrets": {}}}},
            {"credentials": {"oauthTokens": {"secrets": {"refreshToken": {"value": ""}}}}},
        ],
    )
    def test_absent_secret_is_none(self, response):
        assert find_secret(response) is None


class TestErrors:
    def test_error_variant(self):
        response = {"errorCode": 404, "message": "Connection not found", "dcme_exception": object()}
        assert is_error_response(response)
        assert error_summary(response) == ("404", "Connection not found")

    def test_long_message_is_truncated(self):
        _, message = error_summary({"errorCode": "E", "message": "x" * 1000})
        assert len(message) == 200

    def test_success_is_not_error(self):
        assert not is_error_response(connection())
        assert error_summary(connection()) == ("", "")


class TestFingerprint:
    def test_length_and_prefix(self):
        fp = fingerprint(SECRET)
        assert fp.length == len(SECRET)
        assert fp.sha256_prefix == hashlib.sha256(SECRET.encode()).hexdigest()[:12]


class TestBuildRecord:
    def test_success_record_has_fingerprint_not_value(self):
        record = build_record("TilDcmProbeA", "abc-123", connection(), response_received=True)
        assert record.connection_id_present
        assert record.has_credentials
        assert record.secret_found
        assert record.secret_length == len(SECRET)
        assert record.secret_sha256_12 == fingerprint(SECRET).sha256_prefix
        assert record.error_code == ""
        for value in (SECRET, APP_KEY, EMAIL, "abc-123"):
            assert value not in all_values(record)

    def test_no_credentials(self):
        response = {"dataSource": connection()["dataSource"]}
        record = build_record("TilDcmProbeA", "abc", response, response_received=True)
        assert not record.has_credentials
        assert not record.secret_found
        assert record.secret_length == 0
        assert record.secret_sha256_12 == ""

    def test_error_response(self):
        response = {"errorCode": "DCM-1", "message": "denied"}
        record = build_record("TilDcmProbeA", "abc", response, response_received=True)
        assert (record.error_code, record.error_message) == ("DCM-1", "denied")
        assert not record.secret_found

    def test_no_connection_selected(self):
        record = build_record("TilDcmProbeB", None, None, response_received=False)
        assert not record.connection_id_present
        assert not record.response_received
        assert record.shape == ""
