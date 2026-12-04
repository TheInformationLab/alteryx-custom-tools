"""Search Alteryx One output ZIPs for test secrets (spike S1b, step B12).

Run from spikes/s1-alteryx-one:

    uv run python scripts/check_no_token.py <output.zip> [<more.zip> ...] --tokens <file>

The tokens file holds one test secret per line, never a real credential. Every file in each
ZIP is searched for each token in UTF-8 and UTF-16 (Alteryx logs can be UTF-16). The tokens
are never printed; matches are reported as "token #<n>". The exit code is 1 when any token is
found, so zero matches is the only pass.
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

ENCODINGS = ("utf-8", "utf-16-le", "utf-16-be")


@dataclass(frozen=True)
class Match:
    archive: str
    member: str
    token_number: int
    encoding: str


def read_tokens(path: Path) -> list[str]:
    tokens = [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines()]
    tokens = [token for token in tokens if token]
    if not tokens:
        raise ValueError(f"{path} contains no tokens.")
    return tokens


def find_tokens(archive: Path, tokens: list[str]) -> list[Match]:
    matches = []
    with zipfile.ZipFile(archive) as zipped:
        for member in zipped.infolist():
            if member.is_dir():
                continue
            data = zipped.read(member)
            for number, token in enumerate(tokens, start=1):
                # UTF-16 text can also match the other byte order shifted by one byte, so
                # report each token once per file, under the first encoding that matched.
                encoding = next((e for e in ENCODINGS if token.encode(e) in data), None)
                if encoding:
                    matches.append(Match(archive.name, member.filename, number, encoding))
    return matches


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search output ZIPs for dummy tokens.")
    parser.add_argument("archives", nargs="+", type=Path)
    parser.add_argument("--tokens", required=True, type=Path, help="one dummy token per line")
    args = parser.parse_args(argv)

    tokens = read_tokens(args.tokens)
    matches = [match for archive in args.archives for match in find_tokens(archive, tokens)]
    for match in matches:
        where = f"{match.archive}:{match.member}"
        print(f"FOUND token #{match.token_number} ({match.encoding}) in {where}")
    searched = ", ".join(archive.name for archive in args.archives)
    print(f"{len(matches)} match(es) for {len(tokens)} token(s) in {searched}.")
    return 1 if matches else 0


if __name__ == "__main__":
    sys.exit(main())
