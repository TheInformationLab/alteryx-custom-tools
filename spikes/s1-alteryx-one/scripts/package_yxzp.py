"""Package spike workflows as .yxzp files (a zip with the workflow at the root).

Run from spikes/s1-alteryx-one:

    uv run python scripts/package_yxzp.py            # all workflows in workflows/
    uv run python scripts/package_yxzp.py workflows/S1a_probe.yxmd

Layout: this matches a Designer-exported .yxzp inspected locally: the .yxmd at the zip root,
supporting files in sub-folders, no manifest, and the main workflow's file name as the zip
comment. Designer's import reads that comment to decide which workflow to open; without it,
import fails with 'The file "<name>" does not exist.' Alteryx does not document the format,
so the Designer route (File > Save As > Alteryx One, Designer Workflow Package) stays the
reference.
These workflows have no macros or input files, so the package holds only the .yxmd.
The YXI tool is never inside a .yxzp; it must be installed through Environment Customization.
"""

from __future__ import annotations

import sys
import xml.dom.minidom
import zipfile
from pathlib import Path

SPIKE_DIR = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = SPIKE_DIR / "workflows"
OUTPUT_DIR = SPIKE_DIR / "build"


def package(workflow: Path, output_dir: Path = OUTPUT_DIR) -> Path:
    if workflow.suffix.lower() != ".yxmd":
        raise ValueError(f"{workflow} is not a .yxmd workflow")
    # Fail before zipping a malformed workflow. Inputs are this repo's own files.
    xml.dom.minidom.parse(str(workflow))  # noqa: S318
    output_dir.mkdir(exist_ok=True)
    target = output_dir / f"{workflow.stem}.yxzp"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as yxzp:
        yxzp.write(workflow, workflow.name)
        yxzp.comment = workflow.name.encode("utf-8")
    return target


def main(argv: list[str]) -> int:
    workflows = [Path(arg).resolve() for arg in argv] or sorted(WORKFLOW_DIR.glob("*.yxmd"))
    if not workflows:
        print(f"No workflows found in {WORKFLOW_DIR}", file=sys.stderr)
        return 1
    for workflow in workflows:
        target = package(workflow)
        print(f"{target.relative_to(SPIKE_DIR)}  <-  {workflow.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
