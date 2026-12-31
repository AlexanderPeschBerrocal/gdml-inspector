"""The pictures of the README and the user guide, and the detector they show."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from gdml_inspector.api import Geometry

ROOT = Path(__file__).resolve().parents[1]
PICTURES = ROOT / "docs" / "assets" / "screenshots"


@pytest.mark.parametrize("options", [[], ["--changed"]])
def test_the_demo_detector_is_drawn_without_diagnostics(tmp_path, options):
    out = tmp_path / "demo.gdml"
    script = ROOT / "docs" / "scripts" / "demo_detector.py"
    subprocess.run([sys.executable, str(script), str(out), *options], check=True)
    geometry = Geometry.load(out)
    assert len(geometry.placements) > 250
    assert not geometry.diagnostics


def test_every_picture_is_used_in_both_themes_and_exists():
    texts = [ROOT / "README.md", ROOT / "docs" / "user-guide.md"]
    text = "".join(path.read_text("utf-8") for path in texts)
    used = set(re.findall(r"assets/screenshots/([\w-]+\.png)", text))
    assert used == {path.name for path in PICTURES.glob("*.png")}
    names = {name.rsplit("-", 1)[0] for name in used}
    assert used == {
        f"{name}-{theme}.png" for name in names for theme in ("dark", "light")
    }
