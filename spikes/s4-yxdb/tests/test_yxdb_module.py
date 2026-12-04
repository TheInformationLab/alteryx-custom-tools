"""Locating and lazily importing PyYXDBReader."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from ayx_plugins import yxdb_module as m


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    m._cache.clear()
    monkeypatch.setattr(sys, "path", list(sys.path))
    yield
    m._cache.clear()


def test_candidates_order_sdk_then_executable_then_registry(tmp_path):
    exe = tmp_path / "bin" / "Python" / "py-embed" / "python.exe"
    found = m.candidate_dirs(tmp_path / "sdk", str(exe), registry=lambda: [("registry HKCU", str(tmp_path / "reg"))])
    sources = [s for s, _ in found]
    assert sources == [
        "sdk alteryx_install_dir",
        "sdk alteryx_install_dir/bin",
        "sys.executable parents[2]",
        "registry HKCU",
        "registry HKCU/bin",
    ]
    assert found[2][1] == tmp_path / "bin"


def test_candidates_without_install_dir_or_registry():
    assert m.candidate_dirs(None, "python.exe", registry=list) == []


def test_find_bin_dir_returns_first_with_module(tmp_path):
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / m.MODULE_FILE).write_bytes(b"")
    assert m.find_bin_dir([("a", tmp_path / "a"), ("b", tmp_path / "b")]) == ("b", tmp_path / "b")
    assert m.find_bin_dir([("a", tmp_path / "a")]) is None


def test_load_not_found_lists_what_was_checked(monkeypatch, tmp_path):
    monkeypatch.setattr(m, "candidate_dirs", lambda *a: [("x", tmp_path)])
    with pytest.raises(m.YxdbModuleUnavailable, match="not found. Checked: x: "):
        m.load()


def test_load_import_failure_is_clear(monkeypatch, tmp_path):
    (tmp_path / m.MODULE_FILE).write_bytes(b"")
    monkeypatch.setattr(m, "candidate_dirs", lambda *a: [("x", tmp_path)])

    def fail(name):
        raise ImportError("DLL load failed")

    monkeypatch.setattr(m.importlib, "import_module", fail)
    monkeypatch.setattr(m.os, "add_dll_directory", lambda p: None, raising=False)
    with pytest.raises(m.YxdbModuleUnavailable, match="DLL load failed"):
        m.load()


def test_load_appends_bin_and_caches(monkeypatch, tmp_path):
    (tmp_path / m.MODULE_FILE).write_bytes(b"")
    monkeypatch.setattr(m, "candidate_dirs", lambda *a: [("x", tmp_path)])
    monkeypatch.setattr(m.importlib, "import_module", lambda name: "MODULE")
    added = []
    monkeypatch.setattr(m.os, "add_dll_directory", added.append, raising=False)
    first = m.load()
    assert (first.module, first.bin_dir, first.source) == ("MODULE", tmp_path, "x")
    assert sys.path[-1] == str(tmp_path) and added == [str(tmp_path)]
    assert m.load() is first


def test_registry_install_dirs_returns_pairs():
    found = m.registry_install_dirs()
    assert all(isinstance(s, str) and isinstance(Path(v), Path) for s, v in found)
