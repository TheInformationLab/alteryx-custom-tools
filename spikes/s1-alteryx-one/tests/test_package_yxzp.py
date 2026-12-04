"""Tests for scripts/package_yxzp.py."""

import zipfile
from pathlib import Path

import pytest
from package_yxzp import package

WORKFLOW_XML = b'<?xml version="1.0"?>\n<AlteryxDocument yxmdVer="2026.1" RunE2="T" />\n'


@pytest.fixture
def workflow(tmp_path: Path) -> Path:
    path = tmp_path / "Example flow.yxmd"
    path.write_bytes(WORKFLOW_XML)
    return path


def test_package_puts_workflow_at_zip_root(workflow: Path, tmp_path: Path) -> None:
    target = package(workflow, tmp_path / "out")

    with zipfile.ZipFile(target) as yxzp:
        assert yxzp.namelist() == ["Example flow.yxmd"]
        assert yxzp.read("Example flow.yxmd") == WORKFLOW_XML


def test_package_names_main_workflow_in_zip_comment(workflow: Path, tmp_path: Path) -> None:
    # Designer reads the zip comment to find the workflow to open after import.
    target = package(workflow, tmp_path / "out")

    with zipfile.ZipFile(target) as yxzp:
        assert yxzp.comment == b"Example flow.yxmd"


def test_package_rejects_non_workflow(tmp_path: Path) -> None:
    macro = tmp_path / "macro.yxmc"
    macro.write_bytes(WORKFLOW_XML)

    with pytest.raises(ValueError, match="not a .yxmd"):
        package(macro, tmp_path / "out")


def test_package_rejects_malformed_xml(tmp_path: Path) -> None:
    broken = tmp_path / "broken.yxmd"
    broken.write_bytes(b"<AlteryxDocument>")

    with pytest.raises(Exception, match="no element found"):
        package(broken, tmp_path / "out")
