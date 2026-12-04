import json
import zipfile

import build_probes
import pytest
from build_probes import (
    SCHEMA_FILES,
    SCHEMA_SETS,
    ToolBuild,
    expected_schemas,
    mismatch_overlay,
    set_tool_version,
    verify_yxi,
)

A = ToolBuild("probe-a", "TilDcmProbeA", "1.0")
B_MISMATCH = ToolBuild("probe-b", "TilDcmProbeB", "1.1", mismatch=True)
CONFIG = (
    "<AlteryxJavaScriptPlugin><Properties><MetaInfo><ToolVersion>{v}</ToolVersion>"
    "<DcmNamespace>{ns}</DcmNamespace></MetaInfo></Properties></AlteryxJavaScriptPlugin>"
)


def make_yxi(path, build, *, skip=(), namespace="tildropbox", schemas=None):
    schemas = schemas if schemas is not None else expected_schemas(build)
    folder = build.folder
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in schemas.items():
            if name not in skip:
                archive.writestr(f"{folder}/DcmSchemas/{name}", content)
        archive.writestr(
            f"{folder}/{folder}Config.xml", CONFIG.format(v=build.version, ns=namespace)
        )
        for module in ("__init__.py", "shape.py", "plugin.py"):
            archive.writestr(f"{folder}/site-packages/til_dcm_probe/{module}", "")
        for name in ("main.pyz", "index.html", "manifest.json"):
            archive.writestr(f"{folder}/{name}", "")
    return path


def test_folder_name_uses_underscored_version():
    assert A.folder == "TilDcmProbeA_1_0"
    assert B_MISMATCH.folder == "TilDcmProbeB_1_1"


def test_identical_set_ships_byte_identical_schemas():
    a, b = SCHEMA_SETS["identical"]
    assert expected_schemas(a) == expected_schemas(b)


def test_mismatch_changes_only_the_data_source():
    base, variant = expected_schemas(A), expected_schemas(B_MISMATCH)
    assert [n for n in SCHEMA_FILES if base[n] != variant[n]] == ["DataSources/dropbox.json"]
    schema = json.loads(variant["DataSources/dropbox.json"])
    assert schema["title"]["text"].endswith(build_probes.MISMATCH_TITLE_SUFFIX)
    assert build_probes.MISMATCH_FIELD in schema["fields"]
    assert {"id": build_probes.MISMATCH_FIELD} in schema["layouts"]["default"]["fields"]


def test_overlay_leaves_other_files_alone():
    assert mismatch_overlay("Credentials/oauth-tokens.json", b"x") == b"x"


def test_schema_ids_reference_the_namespace():
    connection = json.loads(expected_schemas(A)["Connections/dropbox-oauth.json"])
    assert connection["dataSource"] == "tildropbox.dropbox"
    assert connection["credentials"]["oauthTokens"]["extends"] == "tildropbox.oauth-tokens"
    credential = json.loads(expected_schemas(A)["Credentials/oauth-tokens.json"])
    assert credential["fields"]["secrets.refreshToken.value"]["isSensitive"] is True


def test_verify_accepts_good_yxi(tmp_path):
    assert verify_yxi(make_yxi(tmp_path / "a.yxi", A), A) == []


@pytest.mark.parametrize("missing", SCHEMA_FILES)
def test_verify_fails_on_missing_schema(tmp_path, missing):
    problems = verify_yxi(make_yxi(tmp_path / "a.yxi", A, skip={missing}), A)
    assert problems == [f"missing schema TilDcmProbeA_1_0/DcmSchemas/{missing}"]


def test_verify_fails_on_unversioned_schema_folder(tmp_path):
    # The version-bump gotcha: schemas left in the old version's folder.
    stale = ToolBuild("probe-a", "TilDcmProbeA", "1.1")
    path = make_yxi(tmp_path / "a.yxi", A)
    problems = verify_yxi(path, stale)
    assert any("missing schema" in p for p in problems)


def test_verify_fails_on_drift_and_namespace(tmp_path):
    schemas = expected_schemas(A) | {"Credentials/oauth-tokens.json": b"{}"}
    path = make_yxi(tmp_path / "a.yxi", A, schemas=schemas, namespace="other")
    problems = verify_yxi(path, A)
    assert any("differs from source" in p for p in problems)
    assert any("DcmNamespace" in p for p in problems)


def test_set_tool_version(tmp_path):
    path = tmp_path / "ayx_workspace.json"
    data = {
        "tool_version": "1.0",
        "tools": {
            "TilDcmProbeB": {"configuration": {"version": "1.0", "dcm_namespace": "tildropbox"}}
        },
    }
    path.write_text(json.dumps(data))
    set_tool_version(path, B_MISMATCH)
    updated = json.loads(path.read_text())
    assert updated["tool_version"] == "1.1"
    assert updated["tools"]["TilDcmProbeB"]["configuration"]["version"] == "1.1"


def test_set_tool_version_requires_namespace(tmp_path):
    path = tmp_path / "ayx_workspace.json"
    path.write_text(json.dumps({"tools": {"TilDcmProbeA": {"configuration": {}}}}))
    with pytest.raises(build_probes.BuildError):
        set_tool_version(path, A)
