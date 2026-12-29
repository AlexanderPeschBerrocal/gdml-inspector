"""Placement scales other than a reflection, compared with Geant4 11.4.0.

Geant4 keeps the size of a placed volume and uses only the signs of its scale.
The expected bounds were measured there, except where a comment says that
Geant4 cannot load or navigate the file.
"""

import pytest

from gdml_inspector import cli, geometry
from gdml_inspector.semantic import build_model

from .helpers import api_geometry, hierarchy_nodes, lazy_builder, scene_builder

PLAIN = [14, 18, -3, 16, 22, 3]
FLIPPED_X = [4, 18, -3, 6, 22, 3]
_SOLIDS = """
<box name="shape" x="2" y="4" z="6" lunit="mm"/>
<box name="envelope" x="30" y="30" z="30" lunit="mm"/>"""
_LEAF = """
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>"""


@pytest.fixture
def nested(write_gdml):
    """A box at x = 5 in a group that is placed at (10, 20, 0)."""

    def make(scale="", *, inner="", define=""):
        return write_gdml(
            solids=_SOLIDS,
            define=define,
            structure=f"""{_LEAF}
<volume name="group"><materialref ref="Galactic"/><solidref ref="envelope"/>
  <physvol name="child"><volumeref ref="leaf"/><position x="5"/>{inner}</physvol>
</volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="group"/>
    <position x="10" y="20"/>{scale}
  </physvol>
</volume>""",
        )

    return make


@pytest.fixture
def assemblies(write_gdml):
    """A box at (5, 3) in an assembly, itself at x = 1 in an outer assembly
    that is placed at (10, 20, 0)."""

    def make(scale="", *, middle="", inner="", placed="outer"):
        return write_gdml(
            solids=_SOLIDS,
            structure=f"""{_LEAF}
<assembly name="asm">
  <physvol name="child"><volumeref ref="leaf"/><position x="5" y="3"/>{inner}</physvol>
</assembly>
<assembly name="outer">
  <physvol name="mid"><volumeref ref="asm"/><position x="1"/>{middle}</physvol>
</assembly>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="{placed}"/>
    <position x="10" y="20"/>{scale}
  </physvol>
</volume>""",
        )

    return make


def scale(x=1, y=1, z=1):
    return f'<scale x="{x}" y="{y}" z="{z}"/>'


def problems(meta):
    return [
        (d["code"], d["severity"], d["identifier"], d["count"])
        for d in meta["diagnostics"]
    ]


REPORTED = [("invalid-scale", "error", "world/placed", 1)]


@pytest.mark.parametrize(
    ("components", "bounds"),
    [
        ((2, 1, 1), PLAIN),
        ((0.5, 3, 1), PLAIN),
        ((-1, -1, 2), [4, 18, -3, 6, 22, 3]),
        ((-2, -2, 1), [4, 18, -3, 6, 22, 3]),
        # Geant4 stops with "Unexpected scale in input".
        ((-2, 1, 1), FLIPPED_X),
        ((-1, 2, 1), FLIPPED_X),
        ((-1.0000001, 1, 1), FLIPPED_X),
        # Geant4 places the volume with a rotation matrix of NaN.
        ((0, 1, 1), PLAIN),
        ((-1, 0, 1), FLIPPED_X),
        ((0, 0, 0), PLAIN),
        # Geant4 cannot evaluate these.
        (("nan", "inf", 1), PLAIN),
    ],
)
def test_only_the_signs_of_a_scale_are_used(nested, components, bounds):
    meta = scene_builder(nested(scale(*components))).build()["meta"]
    assert meta["bbox"] == pytest.approx(bounds)
    assert problems(meta) == REPORTED
    assert meta["completeness"]["placements"]["represented"] == 1


@pytest.mark.parametrize(
    ("components", "bounds"),
    [
        ((1, 1, 1), PLAIN),
        ((-1, 1, 1), FLIPPED_X),
        ((-1, -1, -1), FLIPPED_X),
        # Within Geant4's tolerance of 1e-8 for reflections.
        ((-1.000000001, 1, 0.999999999), FLIPPED_X),
    ],
)
def test_reflections_are_not_reported(nested, components, bounds):
    meta = scene_builder(nested(scale(*components))).build()["meta"]
    assert meta["bbox"] == pytest.approx(bounds)
    assert meta["diagnostics"] == []


@pytest.mark.parametrize(
    ("placed", "define"),
    [
        ('<scale x="2"/>', ""),
        ('<scale x="2*two-two"/>', '<constant name="two" value="2"/>'),
        ('<scaleref ref="big"/>', '<scale name="big" x="2"/>'),
        (
            '<scaleref ref="big"/>',
            '<constant name="two" value="2"/><scale name="big" x="two" z="1"/>',
        ),
    ],
)
def test_missing_components_expressions_and_named_scales(nested, placed, define):
    meta = scene_builder(nested(placed, define=define)).build()["meta"]
    assert meta["bbox"] == pytest.approx(PLAIN)
    assert problems(meta) == REPORTED
    assert "(2, 1, 1)" in meta["diagnostics"][0]["message"]


def test_a_scale_inside_a_reflected_volume(nested):
    meta = scene_builder(nested(scale(-1), inner=scale(2))).build()["meta"]
    assert meta["bbox"] == pytest.approx(FLIPPED_X)
    assert problems(meta) == [("invalid-scale", "error", "group/child", 1)]


@pytest.mark.parametrize(
    ("options", "bounds"),
    [
        # Placed in a volume: Geant4 stretches the positions in the assembly.
        ({"placed": "asm", "scale": scale(2)}, [19, 21, -3, 21, 25, 3]),
        ({"placed": "asm", "scale": scale(-1, -1, 2)}, [4, 15, -3, 6, 19, 3]),
        ({"scale": scale(2)}, [21, 21, -3, 23, 25, 3]),
        (
            {"scale": scale(2), "middle": '<rotation z="90" unit="deg"/>'},
            [16, 14, -3, 20, 16, 3],
        ),
        (
            {"placed": "asm", "scale": scale(-2), "inner": scale(-1)},
            [-1, 21, -3, 1, 25, 3],
        ),
        # Placed in an assembly: only the signs count.
        ({"placed": "asm", "inner": scale(2)}, [14, 21, -3, 16, 25, 3]),
        ({"placed": "asm", "inner": scale(-2)}, [14, 21, -3, 16, 25, 3]),
        ({"middle": scale(2)}, [15, 21, -3, 17, 25, 3]),
        ({"middle": scale(-2)}, [5, 21, -3, 7, 25, 3]),
        # Geant4 places the box at x = 10 with a rotation matrix of NaN.
        ({"placed": "asm", "scale": scale(0)}, [14, 21, -3, 16, 25, 3]),
    ],
)
def test_scales_of_assemblies(assemblies, options, bounds):
    path = assemblies(**options)
    meta = scene_builder(path).build()["meta"]
    assert meta["bbox"] == pytest.approx(bounds)
    assert [d["code"] for d in meta["diagnostics"]] == ["invalid-scale"]
    # The comparison sees the placement that is drawn.
    (drawn,) = api_geometry(path).placements
    (compared,) = [p for p in build_model(path).placements if p.volume == "leaf"]
    assert compared.matrix == pytest.approx([v for r in drawn.matrix[:3] for v in r])


def test_local_transforms_compose_to_the_drawn_ones(assemblies):
    path = assemblies(scale(2), middle='<rotation z="30" unit="deg"/>')
    _scene, nodes = hierarchy_nodes(path)
    lazy = lazy_builder(path)
    lazy.build_chunks()
    leaf = nodes["world/placed/mid/child"]
    composed = geometry.identity()
    for name in ("world/placed", "world/placed/mid", "world/placed/mid/child"):
        local = nodes[name]["localMatrix"]
        rows = [local[0:4], local[4:8], local[8:12], [0, 0, 0, 1]]
        composed = geometry.matmul(composed, rows)
    assert leaf["globalMatrix"][:12] == pytest.approx(
        [v for row in composed[:3] for v in row]
    )
    box = scene_builder(path).build()["meta"]["bbox"]
    assert lazy.global_bbox_min + lazy.global_bbox_max == pytest.approx(box)


def test_a_scale_in_and_of_an_external_file(nested, write_gdml):
    part = nested(inner='<scaleref ref="big"/>', define='<scale name="big" z="3"/>')
    path = write_gdml(
        solids="",
        structure=f"""
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><file name="{part.name}" volname="group"/>
    <position x="10" y="20"/>{scale(2)}
  </physvol>
</volume>""",
    )
    meta = scene_builder(path).build()["meta"]
    assert meta["bbox"] == pytest.approx(PLAIN)
    assert problems(meta) == [
        ("invalid-scale", "error", "file1::group/child", 1),
        *REPORTED,
    ]


def test_a_placement_that_is_never_drawn_is_reported(write_gdml):
    # Geant4 reads every volume, also those that the world does not contain.
    path = write_gdml(
        solids=_SOLIDS,
        structure=f"""{_LEAF}
<volume name="unused"><materialref ref="G4_Si"/><solidref ref="envelope"/>
  <physvol><volumeref ref="leaf"/>{scale(-2)}</physvol>
</volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol>
</volume>""",
    )
    meta = scene_builder(path).build()["meta"]
    assert problems(meta) == [("invalid-scale", "error", "unused/leaf", 1)]


def test_strict_fails(nested, tmp_path):
    out = str(tmp_path / "out.html")
    assert cli.main([str(nested(scale(-1))), "--out", out, "--strict"]) == 0
    assert cli.main([str(nested(scale(2))), "--out", out, "--strict"]) != 0
