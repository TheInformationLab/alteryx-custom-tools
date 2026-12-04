"""Run spike S4 headlessly with AlteryxEngineCmd and summarise pass/fail.

Usage (from spikes/s4-yxdb):
    uv run python scripts/run_s4.py               # fixtures, T0c, T1, T2 on E1 and AMP
    uv run python scripts/run_s4.py --offline-only
    uv run python scripts/run_s4.py --large-rows 10000000

Writes everything under ``out/`` (gitignored): fixtures, generated workflows, engine logs
and ``out/results/summary.md``. The summary replaces home-folder paths with placeholders,
but review it before pasting anywhere public.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import s4_workflows as wf

ROOT = Path(__file__).resolve().parent.parent
ENGINES = {"e1": False, "amp": True}
GATING = ("types",)
LINE = re.compile(r"^(Error|Warning) - ToolId (\d+): (.*)$")
DIAG = re.compile(r"S4DIAG (\{.*\})")
PROBE_DIR = "TilYxdbProbe_1_0"
ENGINE_TIMEOUT_S = 3600


@dataclass
class Run:
    """One engine run."""

    exit_code: int
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    diag: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.exit_code in (0, 1) and not self.errors


@dataclass
class Result:
    """One row of the summary."""

    test: str
    fixture: str
    engine: str
    gating: bool
    status: str
    detail: str = ""
    diag: dict = field(default_factory=dict)


def scrub(text: str) -> str:
    """Replace the home folder (and so the user name) with a placeholder."""
    for var, label in (("LOCALAPPDATA", "%LOCALAPPDATA%"), ("APPDATA", "%APPDATA%"), ("USERPROFILE", "%USERPROFILE%")):
        value = os.environ.get(var)
        if value:
            text = text.replace(value, label).replace(value.replace("\\", "/"), label)
    return text.replace(str(ROOT), "<s4>")


def run_engine(engine_cmd: Path, workflow: Path, log_dir: Path, labels: dict[int, str] | None = None) -> Run:
    proc = subprocess.run(
        [str(engine_cmd), str(workflow)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=ENGINE_TIMEOUT_S,
    )
    log = proc.stdout + proc.stderr
    (log_dir / f"{workflow.stem}.log").write_text(log, encoding="utf-8")
    run = Run(proc.returncode)
    for line in log.splitlines():
        if m := DIAG.search(line):
            run.diag = json.loads(m.group(1))
            continue
        if m := LINE.match(line.strip()):
            label = (labels or {}).get(int(m.group(2)), f"tool {m.group(2)}")
            (run.errors if m.group(1) == "Error" else run.warnings).append(f"[{label}] {m.group(3)}")
    if proc.returncode >= 2 and not run.errors:
        run.errors.append(f"engine exit code {proc.returncode}")
    return run


def save(workflow: wf.Workflow, path: Path) -> Path:
    path.write_text(workflow.xml(path.stem), encoding="utf-8")
    return path


def failures(run: Run) -> str:
    return scrub("; ".join(run.errors[:6]) + (f" (+{len(run.errors) - 6} more)" if len(run.errors) > 6 else ""))


def make_fixtures(ctx: argparse.Namespace, kinds: list[str]) -> list[Result]:
    results = []
    for kind in kinds:
        for engine, amp in ENGINES.items():
            target = ctx.fixtures / f"{kind}_{engine}.yxdb"
            flow = save(
                wf.fixture_workflow(kind, amp, target, ctx.large_rows), ctx.workflows / f"fixture_{kind}_{engine}.yxmd"
            )
            run = run_engine(ctx.engine_cmd, flow, ctx.logs)
            status = "PASS" if run.ok and target.is_file() else "FAIL"
            results.append(Result("T0 fixture", target.stem, engine, True, status, failures(run)))
    return results


def verify(ctx: argparse.Namespace, test: str, fixture: Path, result: Path, engine: str, step: Run | None) -> Result:
    kind = fixture.stem.split("_")[0]
    gating = kind in GATING
    diag = {k: scrub(str(v)) for k, v in (step.diag if step else {}).items()}
    if step is not None and not step.ok:
        return Result(test, fixture.stem, engine, gating, "FAIL", "probe step: " + failures(step), diag)
    if not result.is_file():
        return Result(test, fixture.stem, engine, gating, "FAIL", "no result file", diag)
    flow = wf.verify_workflow(fixture, result, wf.fixture_fields(kind))
    path = save(flow, ctx.workflows / f"verify_{result.stem}.yxmd")
    run = run_engine(ctx.engine_cmd, path, ctx.logs, flow.labels)
    return Result(test, fixture.stem, engine, gating, "PASS" if run.ok else "FAIL", failures(run), diag)


def offline(ctx: argparse.Namespace) -> list[Result]:
    out = ctx.out / "offline"
    out.mkdir(exist_ok=True)
    proc = subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts" / "offline_check.py"), str(ctx.fixtures), str(out), "2"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    (ctx.logs / "offline_check.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    results = []
    for fixture in sorted(ctx.fixtures.glob("*.yxdb")):
        results.append(verify(ctx, "T0c offline", fixture, out / f"offline_{fixture.name}", "-", None))
    if proc.returncode:
        results.append(Result("T0c offline", "all", "-", True, "FAIL", scrub(proc.stdout[-500:] + proc.stderr[-500:])))
    return results


def in_designer(ctx: argparse.Namespace) -> list[Result]:
    results = []
    for fixture in sorted(ctx.fixtures.glob("*.yxdb")):
        for engine, amp in ENGINES.items():
            methods = ("chunked", "bulk") if fixture.stem.startswith("types") else ("chunked",)
            for method in methods:
                name = f"t1_{method}_{fixture.stem}_on_{engine}"
                result = ctx.results / f"{name}.yxdb"
                flow = wf.t1_read_workflow(fixture, result, amp, ctx.results / f"{name}_diag.csv", method)
                step = run_engine(ctx.engine_cmd, save(flow, ctx.workflows / f"{name}.yxmd"), ctx.logs, flow.labels)
                results.append(verify(ctx, f"T1 read ({method})", fixture, result, engine, step))
            name = f"t2_{fixture.stem}_on_{engine}"
            result = ctx.results / f"{name}.yxdb"
            flow = wf.t2_write_workflow(fixture, result, amp, ctx.results / f"{name}_diag.csv")
            step = run_engine(ctx.engine_cmd, save(flow, ctx.workflows / f"{name}.yxmd"), ctx.logs, flow.labels)
            results.append(verify(ctx, "T2 write", fixture, result, engine, step))
    return results


def summary(results: list[Result]) -> str:
    rows = [
        "| Test | Fixture | Engine | Gating | Result | Python | Records | Seconds | Peak MB | Detail |",
        "|" + "---|" * 10,
    ]
    for r in results:
        d = r.diag
        rows.append(
            f"| {r.test} | {r.fixture} | {r.engine} | {'yes' if r.gating else 'info'} | {r.status} | "
            f"{d.get('PythonVersion', '')} | {d.get('Records', '')} | {d.get('Seconds', '')} | "
            f"{d.get('PeakWorkingSetMB', '')} | {r.detail.replace('|', '/')[:400]} |"
        )
    gate = [r for r in results if r.gating]
    verdict = "PASS" if gate and all(r.status == "PASS" for r in gate) else "FAIL"
    return f"# S4 headless results\n\nGating verdict: **{verdict}**\n\n" + "\n".join(rows) + "\n"


def probe_installed() -> Path | None:
    for base in (os.environ.get("APPDATA"), os.environ.get("PROGRAMDATA")):
        if base and (Path(base) / "Alteryx" / "Tools" / PROBE_DIR).is_dir():
            return Path(base) / "Alteryx" / "Tools" / PROBE_DIR
    return None


def parse_args(argv: list[str]) -> argparse.Namespace:
    default_cmd = Path(os.environ.get("LOCALAPPDATA", "")) / "Alteryx" / "bin" / "AlteryxEngineCmd.exe"
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine-cmd", type=Path, default=default_cmd)
    parser.add_argument("--out", type=Path, default=ROOT / "out")
    parser.add_argument("--offline-only", action="store_true", help="Fixtures and T0c only; no probe needed")
    parser.add_argument("--large-rows", type=int, default=0, help="Also build large_* fixtures with this many rows")
    parser.add_argument("--skip-fixtures", action="store_true", help="Reuse fixtures already in out/fixtures")
    ctx = parser.parse_args(argv)
    ctx.out = ctx.out.resolve()
    for name in ("fixtures", "workflows", "logs", "results"):
        setattr(ctx, name, ctx.out / name)
        getattr(ctx, name).mkdir(parents=True, exist_ok=True)
    return ctx


def main(argv: list[str]) -> int:
    ctx = parse_args(argv)
    if not ctx.engine_cmd.is_file():
        print(f"AlteryxEngineCmd.exe not found at {scrub(str(ctx.engine_cmd))}; pass --engine-cmd")
        return 2
    probe = probe_installed()
    if not ctx.offline_only and probe is None:
        print(f"The probe tool ({PROBE_DIR}) is not installed. Install the .yxi first, or use --offline-only.")
        return 2
    kinds = ["types", "edge"] + (["large"] if ctx.large_rows else [])
    results = [] if ctx.skip_fixtures else make_fixtures(ctx, kinds)
    results += offline(ctx)
    if not ctx.offline_only:
        results += in_designer(ctx)
    text = summary(results)
    (ctx.results / "summary.md").write_text(text, encoding="utf-8")
    (ctx.results / "summary.json").write_text(json.dumps([asdict(r) for r in results], indent=2), encoding="utf-8")
    print(text)
    return 0 if "**PASS**" in text else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
