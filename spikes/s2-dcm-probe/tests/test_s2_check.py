import base64
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import s2_check
from s2_check import (
    TEMPLATE,
    check_probe_row,
    connection_id_from_nodes,
    default_scan_roots,
    marker_patterns,
    new_marker,
    probe_nodes,
    read_marker,
    redact,
    render_workflow,
    scan_bytes_stream,
    scan_paths,
    write_marker,
)
from til_dcm_probe.shape import fingerprint

MARKER = "tils2-" + "ab" * 24
VERSIONS = {"A": "1.0", "B": "1.1"}


def test_new_marker_is_random_and_prefixed():
    first, second = new_marker(), new_marker()
    assert first != second
    assert first.startswith("tils2-") and len(first) == 6 + 48


def test_write_marker_refuses_to_overwrite(tmp_path):
    path = tmp_path / "marker.txt"
    marker = write_marker(path, force=False)
    assert read_marker(path) == marker
    with pytest.raises(FileExistsError):
        write_marker(path, force=False)
    assert write_marker(path, force=True) != marker


def test_read_marker_rejects_other_content(tmp_path):
    path = tmp_path / "marker.txt"
    path.write_text("not-a-marker")
    with pytest.raises(ValueError):
        read_marker(path)


def test_redact():
    assert redact(f"a {MARKER} b", MARKER) == "a <MARKER> b"


@pytest.mark.parametrize("prefix", [b"", b"x", b"xy", b"xyz", b"some log line: "])
@pytest.mark.parametrize("suffix", [b"", b"!", b"\n more"])
def test_base64_patterns_match_embedded_marker(prefix, suffix):
    encoded = base64.b64encode(prefix + MARKER.encode() + suffix)
    found = scan_bytes_stream([encoded], marker_patterns(MARKER))
    assert any(name.startswith("base64@") for name in found)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le", "utf-16-be"])
def test_text_encodings_match(encoding):
    data = f"log: refresh={MARKER} done".encode(encoding)
    assert encoding in scan_bytes_stream([data], marker_patterns(MARKER))


def test_match_across_chunk_boundary():
    data = b"x" * 100 + MARKER.encode() + b"y" * 100
    chunks = [data[i : i + 17] for i in range(0, len(data), 17)]
    assert "utf-8" in scan_bytes_stream(chunks, marker_patterns(MARKER))


def test_no_false_positive_on_fingerprint():
    fp = fingerprint(MARKER)
    data = f"secret_length={fp.length} sha={fp.sha256_prefix}".encode()
    assert scan_bytes_stream([data], marker_patterns(MARKER)) == set()


def test_scan_paths_reports_files_not_content(tmp_path, monkeypatch):
    (tmp_path / "clean.log").write_text("nothing here")
    leak_dir = tmp_path / "sub"
    leak_dir.mkdir()
    (leak_dir / "leak.log").write_bytes(MARKER.encode("utf-16-le"))
    missing = tmp_path / "missing"
    result = scan_paths([tmp_path, tmp_path / "clean.log", missing], marker_patterns(MARKER))
    assert result.files_scanned == 2  # duplicates are scanned once
    assert list(result.leaks) == [str(leak_dir / "leak.log")]
    assert result.leaks[str(leak_dir / "leak.log")] == ["utf-16-le"]
    assert result.missing_roots == [str(missing)]
    assert MARKER not in repr(result)


def test_scan_paths_records_unreadable(tmp_path, monkeypatch):
    path = tmp_path / "locked.log"
    path.write_text("x")

    def locked(_path):
        raise PermissionError("locked")

    monkeypatch.setattr(s2_check, "_read_chunks", locked)
    result = scan_paths([path], marker_patterns(MARKER))
    assert result.unreadable == [str(path)]


def test_default_scan_roots(tmp_path):
    local = tmp_path / "local"
    alteryx = local / "Alteryx"
    alteryx.mkdir(parents=True)
    (alteryx / "TilDcmProbeA.3.log").write_text("x")
    temp = tmp_path / "temp"
    (temp / "Engine_123_abc").mkdir(parents=True)
    roots = default_scan_roots({"LOCALAPPDATA": str(local), "TEMP": str(temp)})
    assert alteryx / "Log" in roots
    assert alteryx / "ErrorLogs" in roots
    assert alteryx / "TilDcmProbeA.3.log" in roots
    assert temp / "Engine_123_abc" in roots
    assert default_scan_roots({}) == []


def render(connection_id="0f8fad5b-d9cb-469f-a165-70867728950e", output=Path("C:/out & co")):
    return render_workflow(TEMPLATE.read_text(encoding="utf-8"), connection_id, output, VERSIONS)


def test_render_fills_every_placeholder_and_is_valid_xml():
    text = render()
    root = ET.fromstring(text)
    nodes = probe_nodes(text)
    assert [n.plugin for n in nodes] == ["TilDcmProbeA_1_0", "TilDcmProbeB_1_1"]
    assert all(n.dcm_type == "ConnectionId" for n in nodes)
    assert all(n.config_elements == ("Connection",) for n in nodes)
    files = [e.text for e in root.findall(".//Node/Properties/Configuration/File")]
    assert files == [r"C:\out & co\probe_a.csv", r"C:\out & co\probe_b.csv"]


@pytest.mark.parametrize("bad", ["", "short", "abc<def>ghi", "a" * 65, "x y z 1234"])
def test_render_rejects_unsafe_connection_ids(bad):
    with pytest.raises(ValueError):
        render(connection_id=bad)


def test_render_rejects_bad_version():
    with pytest.raises(ValueError):
        render_workflow(TEMPLATE.read_text(), "abcdefgh", Path("o"), {"A": "1", "B": "1.0"})


def test_connection_id_from_saved_workflow():
    nodes = probe_nodes(render(connection_id="abcdef12-3456"))
    assert connection_id_from_nodes(nodes) == "abcdef12-3456"


def test_connection_id_must_be_shared():
    text = render(connection_id="abcdef12-3456").replace("abcdef12-3456", "different-9999", 1)
    with pytest.raises(ValueError):
        connection_id_from_nodes(probe_nodes(text))


def test_connection_id_requires_probes():
    with pytest.raises(ValueError):
        connection_id_from_nodes(probe_nodes("<AlteryxDocument><Nodes/></AlteryxDocument>"))


def good_row(tool="TilDcmProbeA"):
    fp = fingerprint(MARKER)
    return {
        "tool_name": tool,
        "connection_id_present": "True",
        "response_received": "True",
        "has_credentials": "True",
        "secret_found": "True",
        "secret_length": str(fp.length),
        "secret_sha256_12": fp.sha256_prefix,
        "error_code": "",
    }


def test_check_probe_row_passes():
    assert check_probe_row(good_row(), "TilDcmProbeA", MARKER) == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tool_name", "TilDcmProbeB"),
        ("has_credentials", "False"),
        ("secret_found", ""),
        ("secret_length", "3"),
        ("secret_sha256_12", "000000000000"),
        ("error_code", "404"),
    ],
)
def test_check_probe_row_fails(field, value):
    row = good_row() | {field: value}
    assert check_probe_row(row, "TilDcmProbeA", MARKER)


def test_read_probe_rows(tmp_path):
    path = tmp_path / "probe_a.csv"
    path.write_text('\ufeff"tool_name","secret_length"\r\n"TilDcmProbeA","54"\r\n', "utf-8")
    assert s2_check.read_probe_rows(path) == [{"tool_name": "TilDcmProbeA", "secret_length": "54"}]


@pytest.mark.parametrize(
    ("keys", "kept"), [("A", {"1", "3"}), ("B", {"2", "4"}), ("AB", {"1", "2", "3", "4"})]
)
def test_keep_probes(keys, kept):
    text = s2_check.keep_probes(render(), keys)
    root = ET.fromstring(text)
    assert {n.get("ToolID") for n in root.iter("Node")} == kept
    for connection in root.iter("Connection"):
        origin = connection.find("Origin")
        if origin is not None:
            assert origin.get("ToolID") in kept


@pytest.mark.parametrize("keys", ["", "C", "AC"])
def test_keep_probes_rejects_unknown(keys):
    with pytest.raises(ValueError):
        s2_check.keep_probes(render(), keys)
