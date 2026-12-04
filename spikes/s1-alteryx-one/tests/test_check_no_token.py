"""Tests for scripts/check_no_token.py."""

import zipfile
from pathlib import Path

import pytest
from check_no_token import find_tokens, main, read_tokens

TOKEN = "S1B-DUMMY-0001"  # noqa: S105 - a made-up test value


def make_zip(tmp_path: Path, members: dict[str, bytes]) -> Path:
    path = tmp_path / "output.zip"
    with zipfile.ZipFile(path, "w") as zipped:
        for name, data in members.items():
            zipped.writestr(name, data)
    return path


def test_clean_archive_has_no_matches(tmp_path: Path) -> None:
    archive = make_zip(tmp_path, {"AlteryxEngine.log": b"secret_fingerprints=len:14,sha256:ab"})

    assert find_tokens(archive, [TOKEN]) == []


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16-le"])
def test_token_is_found_in_utf8_and_utf16_logs(tmp_path: Path, encoding: str) -> None:
    archive = make_zip(tmp_path, {"AdditionalLogs/log.txt": f"x {TOKEN} y".encode(encoding)})

    matches = find_tokens(archive, ["other-token", TOKEN])

    assert [(m.member, m.token_number, m.encoding) for m in matches] == [
        ("AdditionalLogs/log.txt", 2, encoding)
    ]


def test_main_exits_1_on_a_match_without_printing_the_token(tmp_path: Path, capsys) -> None:
    archive = make_zip(tmp_path, {"S1b_dcm_probe.csv": TOKEN.encode()})
    tokens = tmp_path / "tokens.txt"
    tokens.write_text(f"{TOKEN}\n", encoding="utf-8")

    assert main([str(archive), "--tokens", str(tokens)]) == 1
    assert TOKEN not in capsys.readouterr().out


def test_empty_tokens_file_is_rejected(tmp_path: Path) -> None:
    tokens = tmp_path / "tokens.txt"
    tokens.write_text("\n\n", encoding="utf-8")

    with pytest.raises(ValueError, match="no tokens"):
        read_tokens(tokens)
