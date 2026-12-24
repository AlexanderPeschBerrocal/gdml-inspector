"""The --part option of tests/conftest.py, which spreads the browser suite over
several CI jobs: a mistake there would silently leave tests out."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def collect(*args: str) -> subprocess.CompletedProcess:
    command = [sys.executable, "-m", "pytest", "--collect-only", "-q"]
    return subprocess.run(
        [*command, "-p", "no:cacheprovider", "tests/test_units.py", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )


def names(*args: str) -> list[str]:
    result = collect(*args)
    assert result.returncode == 0, result.stdout + result.stderr
    return [line for line in result.stdout.splitlines() if "::" in line]


@pytest.mark.parametrize("count", [1, 2, 3])
def test_every_test_is_in_exactly_one_part(count):
    everything = names()
    parts = [names("--part", f"{n}/{count}") for n in range(1, count + 1)]

    assert len(everything) > 3
    assert sorted(name for part in parts for name in part) == sorted(everything)
    assert max(map(len, parts)) - min(map(len, parts)) <= 1


@pytest.mark.parametrize("value", ["0/2", "3/2", "0/0", "2", "a/b", "-1/2"])
def test_a_wrong_part_is_refused(value):
    result = collect(f"--part={value}")

    assert result.returncode == pytest.ExitCode.USAGE_ERROR
    assert "is not N/M" in result.stderr


def test_ci_runs_every_part_of_the_browser_suite():
    path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    if not path.exists():
        pytest.skip("the workflows are not part of an sdist")
    text = path.read_text("utf-8")
    listed = re.search(r"^ +part: \[(.*)\]$", text, re.MULTILINE)
    assert listed is not None
    parts = re.findall(r"'([^']+)'", listed[1])

    assert parts == [f"{n}/{len(parts)}" for n in range(1, len(parts) + 1)]
    assert "--part ${{ matrix.part }}" in text
