"""Build the probe .yxi: copy the hand-written UI into place, then run create-yxi.

Usage (from spikes/s4-yxdb): uv run python scripts/build_yxi.py
Output: workspace/build/yxi/TilYxdbProbe.yxi (gitignored). Nothing is installed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent / "workspace"
TOOL = "TilYxdbProbe"
YXI = WORKSPACE / "build" / "yxi" / f"{TOOL}.yxi"
CLI = Path(sys.executable).with_name("ayx_plugin_cli.exe")


def main() -> int:
    dist = WORKSPACE / "ui" / TOOL / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    shutil.copy(WORKSPACE / "ui-src" / TOOL / "index.html", dist / "index.html")
    # --omit-ui skips the npm build; create-yxi still copies ui/<tool>/dist into the package.
    proc = subprocess.run([str(CLI), "create-yxi", "--omit-ui"], cwd=WORKSPACE)
    if proc.returncode or not YXI.is_file():
        print(f"create-yxi failed (exit {proc.returncode})")
        return proc.returncode or 1
    with zipfile.ZipFile(YXI) as archive:
        names = archive.namelist()
    required = [f"{TOOL}_1_0/index.html", f"{TOOL}_1_0/main.pyz", f"{TOOL}_1_0/manifest.json", "Config.xml"]
    missing = [n for n in required if n not in names]
    pyyxdb = [n for n in names if "PyYXDBReader" in n]
    print(f"{YXI.relative_to(WORKSPACE.parent)}: {YXI.stat().st_size:,} bytes, {len(names)} entries")
    if missing or pyyxdb:
        print(f"missing: {missing}; must not bundle: {pyyxdb}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
