"""Pure record-building logic for the S1a environment probe.

Everything here is free of Alteryx runtime dependencies so it can be unit tested.
The plugin in ``til_env_probe.py`` collects raw facts and passes them in.

Privacy rules for the record (it may be shared publicly as spike evidence):
- the username is never output; only a SHA-256 prefix of it;
- any occurrence of the username inside a path value is replaced with ``<user>``;
- environment variables are reported by NAME only, never by value.
"""

from __future__ import annotations

import hashlib
import importlib
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

PROBE_TOOL_NAME = "TilEnvProbe"
USERNAME_HASH_PREFIX_LENGTH = 12
REACHABILITY_TIMEOUT_SECONDS = 10.0
REDACTED_USER = "<user>"
LIST_SEPARATOR = ";"
BUILD_INFO_MODULE = "ayx_plugins._build_info"

DROPBOX_ENDPOINTS: Mapping[str, str] = {
    "reach_dropbox_api": "https://api.dropboxapi.com",
    "reach_dropbox_content": "https://content.dropboxapi.com",
}

# Substrings (upper-case) of environment variable NAMES that may indicate a container,
# cloud host or Alteryx-managed execution node. Only names are ever output.
CLOUD_ENV_NAME_MARKERS: tuple[str, ...] = (
    "ALTERYX",
    "AYX",
    "CEFD",
    "CLOUD",
    "CONTAINER",
    "KUBERNETES",
    "K8S",
    "DOCKER",
    "AWS",
    "AMAZON",
    "ECS_",
    "EC2",
    "AZURE",
    "GCP",
    "GOOGLE_CLOUD",
    "PROXY",
)

# Record columns, in output order. Every value is a string.
RECORD_FIELDS: tuple[str, ...] = (
    "probe_tool",
    "probe_build_id",
    "build_git_sha",
    "build_utc",
    "build_python",
    "run_utc",
    "hostname",
    "username_sha256_prefix",
    "os_platform",
    "python_version",
    "python_executable",
    "ayx_python_sdk_version",
    "tool_install_path",
    "sdk_provider_class",
    "engine_version",
    "engine_install_dir",
    "engine_temp_dir",
    "workflow_dir",
    "engine_constant_names",
    "proxy_configuration_keys",
    "cloud_env_var_names",
    *DROPBOX_ENDPOINTS.keys(),
    "probe_warnings",
)


class ProbeError(RuntimeError):
    """A failure the probe must surface loudly instead of emitting a partial record."""


@dataclass(frozen=True)
class BuildInfo:
    """Values baked into the YXI at build time by ``scripts/build.py``."""

    git_sha: str
    built_utc: str
    build_python: str

    @property
    def build_id(self) -> str:
        return f"{self.git_sha}-{self.built_utc}"


@dataclass(frozen=True)
class ProbeFacts:
    """Raw facts collected by the plugin. Strings are output after redaction."""

    build: BuildInfo
    run_utc: str
    hostname: str
    username: str
    os_platform: str
    python_version: str
    python_executable: str
    ayx_python_sdk_version: str
    tool_install_path: str
    sdk_provider_class: str
    engine_version: str
    engine_install_dir: str
    engine_temp_dir: str
    workflow_dir: str
    engine_constant_names: tuple[str, ...]
    proxy_configuration_keys: tuple[str, ...]
    environ_names: tuple[str, ...]
    reachability: Mapping[str, str]
    warnings: tuple[str, ...] = ()


def load_build_info(module_name: str = BUILD_INFO_MODULE) -> BuildInfo:
    """Load the build constants, or fail with an actionable message."""
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        raise ProbeError(
            f"{PROBE_TOOL_NAME} has no build info ({module_name} is missing). "
            "Build the YXI with 'uv run python scripts/build.py' from spikes/s1-alteryx-one."
        ) from exc
    values = {name: getattr(module, name, "") for name in ("GIT_SHA", "BUILT_UTC", "BUILD_PYTHON")}
    missing = sorted(name for name, value in values.items() if not value)
    if missing:
        raise ProbeError(f"{PROBE_TOOL_NAME} build info is incomplete; missing {missing}.")
    return BuildInfo(
        git_sha=values["GIT_SHA"],
        built_utc=values["BUILT_UTC"],
        build_python=values["BUILD_PYTHON"],
    )


def hash_username(username: str) -> str:
    """Return a short SHA-256 hex prefix that distinguishes users without naming them."""
    if not username:
        return ""
    digest = hashlib.sha256(username.encode("utf-8")).hexdigest()
    return digest[:USERNAME_HASH_PREFIX_LENGTH]


def redact_username(text: str, username: str) -> str:
    """Replace every case-insensitive occurrence of the username in ``text``."""
    if not text or not username:
        return text
    return re.sub(re.escape(username), REDACTED_USER, text, flags=re.IGNORECASE)


def select_cloud_env_names(names: Iterable[str]) -> tuple[str, ...]:
    """Return the sorted, de-duplicated env var names that contain a cloud marker."""
    selected = {
        name for name in names if any(marker in name.upper() for marker in CLOUD_ENV_NAME_MARKERS)
    }
    return tuple(sorted(selected, key=str.upper))


Opener = Callable[..., object]


def check_https(
    url: str,
    opener: Opener = urllib.request.urlopen,
    timeout: float = REACHABILITY_TIMEOUT_SECONDS,
) -> str:
    """Make an unauthenticated HEAD request and describe the outcome without any body or headers.

    Returns ``HTTP <status>`` when the server answered (any status proves egress), otherwise
    ``ERROR <exception class>[: <reason class>]``.
    """
    if not url.startswith("https://"):
        raise ProbeError(f"Reachability checks are HTTPS only; refusing {url!r}.")
    request = urllib.request.Request(url, method="HEAD")  # noqa: S310 - scheme checked above
    try:
        with opener(request, timeout=timeout) as response:
            return f"HTTP {response.status}"
    except urllib.error.HTTPError as exc:
        return f"HTTP {exc.code}"
    except urllib.error.URLError as exc:
        reason = exc.reason
        reason_name = type(reason).__name__ if isinstance(reason, BaseException) else "str"
        return f"ERROR URLError: {reason_name}"
    except OSError as exc:  # TimeoutError, ssl.SSLError and ConnectionError are OSErrors
        return f"ERROR {type(exc).__name__}"


def check_all_endpoints(
    endpoints: Mapping[str, str] = DROPBOX_ENDPOINTS,
    opener: Opener = urllib.request.urlopen,
    timeout: float = REACHABILITY_TIMEOUT_SECONDS,
) -> dict[str, str]:
    """Run ``check_https`` for each endpoint, keyed by record column."""
    return {
        column: check_https(url, opener=opener, timeout=timeout)
        for column, url in endpoints.items()
    }


def _join(values: Iterable[str]) -> str:
    return LIST_SEPARATOR.join(values)


def build_record(facts: ProbeFacts) -> dict[str, str]:
    """Turn collected facts into the single output record, applying the privacy rules."""
    missing_endpoints = sorted(set(DROPBOX_ENDPOINTS) - set(facts.reachability))
    if missing_endpoints:
        raise ProbeError(f"Reachability results missing for {missing_endpoints}.")

    def path(value: str) -> str:
        return redact_username(value, facts.username)

    record = {
        "probe_tool": PROBE_TOOL_NAME,
        "probe_build_id": facts.build.build_id,
        "build_git_sha": facts.build.git_sha,
        "build_utc": facts.build.built_utc,
        "build_python": facts.build.build_python,
        "run_utc": facts.run_utc,
        "hostname": facts.hostname,
        "username_sha256_prefix": hash_username(facts.username),
        "os_platform": facts.os_platform,
        "python_version": facts.python_version,
        "python_executable": path(facts.python_executable),
        "ayx_python_sdk_version": facts.ayx_python_sdk_version,
        "tool_install_path": path(facts.tool_install_path),
        "sdk_provider_class": facts.sdk_provider_class,
        "engine_version": facts.engine_version,
        "engine_install_dir": path(facts.engine_install_dir),
        "engine_temp_dir": path(facts.engine_temp_dir),
        "workflow_dir": path(facts.workflow_dir),
        "engine_constant_names": _join(sorted(facts.engine_constant_names)),
        "proxy_configuration_keys": _join(sorted(facts.proxy_configuration_keys)),
        "cloud_env_var_names": _join(select_cloud_env_names(facts.environ_names)),
        **{column: facts.reachability[column] for column in DROPBOX_ENDPOINTS},
        "probe_warnings": _join(path(warning) for warning in facts.warnings),
    }
    return {field: record[field] for field in RECORD_FIELDS}
