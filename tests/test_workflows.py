"""The GitHub Actions workflows: tests of every push to main, one uv version."""

import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


needs_workflows = pytest.mark.skipif(
    not WORKFLOWS.exists(), reason="the workflows are not part of an sdist"
)


@needs_workflows
def test_every_push_to_main_has_a_run_of_its_own():
    """GitHub drops the older of two runs waiting in one group (#220)."""
    workflows = {path.name: path.read_text("utf-8") for path in WORKFLOWS.glob("*.yml")}
    # Releases are started by hand or by a tag; everything else tests main.
    tested = workflows.keys() - {"release.yml", "publish-release.yml"}
    assert tested >= {"ci.yml", "mypy.yml", "pyg4ometry.yml"}
    for name in sorted(tested):
        text = workflows[name]
        assert "\non:\n  push:\n    branches: [main]\n  pull_request:\n" in text, name
        # A group of a single job would drop waiting jobs in the same way.
        assert len(re.findall(r"^ *concurrency:", text, re.MULTILINE)) == 1, name
        block = re.search(r"^concurrency:\n((?:  .*\n)+)", text, re.MULTILINE)
        assert block is not None, name
        assert block[1].splitlines() == [
            "  group: ${{ github.workflow }}-"
            "${{ github.event_name == 'pull_request' && github.ref || github.run_id }}",
            "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}",
        ], name


@needs_workflows
def test_the_same_uv_version_is_used_everywhere():
    root = WORKFLOWS.parents[1]
    versions = set()
    for path in WORKFLOWS.glob("*.yml"):
        text = path.read_text("utf-8")
        found = re.findall(r"""^ +version: ["']?([\d.]+)["']?$""", text, re.MULTILINE)
        assert len(found) == text.count("uses: astral-sh/setup-uv@"), path.name
        versions.update(found)
    for path in (root / ".readthedocs.yaml", root / "docs" / "contributing.md"):
        found = re.findall(r"uv==([\d.]+\d)", path.read_text("utf-8"))
        assert found, path.name
        versions.update(found)
    assert len(versions) == 1, versions
