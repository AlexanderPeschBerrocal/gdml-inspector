"""scripts/release_notes.py turns a CHANGELOG section into release text."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "release_notes.py"
CHANGELOG = """# Changelog

## [Unreleased]

- Not yet.

## [2026.12.10] - 2026-12-30

- Later.

## [2026.12.1] - 2026-12-24

A paragraph over
two lines.

### Fixed

- An item over
  two lines (#1).
- **Another** item:
  - a nested one, also
    over two lines.

```bash
one
two
```

| a | b |
| - | - |
| 1 | 2 |

## [2026.12.0] - 2026-12-23

- Earlier.
"""
NOTES = """A paragraph over two lines.

### Fixed

- An item over two lines (#1).
- **Another** item:
  - a nested one, also over two lines.

```bash
one
two
```

| a | b |
| - | - |
| 1 | 2 |"""


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_only_this_versions_section_with_wrapped_lines_joined(script):
    notes = script.join_wrapped_lines(script.section(CHANGELOG, "2026.12.1"))
    assert notes == NOTES


def test_a_version_without_a_section_prints_nothing():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "1999.1.0"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == ""


def test_the_real_changelog_keeps_every_word(script):
    text = script.section(script.CHANGELOG.read_text("utf-8"), "2026.12.0")
    notes = script.join_wrapped_lines(text)
    assert notes.split() == text.split()
    assert len(notes.splitlines()) < len(text.splitlines())
