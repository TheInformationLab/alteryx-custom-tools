"""Redacted inspection of a DCM ``get_connection`` response.

Nothing in this module returns or formats a value taken from the response,
except the secret's length and a short SHA-256 prefix. The shape lists key
paths and value *types* only.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

CONNECTION_ELEMENT = "Connection"
DCM_TYPE_ATTRIBUTE = "@DcmType"
DCM_TYPE_CONNECTION_ID = "ConnectionId"
PLACEHOLDER_CONNECTION_ID = "__CONNECTION_ID__"

DEFAULT_CREDENTIAL_ROLE = "oauthTokens"
DEFAULT_SECRET_NAME = "refreshToken"  # noqa: S105 - a schema field name, not a secret

FINGERPRINT_HEX_CHARS = 12
MAX_SHAPE_DEPTH = 8
ERROR_MESSAGE_MAX_CHARS = 200
ERROR_KEYS = ("errorCode", "dcme_exception")


@dataclass(frozen=True)
class SecretFingerprint:
    """Length and SHA-256 prefix of a secret. Never the value."""

    length: int
    sha256_prefix: str


@dataclass(frozen=True)
class ProbeRecord:
    """The single record a probe tool writes. Every field is non-secret."""

    tool_name: str
    connection_id_present: bool
    response_received: bool
    has_credentials: bool
    secret_found: bool
    secret_length: int
    secret_sha256_12: str
    error_code: str
    error_message: str
    shape: str

    def as_row(self) -> dict[str, Any]:
        """Return the record as a plain dict for a one-row table."""
        return asdict(self)


def extract_connection_id(tool_config: Mapping[str, Any] | None) -> str | None:
    """Return the DCM connection ID stored by the tool UI, or ``None``.

    The UI stores ``<Connection DcmType="ConnectionId">id</Connection>``, which
    xmltodict parses to ``{"@DcmType": "ConnectionId", "#text": "id"}``. A bare
    ``<Connection>id</Connection>`` parses to a string and is accepted too.
    Blank values and the template placeholder count as "not set".
    """
    if not tool_config:
        return None
    raw = tool_config.get(CONNECTION_ELEMENT)
    if isinstance(raw, Mapping):
        dcm_type = raw.get(DCM_TYPE_ATTRIBUTE)
        if dcm_type is not None and dcm_type != DCM_TYPE_CONNECTION_ID:
            return None
        raw = raw.get("#text")
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    if not value or value == PLACEHOLDER_CONNECTION_ID:
        return None
    return value


def is_error_response(response: Any) -> bool:
    """Return True when the callback dict is the SDK's error variant."""
    return isinstance(response, Mapping) and any(k in response for k in ERROR_KEYS)


def error_summary(response: Any) -> tuple[str, str]:
    """Return ``(error_code, message)`` for an error response, else blanks.

    The message is truncated. It comes from DCM, not from the connection, but
    the leak scan still checks every output for the marker.
    """
    if not is_error_response(response):
        return "", ""
    code = response.get("errorCode", "")
    message = response.get("message", "")
    code_text = str(code) if code is not None else ""
    message_text = str(message) if message is not None else ""
    return code_text, message_text[:ERROR_MESSAGE_MAX_CHARS]


def describe_shape(value: Any) -> list[str]:
    """Return sorted ``path: type`` lines describing ``value`` without values."""
    lines: list[str] = []
    _walk(value, "", 0, lines)
    return sorted(lines)


def _walk(value: Any, path: str, depth: int, lines: list[str]) -> None:
    label = path or "<root>"
    if depth > MAX_SHAPE_DEPTH:
        lines.append(f"{label}: <max depth>")
        return
    if isinstance(value, Mapping):
        if not value:
            lines.append(f"{label}: dict(empty)")
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            _walk(child, child_path, depth + 1, lines)
        return
    if isinstance(value, (list, tuple)):
        if not value:
            lines.append(f"{label}: list(empty)")
            return
        child_types = sorted({_type_name(item) for item in value})
        if all(not isinstance(item, (Mapping, list, tuple)) for item in value):
            lines.append(f"{label}: list[{'|'.join(child_types)}]")
            return
        for item in value:
            _walk(item, f"{label}[]", depth + 1, lines)
        return
    lines.append(f"{label}: {_type_name(value)}")


def _type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, str):
        return "str" if value else "str(empty)"
    return type(value).__name__


def _get_ci(mapping: Any, key: str) -> Any:
    """Look up ``key`` in a mapping, ignoring case. Returns None if absent."""
    if not isinstance(mapping, Mapping):
        return None
    if key in mapping:
        return mapping[key]
    lowered = key.lower()
    for candidate, value in mapping.items():
        if isinstance(candidate, str) and candidate.lower() == lowered:
            return value
    return None


def normalise_response(response: Any) -> Any:
    """Unwrap a base64 JSON ``data`` blob if that is how the payload arrives."""
    if not isinstance(response, Mapping):
        return response
    if _get_ci(response, "credentials") is not None:
        return response
    blob = _get_ci(response, "data")
    if not isinstance(blob, str):
        return response
    try:
        decoded = json.loads(base64.b64decode(blob, validate=True))
    except (binascii.Error, ValueError):
        return response
    return decoded if isinstance(decoded, Mapping) else response


def has_credentials(response: Any) -> bool:
    """Return True when the response carries a non-empty credentials object."""
    credentials = _get_ci(normalise_response(response), "credentials")
    return isinstance(credentials, Mapping) and bool(credentials)


def find_secret(
    response: Any,
    role: str = DEFAULT_CREDENTIAL_ROLE,
    secret_name: str = DEFAULT_SECRET_NAME,
) -> str | None:
    """Return the secret at ``credentials.<role>.secrets.<name>.value``.

    Falls back to the first credential role that has ``secret_name``, so a role
    renamed by Designer still matches. Returns None when nothing is found.
    """
    credentials = _get_ci(normalise_response(response), "credentials")
    if not isinstance(credentials, Mapping):
        return None
    preferred = _get_ci(credentials, role)
    candidates = [preferred, *(v for v in credentials.values() if v is not preferred)]
    for credential in candidates:
        secret = _secret_from_credential(credential, secret_name)
        if secret is not None:
            return secret
    return None


def _secret_from_credential(credential: Any, secret_name: str) -> str | None:
    secret = _get_ci(_get_ci(credential, "secrets"), secret_name)
    if isinstance(secret, Mapping):
        secret = _get_ci(secret, "value")
    if isinstance(secret, str) and secret:
        return secret
    return None


def fingerprint(secret: str) -> SecretFingerprint:
    """Return the length and the first 12 hex chars of the secret's SHA-256."""
    digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()
    return SecretFingerprint(len(secret), digest[:FINGERPRINT_HEX_CHARS])


def build_record(
    tool_name: str,
    connection_id: str | None,
    response: Any,
    *,
    response_received: bool,
) -> ProbeRecord:
    """Build the redacted probe record for one ``get_connection`` result."""
    code, message = error_summary(response)
    secret = None if is_error_response(response) else find_secret(response)
    fp = fingerprint(secret) if secret is not None else None
    shape = describe_shape(response) if response_received else []
    return ProbeRecord(
        tool_name=tool_name,
        connection_id_present=connection_id is not None,
        response_received=response_received,
        has_credentials=has_credentials(response) if response_received else False,
        secret_found=fp is not None,
        secret_length=fp.length if fp else 0,
        secret_sha256_12=fp.sha256_prefix if fp else "",
        error_code=code,
        error_message=message,
        shape="; ".join(shape),
    )
