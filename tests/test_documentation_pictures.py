"""The pictures of the README and the user guide, and the detector they show."""

import itertools
import math
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from gdml_inspector.api import Geometry

ROOT = Path(__file__).resolve().parents[1]
PICTURES = ROOT / "docs" / "assets" / "screenshots"


@pytest.fixture(params=[[], ["--changed"]], ids=["first", "changed"])
def demo(request, tmp_path):
    out = tmp_path / "demo.gdml"
    script = ROOT / "docs" / "scripts" / "demo_detector.py"
    subprocess.run([sys.executable, str(script), str(out), *request.param], check=True)
    return out


def test_the_demo_detector_is_drawn_without_diagnostics(demo):
    geometry = Geometry.load(demo)
    assert len(geometry.placements) > 250
    assert not geometry.diagnostics


def gap(first, second):
    """The largest distance between two rectangles along one of their sides."""
    best = -math.inf
    for corners in (first, second):
        for (ax, ay), (bx, by) in zip(corners, corners[1:3], strict=False):
            length = math.hypot(bx - ax, by - ay)
            along = ((bx - ax) / length, (by - ay) / length)
            one, two = (
                [x * along[0] + y * along[1] for x, y in shape]
                for shape in (first, second)
            )
            best = max(best, min(two) - max(one), min(one) - max(two))
    return best


def test_the_parts_of_the_demo_detector_do_not_overlap(demo):
    root = ET.parse(demo).getroot()
    solids = {solid.get("name"): solid for solid in root.find("solids")}
    placed = {}  # volume: its placements as (x, y, z, angle)
    for item in root.iter("physvol"):
        position, rotation = item.find("position"), item.find("rotation")
        # ROOT ignores a position or rotation without a name.
        assert position.get("name") and rotation.get("name")
        placed.setdefault(item.find("volumeref").get("ref"), []).append(
            (*(float(position.get(axis)) for axis in "xyz"), float(rotation.get("z")))
        )

    regions = []  # (volume, smallest and largest radius, smallest and largest |z|)
    for name, places in placed.items():
        solid = solids[f"{name}_solid"]
        half = float(solid.get("z")) / 2
        if solid.tag == "tube":
            radii = [float(solid.get("rmin")), float(solid.get("rmax"))]
            per_side = sum(z == places[0][2] for _, _, z, _ in places)
            assert per_side * float(solid.get("deltaphi")) <= 360
        else:
            dx, dy = float(solid.get("x")) / 2, float(solid.get("y")) / 2
            shapes = []
            for x, y, _, angle in places:
                c, s = math.cos(math.radians(-angle)), math.sin(math.radians(-angle))
                shapes.append(
                    [
                        (x + c * u - s * v, y + s * u + c * v)
                        for u, v in ((-dx, -dy), (dx, -dy), (dx, dy), (-dx, dy))
                    ]
                )
            assert min(itertools.starmap(gap, itertools.combinations(shapes, 2))) > 0.5
            # The side towards the beam is nearer than its corners.
            corners = [math.hypot(x, y) for x, y in shapes[0]]
            radii = [math.hypot(*places[0][:2]) - math.hypot(dx, dy), max(corners)]
            if dy > 100:  # a chamber that faces the beam
                radii[0] = math.hypot(*places[0][:2]) - dx
        for z in {abs(z) for _, _, z, _ in places}:
            regions.append((name, *radii, max(z - half, 0), z + half))
    for one, two in itertools.combinations(regions, 2):
        apart = [max(one[i], two[i]) - min(one[i + 1], two[i + 1]) for i in (1, 3)]
        assert max(apart) > 1, (one, two)


@pytest.mark.skipif(
    not PICTURES.exists(), reason="the screenshots are not part of an sdist"
)
def test_every_picture_is_used_in_both_themes_and_exists():
    texts = [ROOT / "README.md", ROOT / "docs" / "user-guide.md"]
    text = "".join(path.read_text("utf-8") for path in texts)
    used = set(re.findall(r"assets/screenshots/([\w-]+\.png)", text))
    assert used == {path.name for path in PICTURES.glob("*.png")}
    names = {name.rsplit("-", 1)[0] for name in used}
    assert used == {
        f"{name}-{theme}.png" for name in names for theme in ("dark", "light")
    }
