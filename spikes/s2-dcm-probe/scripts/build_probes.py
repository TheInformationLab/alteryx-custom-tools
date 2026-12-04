"""Build the S2 DCM probe .yxi files from one shared schema and code source.

Run from ``spikes/s2-dcm-probe``::

    uv run python scripts/build_probes.py            # both schema sets
    uv run python scripts/build_probes.py --set identical

Each tool workspace is copied to ``build/<set>/`` so that the committed
workspaces stay clean. The shared schemas are copied into the versioned
``DcmSchemas/<ToolClass>_<version>/`` folder that ayx-plugin-cli 1.4.0 reads,
and every built .yxi is unzipped and checked. A missing schema fails the build.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

SPIKE_ROOT = Path(__file__).resolve().parent.parent
SHARED = SPIKE_ROOT / "shared"
SCHEMA_SOURCE = SHARED / "schemas"
CORE_SOURCE = SHARED / "dcm_probe_core"
UI_SOURCE = SHARED / "ui" / "src"
BUILD_ROOT = SPIKE_ROOT / "build"
DIST_ROOT = SPIKE_ROOT / "dist"

DCM_NAMESPACE = "tildropbox"
SCHEMA_FOLDERS = ("DataSources", "Credentials", "Connections")
SCHEMA_FILES = (
    "DataSources/dropbox.json",
    "Credentials/oauth-tokens.json",
    "Connections/dropbox-oauth.json",
)
CORE_MODULES = ("til_dcm_probe/__init__.py", "til_dcm_probe/shape.py", "til_dcm_probe/plugin.py")
MISMATCH_TITLE_SUFFIX = " [B 1.1 variant]"
MISMATCH_FIELD = "parameters.variantMarker"
COPY_IGNORE = shutil.ignore_patterns(
    "node_modules", ".ayx_cli.cache", "dist", "build", "*.egg-info", "__pycache__", ".doit*"
)


@dataclass(frozen=True)
class ToolBuild:
    """One tool package to build in one schema set."""

    workspace: str  # folder under the spike root, e.g. "probe-a"
    tool: str  # tool class name, e.g. "TilDcmProbeA"
    version: str  # tool version, e.g. "1.0"
    mismatch: bool = False  # apply the variant overlay to the schemas

    @property
    def folder(self) -> str:
        """The CLI's tool folder name, e.g. ``TilDcmProbeA_1_0``."""
        return f"{self.tool}_{self.version.replace('.', '_')}"


SCHEMA_SETS: dict[str, tuple[ToolBuild, ...]] = {
    "identical": (
        ToolBuild("probe-a", "TilDcmProbeA", "1.0"),
        ToolBuild("probe-b", "TilDcmProbeB", "1.0"),
    ),
    "mismatch": (ToolBuild("probe-b", "TilDcmProbeB", "1.1", mismatch=True),),
}


class BuildError(RuntimeError):
    """Raised when a build step or a .yxi check fails."""


def mismatch_overlay(name: str, content: bytes) -> bytes:
    """Return the schema bytes for the mismatch variant.

    Only the data source changes: its title is marked and one optional field is
    added, so the install-order matrix can see which copy Designer loaded.
    """
    if name != "DataSources/dropbox.json":
        return content
    schema = json.loads(content)
    schema["title"]["text"] += MISMATCH_TITLE_SUFFIX
    schema["fields"][MISMATCH_FIELD] = {
        "type": "text",
        "required": False,
        "title": {
            "translationId": "dc.schemas.datasource.tildropbox.dropbox.variantMarker",
            "text": "Variant marker (B 1.1 only)",
        },
    }
    schema["layouts"]["default"]["fields"].append({"id": MISMATCH_FIELD})
    return (json.dumps(schema, indent=2) + "\n").encode("utf-8")


def expected_schemas(build: ToolBuild) -> dict[str, bytes]:
    """Return the exact schema bytes this build must ship, keyed by relative path."""
    expected = {}
    for name in SCHEMA_FILES:
        content = (SCHEMA_SOURCE / name).read_bytes()
        expected[name] = mismatch_overlay(name, content) if build.mismatch else content
    return expected


def check_schema_source() -> None:
    """Fail early if the shared schema source is incomplete or invalid JSON."""
    for name in SCHEMA_FILES:
        path = SCHEMA_SOURCE / name
        if not path.is_file():
            raise BuildError(f"missing schema source: {path.relative_to(SPIKE_ROOT)}")
        json.loads(path.read_bytes())


def stage_workspace(build: ToolBuild, stage: Path) -> Path:
    """Copy the workspace, shared code, UI source and schemas into ``stage``."""
    source = SPIKE_ROOT / build.workspace
    ui_name = f"ui/{build.tool}"
    node_modules = source / ui_name / "node_modules"
    if not node_modules.is_dir():
        raise BuildError(f"run 'npm ci' in {build.workspace}/{ui_name} first")

    workspace = stage / build.workspace
    staged_link = workspace / ui_name / "node_modules"
    if staged_link.is_symlink() or os.path.isjunction(staged_link):
        os.rmdir(staged_link)  # remove the link only, never the linked node_modules
    shutil.rmtree(workspace, ignore_errors=True)
    shutil.copytree(source, workspace, ignore=COPY_IGNORE)
    shared_core = stage / "shared" / "dcm_probe_core"
    if not shared_core.exists():
        shutil.copytree(CORE_SOURCE, shared_core, ignore=COPY_IGNORE)

    link_directory(node_modules, workspace / ui_name / "node_modules")
    ui_src = workspace / ui_name / "src"
    shutil.rmtree(ui_src, ignore_errors=True)
    shutil.copytree(UI_SOURCE, ui_src)

    set_tool_version(workspace / "ayx_workspace.json", build)
    schema_dir = workspace / "DcmSchemas" / build.folder
    for name, content in expected_schemas(build).items():
        target = schema_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return workspace


def link_directory(target: Path, link: Path) -> None:
    """Point ``link`` at ``target`` without copying (a junction on Windows)."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def set_tool_version(workspace_json: Path, build: ToolBuild) -> None:
    """Set the tool and package version in a staged ``ayx_workspace.json``."""
    data = json.loads(workspace_json.read_text(encoding="utf-8"))
    tool = data["tools"][build.tool]["configuration"]
    if tool.get("dcm_namespace") != DCM_NAMESPACE:
        raise BuildError(f"{build.tool}: dcm_namespace must be {DCM_NAMESPACE!r}")
    tool["version"] = build.version
    data["tool_version"] = build.version
    workspace_json.write_text(json.dumps(data, indent=4), encoding="utf-8")


def run_cli(workspace: Path, *args: str) -> None:
    """Run ayx_plugin_cli in ``workspace``; it must run inside the uv environment."""
    cli = shutil.which("ayx_plugin_cli")
    if cli is None:
        raise BuildError("ayx_plugin_cli not on PATH; run this script with 'uv run'")
    result = subprocess.run([cli, *args], cwd=workspace, check=False)
    if result.returncode != 0:
        raise BuildError(f"ayx_plugin_cli {' '.join(args)} failed ({result.returncode})")


def find_member(names: list[str], suffix: str) -> str | None:
    """Return the first archive member whose path ends with ``suffix``."""
    suffix = suffix.replace("\\", "/")
    return next((n for n in names if n.replace("\\", "/").endswith(suffix)), None)


def verify_yxi(yxi: Path, build: ToolBuild) -> list[str]:
    """Return a list of problems with a built .yxi (empty when it is good)."""
    problems: list[str] = []
    with zipfile.ZipFile(yxi) as archive:
        names = archive.namelist()
        for name, content in expected_schemas(build).items():
            member = find_member(names, f"{build.folder}/DcmSchemas/{name}")
            if member is None:
                problems.append(f"missing schema {build.folder}/DcmSchemas/{name}")
            elif archive.read(member) != content:
                problems.append(f"schema differs from source: {member}")
        config = find_member(names, f"{build.folder}/{build.folder}Config.xml")
        if config is None:
            problems.append(f"missing {build.folder}Config.xml")
        else:
            text = archive.read(config).decode("utf-8-sig")
            if f"<DcmNamespace>{DCM_NAMESPACE}</DcmNamespace>" not in text:
                problems.append(f"{config}: DcmNamespace is not {DCM_NAMESPACE}")
            if f"<ToolVersion>{build.version}</ToolVersion>" not in text:
                problems.append(f"{config}: ToolVersion is not {build.version}")
        for module in CORE_MODULES:
            if find_member(names, module) is None:
                problems.append(f"shared module not bundled: {module}")
        for required in ("main.pyz", "index.html", "manifest.json"):
            if find_member(names, f"{build.folder}/{required}") is None:
                problems.append(f"missing {build.folder}/{required}")
    return problems


def build_one(build: ToolBuild, set_name: str) -> Path:
    """Stage, build and verify one .yxi. Returns its path under ``dist/``."""
    stage = BUILD_ROOT / set_name
    workspace = stage_workspace(build, stage)
    run_cli(workspace, "create-yxi")
    built = sorted((workspace / "build" / "yxi").glob("*.yxi"))
    if len(built) != 1:
        raise BuildError(f"{build.folder}: expected one .yxi, found {len(built)}")
    target = DIST_ROOT / set_name / f"{build.folder}.yxi"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(built[0], target)
    problems = verify_yxi(target, build)
    if problems:
        raise BuildError(f"{target.name}:\n  " + "\n  ".join(problems))
    return target


def sha256_file(path: Path) -> str:
    """Return the hex SHA-256 of a file."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_info(outputs: list[Path]) -> dict[str, Any]:
    """Describe the toolchain without machine-specific paths."""
    node = subprocess.run(
        ["node", "--version"], capture_output=True, text=True, check=False, shell=False
    )
    return {
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "ayx_plugin_cli": metadata.version("ayx-plugin-cli"),
        "ayx_python_sdk": metadata.version("ayx-python-sdk"),
        "node": node.stdout.strip(),
        "packages": {path.relative_to(DIST_ROOT).as_posix(): sha256_file(path) for path in outputs},
    }


def main(argv: list[str] | None = None) -> int:
    """Build the requested schema sets and print what was built."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", choices=[*SCHEMA_SETS, "all"], default="all")
    args = parser.parse_args(argv)
    names = list(SCHEMA_SETS) if args.set == "all" else [args.set]

    check_schema_source()
    outputs = []
    try:
        for name in names:
            for build in SCHEMA_SETS[name]:
                print(f"== building {name}/{build.folder}", flush=True)
                outputs.append(build_one(build, name))
    except BuildError as error:
        print(f"BUILD FAILED: {error}", file=sys.stderr)
        return 1

    info = build_info(outputs)
    for name in names:
        (DIST_ROOT / name / "build-info.json").write_text(
            json.dumps(info, indent=2), encoding="utf-8"
        )
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
