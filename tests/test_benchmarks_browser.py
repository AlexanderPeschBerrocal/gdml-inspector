"""The benchmark runner's browser measurements work for both viewers."""

import json
import subprocess
import sys

import pytest

from .test_benchmarks import ROOT

pytestmark = pytest.mark.usefixtures("webgl_renderer")


def test_browser_metrics(example_gdml, tmp_path):
    report = tmp_path / "out.json"
    # Its own process: the runner starts Playwright itself.
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "run_benchmarks.py"),
            # No synthetic scene: it takes minutes with software WebGL.
            *("--sizes", "--gdml", str(example_gdml), "--quality", "fast"),
            *("--browser", "--json", str(report)),
        ],
        check=True,
        cwd=tmp_path,
        timeout=300,  # only a guard against hanging
    )
    rows = json.loads(report.read_text(encoding="utf-8"))
    assert {row["mode"] for row in rows} == {"standalone", "lazy"}
    for row in rows:
        assert "browserError" not in row
        assert row["loadedVertices"] > 0
