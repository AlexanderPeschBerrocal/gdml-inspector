"""The GitHub Actions workflows test every push to main."""

import re
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


@pytest.mark.skipif(
    not WORKFLOWS.exists(), reason="the workflows are not part of an sdist"
)
def test_only_pull_requests_share_a_concurrency_group():
    """GitHub drops the older of two runs waiting in one group (#220)."""
    checked = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        text = path.read_text("utf-8")
        if not re.search(r"^  pull_request:", text, re.MULTILINE):
            continue
        checked.append(path.name)
        block = re.search(r"^concurrency:\n((?:  .*\n)+)", text, re.MULTILINE)
        assert block is not None, path.name
        assert block[1].splitlines() == [
            "  group: ${{ github.workflow }}-"
            "${{ github.event_name == 'pull_request' && github.ref || github.run_id }}",
            "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}",
        ], path.name
    assert "ci.yml" in checked
