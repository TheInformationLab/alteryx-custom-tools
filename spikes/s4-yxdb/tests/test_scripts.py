"""Workflow generation and the headless runner's parsing."""

from __future__ import annotations

import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import run_s4
import s4_workflows as wf


def nodes(workflow: wf.Workflow) -> list[ET.Element]:
    return ET.fromstring(workflow.xml("x").encode()).findall("./Nodes/Node")


def test_fixture_fields():
    assert wf.fixture_fields("types")[:3] == ("id", "b64", "f_bool") and len(wf.fixture_fields("types")) == 18
    assert "e_fixed_big" in wf.fixture_fields("edge")
    assert wf.fixture_fields("large") == ("n", "d", "s", "dt", "flag")


@pytest.mark.parametrize("kind", ["types", "edge", "large"])
def test_fixture_workflows_parse(kind, tmp_path):
    flow = wf.fixture_workflow(kind, True, tmp_path / "f.yxdb", 10)
    assert nodes(flow)[-1].find("./Properties/Configuration/File").text == str(tmp_path / "f.yxdb")
    assert ET.fromstring(flow.xml("x").encode()).find("./Properties/RunWithE2").get("value") == "True"


def test_t1_probe_node(tmp_path):
    flow = wf.t1_read_workflow(tmp_path / "f.yxdb", tmp_path / "r.yxdb", False, tmp_path / "d.csv", "bulk")
    probe = nodes(flow)[0]
    assert probe.find("GuiSettings").get("Plugin") == wf.PROBE_PLUGIN
    config = probe.find("./Properties/Configuration")
    assert (config.findtext("Mode"), config.findtext("ReadMethod")) == ("read", "bulk")
    assert probe.find("./Properties/SdkSettings").get("PluginDir") == wf.PROBE_PLUGIN
    assert probe.find("EngineSettings").get("EngineDll") == "SdkEnginePlugin.dll"


def test_t2_write_connects_input_to_probe(tmp_path):
    flow = wf.t2_write_workflow(tmp_path / "f.yxdb", tmp_path / "w.yxdb", True, tmp_path / "d.csv")
    assert any('Origin ToolID="1"' in c and 'Destination ToolID="2"' in c for c in flow.connections)


def test_verify_is_amp_with_meta_and_per_field_checks(tmp_path):
    flow = wf.verify_workflow(tmp_path / "a.yxdb", tmp_path / "b.yxdb", ("x", "y"))
    assert flow.amp
    assert [v for v in flow.labels.values() if v.startswith("EE")] == ["EE all", "EE meta", "EE field x", "EE field y"]


LOG = """Started running x.yxmd
ToolId 1: S4DIAG {"OK": true, "Records": 3, "PythonVersion": "3.13.16"}
Error - ToolId 8: Record 1 field Type: Expected "Byte", Actual "Int32"
Warning - ToolId 2: something
Finished in 0.4 seconds with 1 error
"""


def test_run_engine_parses_errors_warnings_and_diagnostics(monkeypatch, tmp_path):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 2, LOG, ""))
    run = run_s4.run_engine(Path("engine.exe"), tmp_path / "x.yxmd", tmp_path, {8: "EE meta"})
    assert run.errors == ['[EE meta] Record 1 field Type: Expected "Byte", Actual "Int32"']
    assert run.warnings == ["[tool 2] something"] and run.diag["Records"] == 3
    assert not run.ok and (tmp_path / "x.log").is_file()


def test_run_engine_nonzero_exit_without_messages_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 3, "", "crash"))
    assert run_s4.run_engine(Path("e.exe"), tmp_path / "x.yxmd", tmp_path).errors == ["engine exit code 3"]


def test_scrub_replaces_home(monkeypatch):
    monkeypatch.setenv("USERPROFILE", "C:\\Users\\someone")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("APPDATA", raising=False)
    assert run_s4.scrub("C:\\Users\\someone\\x") == "%USERPROFILE%\\x"


def test_summary_verdict_uses_gating_rows_only():
    rows = [run_s4.Result("T1", "types_e1", "e1", True, "PASS"), run_s4.Result("T1", "edge_e1", "e1", False, "FAIL")]
    assert "**PASS**" in run_s4.summary(rows)
    rows.append(run_s4.Result("T2", "types_e1", "amp", True, "FAIL", "a|b"))
    text = run_s4.summary(rows)
    assert "**FAIL**" in text and "a/b" in text
    assert "**FAIL**" in run_s4.summary([])
