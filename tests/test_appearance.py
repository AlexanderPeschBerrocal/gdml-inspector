"""Run the shared JavaScript model without a browser when Node is available."""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "script",
    [
        "appearance_model.cjs",
        "presentation_model.cjs",
        "tree_model.cjs",
        "viewer_model.cjs",
    ],
)
def test_shared_viewer_models_and_saved_state_validation(script):
    node = shutil.which("node")
    if node is None:
        playwright = importlib.util.find_spec("playwright")
        if playwright and playwright.origin:
            bundled = Path(playwright.origin).parent / "driver" / "node"
            if bundled.exists():
                node = str(bundled)
    if node is None:
        pytest.skip("Node or Playwright's bundled Node is needed for the JS model")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [
            node,
            str(root / "tests" / script),
            str(root / "src/gdml_inspector/assets"),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
