#!/usr/bin/env python3
"""Print one version's CHANGELOG.md section as the text of its GitHub Release.

Usage:
  python scripts/release_notes.py 2026.12.0

CHANGELOG.md wraps long lines. GitHub joins them when it shows the file, but
keeps every line break on a release page, so they are joined here. Prints
nothing if the version has no section.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parents[1] / "CHANGELOG.md"
# Lines that start something new instead of continuing the line above:
# list items, headings, tables and quotes.
_NEW_BLOCK = re.compile(r"\s*(?:[-*+] |\d+[.)] |#{1,6} |\||>)")
_FENCE = re.compile(r"\s*(?:```|~~~)")


def section(changelog: str, version: str) -> str:
    """The lines below the version's heading, up to the next version."""
    lines: list[str] = []
    found = False
    for line in changelog.splitlines():
        if line.startswith("## ["):
            if found:
                break
            found = line.startswith(f"## [{version}]")
        elif found:
            lines.append(line)
    return "\n".join(lines).strip()


def join_wrapped_lines(text: str) -> str:
    """Put every paragraph and list item on one line; code blocks stay as is."""
    result: list[str] = []
    in_code = False
    can_continue = False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_code = not in_code
            result.append(line)
            can_continue = False
        elif in_code or not line.strip():
            result.append(line)
            can_continue = False
        elif can_continue and not _NEW_BLOCK.match(line):
            result[-1] = f"{result[-1].rstrip()} {line.strip()}"
        else:
            result.append(line)
            can_continue = not line.lstrip().startswith(("#", "|"))
    return "\n".join(result)


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: release_notes.py VERSION", file=sys.stderr)
        return 2
    notes = join_wrapped_lines(
        section(CHANGELOG.read_text(encoding="utf-8"), sys.argv[1])
    )
    if notes:
        print(notes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
