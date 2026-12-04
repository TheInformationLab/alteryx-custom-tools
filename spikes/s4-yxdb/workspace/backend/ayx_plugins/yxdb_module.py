"""Find and lazily import Designer's ``PyYXDBReader`` extension module.

The module ships in the Designer ``bin`` folder, which is not on an SDK v2 tool's
``sys.path`` or DLL search path. It is never bundled with this tool.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MODULE_NAME = "PyYXDBReader"
MODULE_FILE = MODULE_NAME + ".pyd"
REGISTRY_SUBKEY = r"Software\SRC\Alteryx"
REGISTRY_VALUE = "LastInstallDir"
MIN_PYTHON = (3, 13, 16)


class YxdbModuleUnavailable(RuntimeError):
    """Designer's YXDB module could not be found or imported."""


@dataclass(frozen=True)
class LoadResult:
    """The imported module and how it was found."""

    module: Any
    bin_dir: Path
    source: str
    checked: tuple[str, ...] = field(default_factory=tuple)


def registry_install_dirs() -> list[tuple[str, str]]:
    """Return ``LastInstallDir`` from HKCU then HKLM, when present."""
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for label, hive in (("HKCU", winreg.HKEY_CURRENT_USER), ("HKLM", winreg.HKEY_LOCAL_MACHINE)):
        try:
            with winreg.OpenKey(hive, REGISTRY_SUBKEY) as key:
                value, _ = winreg.QueryValueEx(key, REGISTRY_VALUE)
        except OSError:
            continue
        found.append((f"registry {label} {REGISTRY_VALUE}", str(value)))
    return found


def candidate_dirs(
    install_dir: str | os.PathLike | None,
    executable: str,
    registry: Callable[[], Iterable[tuple[str, str]]] = registry_install_dirs,
) -> list[tuple[str, Path]]:
    """List (source, directory) pairs to search, most specific first."""
    candidates: list[tuple[str, Path]] = []
    if install_dir:
        base = Path(install_dir)
        candidates += [("sdk alteryx_install_dir", base), ("sdk alteryx_install_dir/bin", base / "bin")]
    exe = Path(executable)
    if len(exe.parents) > 2:
        candidates.append(("sys.executable parents[2]", exe.parents[2]))
    for source, value in registry():
        base = Path(value)
        candidates += [(source, base), (source + "/bin", base / "bin")]
    return candidates


def find_bin_dir(candidates: Iterable[tuple[str, Path]]) -> tuple[str, Path] | None:
    """Return the first candidate that contains ``PyYXDBReader.pyd``."""
    for source, path in candidates:
        if (path / MODULE_FILE).is_file():
            return source, path
    return None


_cache: dict[str, LoadResult] = {}
_dll_handles: list[Any] = []


def load(install_dir: str | os.PathLike | None = None) -> LoadResult:
    """Import ``PyYXDBReader`` from the Designer install. Raises ``YxdbModuleUnavailable``."""
    if MODULE_NAME in _cache:
        return _cache[MODULE_NAME]
    candidates = candidate_dirs(install_dir, sys.executable)
    checked = tuple(f"{source}: {path}" for source, path in candidates)
    hit = find_bin_dir(candidates)
    if hit is None:
        raise YxdbModuleUnavailable(
            f"YXDB needs Designer's {MODULE_FILE}, which was not found. Checked: {'; '.join(checked) or 'nothing'}"
        )
    source, bin_dir = hit
    if hasattr(os, "add_dll_directory"):
        _dll_handles.append(os.add_dll_directory(str(bin_dir)))
    if str(bin_dir) not in sys.path:
        sys.path.append(str(bin_dir))
    try:
        module = importlib.import_module(MODULE_NAME)
    except ImportError as exc:
        version = ".".join(map(str, sys.version_info[:3]))
        hint = "" if sys.version_info[:3] >= MIN_PYTHON else f" It needs Python {'.'.join(map(str, MIN_PYTHON))}+."
        raise YxdbModuleUnavailable(
            f"Could not import {MODULE_NAME} from {bin_dir} on Python {version}: {exc}.{hint}"
        ) from exc
    result = LoadResult(module, bin_dir, source, checked)
    _cache[MODULE_NAME] = result
    return result
