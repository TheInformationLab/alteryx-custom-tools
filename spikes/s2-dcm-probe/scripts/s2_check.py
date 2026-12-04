"""Headless S2 check: marker secret, engine run, hash check and leak scan.

Run from ``spikes/s2-dcm-probe``::

    uv run python scripts/s2_check.py new-marker
    uv run python scripts/s2_check.py run --from-workflow <saved.yxmd>
    uv run python scripts/s2_check.py run --connection-id <uuid>
    uv run python scripts/s2_check.py scan [--from-workflow <saved.yxmd>]

The marker is a random test value, not a real credential. It lives only in the
gitignored ``.local/marker.txt``. This script never prints it, and it reports
leaks by file and encoding, never by matching content.
"""

from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import json
import os
import re
import secrets
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from til_dcm_probe.shape import fingerprint

SPIKE_ROOT = Path(__file__).resolve().parent.parent
LOCAL_DIR = SPIKE_ROOT / ".local"
MARKER_FILE = LOCAL_DIR / "marker.txt"
RUNS_DIR = LOCAL_DIR / "runs"
TEMPLATE = SPIKE_ROOT / "workflows" / "s2_probe.template.yxmd"


MARKER_PREFIX = "tils2-"
MARKER_RANDOM_BYTES = 24
CONNECTION_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{7,63}$")
VERSION_PATTERN = re.compile(r"^\d+\.\d+$")
PROBE_PLUGIN_PREFIX = "TilDcmProbe"
PROBES = {"A": "TilDcmProbeA", "B": "TilDcmProbeB"}
PROBE_TOOL_IDS = {"A": ("1", "3"), "B": ("2", "4")}  # probe and its Output Data tool
ENGINE_TIMEOUT_SECONDS = 900
SCAN_CHUNK_BYTES = 8 * 1024 * 1024
CONSOLE_TAIL_LINES = 25
TRUE_TEXT = {"true", "1", "yes"}


# --------------------------------------------------------------------------- marker


def new_marker() -> str:
    """Return a fresh random marker. It is a test value, not a credential."""
    return MARKER_PREFIX + secrets.token_hex(MARKER_RANDOM_BYTES)


def write_marker(path: Path, *, force: bool) -> str:
    """Write a new marker to ``path``; refuse to replace one unless ``force``."""
    if path.exists() and not force:
        raise FileExistsError(f"{path} exists; pass --force to replace it")
    marker = new_marker()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(marker, encoding="ascii")
    return marker


def read_marker(path: Path) -> str:
    """Read the marker, failing clearly if it is missing or malformed."""
    if not path.is_file():
        raise FileNotFoundError(f"no marker at {path}; run 'new-marker' first")
    marker = path.read_text(encoding="ascii").strip()
    if not marker.startswith(MARKER_PREFIX):
        raise ValueError(f"{path} does not hold an S2 marker")
    return marker


def redact(text: str, marker: str) -> str:
    """Replace the marker in ``text`` so console output can be shown safely."""
    return text.replace(marker, "<MARKER>")


# --------------------------------------------------------------------------- leak scan


def marker_patterns(marker: str) -> dict[str, bytes]:
    """Byte patterns for the marker as it could appear in a log or file.

    Covers UTF-8, UTF-16 (Windows logs) and base64 at all three alignments.
    """
    raw = marker.encode("utf-8")
    patterns = {
        "utf-8": raw,
        "utf-16-le": marker.encode("utf-16-le"),
        "utf-16-be": marker.encode("utf-16-be"),
    }
    for offset in range(3):
        encoded = base64.b64encode(b"\0" * offset + raw)
        start = (offset * 4 + 2) // 3  # skip characters that depend on the padding
        stop = len(encoded) - 4  # skip the last group, which depends on what follows
        patterns[f"base64@{offset}"] = encoded[start:stop]
    return patterns


def scan_bytes_stream(chunks: Iterable[bytes], patterns: Mapping[str, bytes]) -> set[str]:
    """Return the names of patterns found in a stream of chunks."""
    overlap = max(len(p) for p in patterns.values()) - 1
    found: set[str] = set()
    tail = b""
    for chunk in chunks:
        window = tail + chunk
        found.update(name for name, pattern in patterns.items() if pattern in window)
        tail = window[-overlap:] if overlap else b""
    return found


def _read_chunks(path: Path) -> Iterator[bytes]:
    with path.open("rb") as handle:
        while chunk := handle.read(SCAN_CHUNK_BYTES):
            yield chunk


@dataclass
class ScanResult:
    """Leak scan outcome. Holds paths and pattern names, never content."""

    files_scanned: int = 0
    leaks: dict[str, list[str]] = field(default_factory=dict)
    unreadable: list[str] = field(default_factory=list)
    missing_roots: list[str] = field(default_factory=list)


def iter_files(root: Path) -> Iterator[Path]:
    """Yield ``root`` if it is a file, else every file below it."""
    if root.is_file():
        yield root
    elif root.is_dir():
        yield from (p for p in root.rglob("*") if p.is_file())


def scan_paths(roots: Iterable[Path], patterns: Mapping[str, bytes]) -> ScanResult:
    """Scan every file under ``roots`` for any marker pattern."""
    result = ScanResult()
    seen: set[Path] = set()
    for root in roots:
        if not root.exists():
            result.missing_roots.append(str(root))
            continue
        for path in iter_files(root):
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            try:
                found = scan_bytes_stream(_read_chunks(path), patterns)
            except OSError:
                result.unreadable.append(str(path))
                continue
            result.files_scanned += 1
            if found:
                result.leaks[str(path)] = sorted(found)
    return result


def default_scan_roots(env: Mapping[str, str]) -> list[Path]:
    """Locations Designer, the engine and the SDK write to, from env variables."""
    roots: list[Path] = []
    local = env.get("LOCALAPPDATA")
    if local:
        alteryx = Path(local) / "Alteryx"
        roots += [alteryx / "Log", alteryx / "ErrorLogs"]
        roots += sorted(alteryx.glob("*.log"))  # per-plugin SDK logs
    temp = env.get("TEMP")
    if temp:
        roots += sorted(Path(temp).glob("Engine_*"))
    return roots


# --------------------------------------------------------------------------- workflow


def validate_connection_id(connection_id: str) -> str:
    """Accept only ID-like text, so it is safe to place in workflow XML."""
    if not CONNECTION_ID_PATTERN.fullmatch(connection_id):
        raise ValueError("connection ID must be 8-64 letters, digits or hyphens")
    return connection_id


def probe_folder(tool: str, version: str) -> str:
    """Return the installed tool folder name, e.g. ``TilDcmProbeA_1_0``."""
    if not VERSION_PATTERN.fullmatch(version):
        raise ValueError(f"bad tool version {version!r}")
    return f"{tool}_{version.replace('.', '_')}"


def render_workflow(
    template: str, connection_id: str, output_dir: Path, versions: Mapping[str, str]
) -> str:
    """Fill the template placeholders. Every value is validated or escaped."""
    text = template.replace("__CONNECTION_ID__", validate_connection_id(connection_id))
    text = text.replace("__OUTPUT_DIR__", escape(str(output_dir)))
    for key, tool in PROBES.items():
        version = versions[key]
        text = text.replace(f"__PROBE_{key}_FOLDER__", probe_folder(tool, version))
        text = text.replace(f"__PROBE_{key}_VERSION__", version)
    leftover = re.findall(r"__[A-Z_]+__", text)
    if leftover:
        raise ValueError(f"unfilled placeholders: {sorted(set(leftover))}")
    return text


def keep_probes(workflow_xml: str, keys: Iterable[str]) -> str:
    """Drop the probes not in ``keys`` (and their outputs) from a rendered workflow.

    Used when only one probe package is installed, for example after the other
    has been uninstalled in the install-order matrix.
    """
    keep = set(keys)
    if not keep or not keep <= set(PROBES):
        raise ValueError(f"probes must be a non-empty subset of {sorted(PROBES)}")
    drop = {tool_id for key, ids in PROBE_TOOL_IDS.items() if key not in keep for tool_id in ids}
    root = ET.fromstring(workflow_xml)  # noqa: S314 - rendered from our own template
    for parent_path, child_tag in (("Nodes", "Node"), ("Connections", "Connection")):
        parent = root.find(parent_path)
        for child in list(parent.findall(child_tag)) if parent is not None else []:
            ids = {child.get("ToolID")} | {e.get("ToolID") for e in child}
            if ids & drop:
                parent.remove(child)
    return '<?xml version="1.0"?>\n' + ET.tostring(root, encoding="unicode")


@dataclass(frozen=True)
class ProbeNode:
    """A probe tool found in a saved workflow. Contains no secret data."""

    tool_id: str
    plugin: str
    connection_id: str
    dcm_type: str
    config_elements: tuple[str, ...]


def probe_nodes(workflow_xml: str) -> list[ProbeNode]:
    """Return the probe tools in a saved workflow and their stored connection."""
    # A workflow the local user saved. Expat in CPython 3.13 limits entity expansion
    # and ElementTree does not fetch external entities.
    root = ET.fromstring(workflow_xml)  # noqa: S314
    nodes = []
    for node in root.iter("Node"):
        gui = node.find("GuiSettings")
        plugin = gui.get("Plugin", "") if gui is not None else ""
        if not plugin.startswith(PROBE_PLUGIN_PREFIX):
            continue
        config = node.find("Properties/Configuration")
        children = tuple(child.tag for child in config) if config is not None else ()
        element = config.find("Connection") if config is not None else None
        nodes.append(
            ProbeNode(
                tool_id=node.get("ToolID", ""),
                plugin=plugin,
                connection_id=(element.text or "").strip() if element is not None else "",
                dcm_type=element.get("DcmType", "") if element is not None else "",
                config_elements=children,
            )
        )
    return nodes


def connection_id_from_nodes(nodes: list[ProbeNode]) -> str:
    """Return the single connection ID shared by all probe tools."""
    ids = {node.connection_id for node in nodes if node.connection_id}
    if not nodes:
        raise ValueError("no TilDcmProbe tools found in the workflow")
    if len(ids) != 1:
        raise ValueError(f"expected one connection ID across probes, found {len(ids)}")
    return ids.pop()


# --------------------------------------------------------------------------- results


def read_probe_rows(path: Path) -> list[dict[str, str]]:
    """Read the CSV the Output Data tool wrote for one probe."""
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def _is_true(value: str | None) -> bool:
    return (value or "").strip().lower() in TRUE_TEXT


def check_probe_row(row: Mapping[str, str], tool: str, marker: str) -> list[str]:
    """Return failures for one probe's record (empty when it passes)."""
    expected = fingerprint(marker)
    failures = []
    if row.get("tool_name") != tool:
        failures.append(f"tool_name is {row.get('tool_name')!r}, expected {tool!r}")
    for flag in ("connection_id_present", "response_received", "has_credentials", "secret_found"):
        if not _is_true(row.get(flag)):
            failures.append(f"{flag} is not true")
    if (row.get("error_code") or "").strip():
        failures.append(f"error_code {row.get('error_code')!r}")
    if (row.get("secret_length") or "").strip() != str(expected.length):
        failures.append(f"secret_length {row.get('secret_length')!r} != {expected.length}")
    if row.get("secret_sha256_12") != expected.sha256_prefix:
        failures.append("secret_sha256_12 does not match the marker")
    return failures


# --------------------------------------------------------------------------- commands


def engine_path(env: Mapping[str, str], override: str | None) -> Path:
    """Return AlteryxEngineCmd.exe from ``--engine`` or the user install."""
    if override:
        return Path(override)
    local = env.get("LOCALAPPDATA")
    if not local:
        raise RuntimeError("LOCALAPPDATA is not set; pass --engine")
    return Path(local) / "Alteryx" / "bin" / "AlteryxEngineCmd.exe"


def run_engine(
    engine: Path, workflow: Path, run_dir: Path, *, redirect_temp: bool, sdk_verbose: bool
) -> int:
    """Run the workflow headlessly and save console output to ``run_dir``."""
    env = dict(os.environ)
    if redirect_temp:
        engine_temp = run_dir / "engine-temp"
        engine_temp.mkdir()
        env["TEMP"] = env["TMP"] = str(engine_temp)
    if sdk_verbose:
        env["AYX_SDK_VERBOSE"] = "1"
    completed = subprocess.run(
        [str(engine), str(workflow)],
        capture_output=True,
        env=env,
        timeout=ENGINE_TIMEOUT_SECONDS,
        check=False,
    )
    (run_dir / "engine-stdout.txt").write_bytes(completed.stdout)
    (run_dir / "engine-stderr.txt").write_bytes(completed.stderr)
    return completed.returncode


def print_scan(result: ScanResult) -> None:
    """Print a leak scan summary without any file content."""
    print(f"leak scan: {result.files_scanned} files scanned")
    for path, names in sorted(result.leaks.items()):
        print(f"  LEAK: {path} ({', '.join(names)})")
    for path in result.unreadable:
        print(f"  unreadable (locked?): {path}")
    if not result.leaks:
        print("  no marker found")


def cmd_new_marker(args: argparse.Namespace) -> int:
    """Create the marker file and print only its length and hash prefix."""
    try:
        marker = write_marker(MARKER_FILE, force=args.force)
    except FileExistsError as error:
        print(error, file=sys.stderr)
        return 1
    fp = fingerprint(marker)
    print(f"marker written to {MARKER_FILE} (length {fp.length}, sha256 {fp.sha256_prefix}...)")
    print("Copy it to the clipboard without displaying it (PowerShell):")
    print(f"  Get-Content -Raw '{MARKER_FILE}' | Set-Clipboard")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    """Scan the default locations (and any given files) for the marker."""
    marker = read_marker(MARKER_FILE)
    roots = default_scan_roots(os.environ) + [Path(p) for p in args.also]
    if args.from_workflow:
        roots.append(Path(args.from_workflow))
    result = scan_paths(roots, marker_patterns(marker))
    print_scan(result)
    return 1 if result.leaks else 0


def cmd_run(args: argparse.Namespace) -> int:
    """Render, run, check and scan. Returns 0 only when everything passes."""
    marker = read_marker(MARKER_FILE)
    saved_nodes: list[ProbeNode] = []
    if args.from_workflow:
        saved_nodes = probe_nodes(Path(args.from_workflow).read_text(encoding="utf-8-sig"))
        connection_id = connection_id_from_nodes(saved_nodes)
    else:
        connection_id = args.connection_id

    run_dir = RUNS_DIR / dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    output_dir = run_dir / "output"
    output_dir.mkdir(parents=True)
    workflow = run_dir / "s2_probe.yxmd"
    versions = {"A": args.a_version, "B": args.b_version}
    template = TEMPLATE.read_text(encoding="utf-8")
    rendered = render_workflow(template, connection_id, output_dir, versions)
    selected = sorted(set(args.probes.upper()))
    workflow.write_text(keep_probes(rendered, selected), "utf-8")

    engine = engine_path(os.environ, args.engine)
    code = run_engine(
        engine,
        workflow,
        run_dir,
        redirect_temp=not args.no_temp_redirect,
        sdk_verbose=not args.no_sdk_verbose,
    )
    console = (run_dir / "engine-stdout.txt").read_text("utf-8", errors="replace")
    print(f"engine exit code: {code}")
    for line in redact(console, marker).splitlines()[-CONSOLE_TAIL_LINES:]:
        print(f"  | {line}")

    report: dict[str, object] = {"engine_exit_code": code, "probes": {}}
    passed = True
    for key in selected:
        tool = PROBES[key]
        csv_path = output_dir / f"probe_{key.lower()}.csv"
        if not csv_path.is_file():
            failures = [f"no output file {csv_path.name}"]
            shape = ""
        else:
            rows = read_probe_rows(csv_path)
            failures = (
                check_probe_row(rows[0], tool, marker)
                if len(rows) == 1
                else [f"expected 1 row, got {len(rows)}"]
            )
            shape = rows[0].get("shape", "") if rows else ""
        passed &= not failures
        report["probes"][tool] = {"failures": failures, "shape": shape}  # type: ignore[index]
        print(f"{tool}: {'PASS' if not failures else 'FAIL'}")
        for failure in failures:
            print(f"  - {failure}")

    roots = [run_dir, *default_scan_roots(os.environ), *(Path(p) for p in args.also)]
    if args.from_workflow:
        roots.append(Path(args.from_workflow))
    scan = scan_paths(roots, marker_patterns(marker))
    print_scan(scan)
    report["saved_workflow_probes"] = [node.__dict__ for node in saved_nodes]
    report["leaks"] = scan.leaks
    report["unreadable"] = scan.unreadable
    (run_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    for node in saved_nodes:
        print(
            f"saved workflow tool {node.tool_id} ({node.plugin}): DcmType={node.dcm_type!r}, "
            f"config elements={list(node.config_elements)}"
        )
    ok = passed and not scan.leaks and not scan.unreadable
    if passed and not scan.leaks and scan.unreadable:
        print("Some files could not be scanned. Close Designer, then run 'scan'.")
    print(f"RESULT: {'PASS' if ok else 'FAIL'} (report: {run_dir / 'report.json'})")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    marker = sub.add_parser("new-marker", help="create the marker secret file")
    marker.add_argument("--force", action="store_true", help="replace an existing marker")
    marker.set_defaults(func=cmd_new_marker)

    run = sub.add_parser("run", help="run the probe workflow headlessly and check it")
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument("--connection-id", help="DCM connection ID (not secret)")
    source.add_argument("--from-workflow", help="workflow saved after picking a connection")
    run.add_argument("--a-version", default="1.0", help="installed TilDcmProbeA version")
    run.add_argument("--b-version", default="1.0", help="installed TilDcmProbeB version")
    run.add_argument(
        "--probes", default="AB", help="installed probes to run: A, B or AB (default AB)"
    )
    run.add_argument("--engine", help="path to AlteryxEngineCmd.exe")
    run.add_argument(
        "--no-temp-redirect",
        action="store_true",
        help="do not point the engine's TEMP at the run folder",
    )
    run.add_argument(
        "--no-sdk-verbose", action="store_true", help="do not set AYX_SDK_VERBOSE=1 for the run"
    )
    run.add_argument("--also", nargs="*", default=[], help="extra files or folders to scan")
    run.set_defaults(func=cmd_run)

    scan = sub.add_parser("scan", help="scan logs and files for the marker")
    scan.add_argument("--from-workflow", help="also scan this saved workflow")
    scan.add_argument("--also", nargs="*", default=[], help="extra files or folders to scan")
    scan.set_defaults(func=cmd_scan)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (
        FileNotFoundError,
        ValueError,
        RuntimeError,
        ET.ParseError,
        subprocess.TimeoutExpired,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
