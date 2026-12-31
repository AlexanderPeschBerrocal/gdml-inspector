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


def reported(identifier, count=1):
    return ("invalid-scale", "error", identifier, count)


def messages(path):
    return [d["message"] for d in scene_builder(path).build()["meta"]["diagnostics"]]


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
    given = ", ".join(f"{float(v):.12g}" for v in components)
    assert problems(meta) == [reported(f"world/placed:{given}")]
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
    assert problems(meta) == [reported("world/placed:2, 1, 1")]
    assert "(2, 1, 1)" in meta["diagnostics"][0]["message"]


def with_unit(unit, x=-1, y=1, z=1):
    return f'<scale x="{x}" y="{y}" z="{z}" unit="{unit}"/>'


@pytest.mark.parametrize(
    ("placed", "bounds", "given"),
    [
        (with_unit("cm"), FLIPPED_X, "-10, 10, 10"),
        (with_unit("deg"), FLIPPED_X, "-0.0174532925199, 0.0174532925199, "),
        (with_unit("g/cm3"), FLIPPED_X, "-6.24150907446e+18, 6.24150907446e+18, "),
        (with_unit("cm", 1), PLAIN, "10, 10, 10"),
        # A missing component is 1 before the unit is applied.
        ('<scale x="1" unit="cm"/>', PLAIN, "10, 10, 10"),
    ],
)
def test_the_unit_of_a_scale_is_applied(nested, placed, bounds, given):
    meta = scene_builder(nested(placed)).build()["meta"]
    assert meta["bbox"] == pytest.approx(bounds)
    (found,) = meta["diagnostics"]
    assert (found["code"], found["severity"]) == ("invalid-scale", "error")
    assert f"has the scale ({given}" in found["message"]
    unit = placed.split('"')[-2]
    assert found["message"].endswith(
        f" Geant4 multiplies the components by the unit {unit!r}; remove the unit."
    )
    assert ("cannot load this file" in found["message"]) is (bounds is FLIPPED_X)


@pytest.mark.parametrize(
    "placed",
    [
        # Geant4 takes a unit of any kind. These have the value 1.
        *(with_unit(unit) for unit in ("mm", "rad", "ns", "kelvin")),
        with_unit("cm", -0.1, 0.1, 0.1),
        # It ignores the unit of a reference.
        '<scaleref ref="flip" unit="cm"/>',
    ],
)
def test_a_reflection_with_a_unit_is_not_reported(nested, placed):
    define = '<scale name="flip" x="-1"/>'
    meta = scene_builder(nested(placed, define=define)).build()["meta"]
    assert meta["bbox"] == pytest.approx(FLIPPED_X)
    assert meta["diagnostics"] == []


@pytest.mark.parametrize("unit", ["cm", "nonsense"])
def test_the_unit_of_a_named_scale_is_ignored(nested, unit):
    define = f'<scale name="flip" x="-1" unit="{unit}"/>'
    meta = scene_builder(nested('<scaleref ref="flip"/>', define=define)).build()[
        "meta"
    ]
    assert meta["bbox"] == pytest.approx(FLIPPED_X)
    assert meta["diagnostics"] == []


def test_an_unknown_unit_of_a_scale_is_an_error(nested):
    # Geant4 cannot load this file.
    meta = scene_builder(nested(with_unit("micron"))).build()["meta"]
    assert meta["bbox"] == pytest.approx(FLIPPED_X)
    (found,) = meta["diagnostics"]
    assert (found["code"], found["severity"]) == ("unknown-unit", "error")
    assert "unit='micron' on <scale>; assuming a factor of 1." in found["message"]


def test_a_scale_inside_a_reflected_volume(nested):
    meta = scene_builder(nested(scale(-1), inner=scale(2))).build()["meta"]
    assert meta["bbox"] == pytest.approx(FLIPPED_X)
    assert problems(meta) == [reported("group/child:2, 1, 1")]


@pytest.mark.parametrize(
    ("options", "bounds"),
    [
        # Placed in a volume: Geant4 stretches the positions in the assembly.
        ({"placed": "asm", "scale": scale(2)}, [19, 21, -3, 21, 25, 3]),
        ({"placed": "asm", "scale": scale(-1, -1, 2)}, [4, 15, -3, 6, 19, 3]),
        ({"scale": scale(2)}, [21, 21, -3, 23, 25, 3]),
        ({"placed": "asm", "scale": with_unit("cm", 1)}, [59, 48, -3, 61, 52, 3]),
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
        reported("file1::group/child:1, 1, 3"),
        reported("world/placed:2, 1, 1"),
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
    assert problems(meta) == [reported("unused/leaf:-2, 1, 1")]


VOLUME = "Geant4 never resizes a volume; using ({}). To resize it, change its solid."
ZERO = " 0 is taken as 1; in Geant4 it gives an invalid rotation."
KEPT = (
    "The parts of this assembly are neither resized nor moved apart; using ({}) "
    "for the assembly as a whole."
)
MOVED = (
    "The parts of this assembly are not resized, but their positions are "
    "multiplied by ({1}); using ({0}) for the assembly as a whole."
)


@pytest.mark.parametrize(
    ("options", "place", "given", "effect"),
    [
        (
            {"inner": scale(-2)},
            "'child' in 'asm'",
            "-2, 1, 1",
            VOLUME.format("-1, 1, 1"),
        ),
        ({"middle": scale(2)}, "'mid' in 'outer'", "2, 1, 1", KEPT.format("1, 1, 1")),
        (
            {"scale": scale(2)},
            "'placed' in 'world'",
            "2, 1, 1",
            MOVED.format("1, 1, 1", "2, 1, 1"),
        ),
        (
            {"scale": scale(-0.5, 1, 3)},
            "'placed' in 'world'",
            "-0.5, 1, 3",
            MOVED.format("-1, 1, 1", "0.5, 1, 3")
            + " Geant4 may not be able to load this file.",
        ),
        # Nothing moves for a 0, which is drawn as 1.
        (
            {"scale": scale(0)},
            "'placed' in 'world'",
            "0, 1, 1",
            KEPT.format("1, 1, 1") + ZERO,
        ),
        (
            {"scale": scale(0, 2)},
            "'placed' in 'world'",
            "0, 2, 1",
            MOVED.format("1, 1, 1", "1, 2, 1") + ZERO,
        ),
        (
            {"inner": scale(1, -1, 0)},
            "'child' in 'asm'",
            "1, -1, 0",
            VOLUME.format("1, -1, 1") + ZERO,
        ),
    ],
)
def test_the_message_says_what_is_drawn(assemblies, options, place, given, effect):
    assert messages(assemblies(**options)) == [
        f"Placement {place} has the scale ({given}), but Geant4 only supports "
        f"1 and -1. {effect}"
    ]


@pytest.mark.parametrize(
    ("components", "loads"),
    [
        ((2, 1, 1), True),
        ((-1, -2, 1), True),
        ((-2, 1, 1), False),
        ((-2, -2, -2), False),
        ((-1.0000001, 1, 1), False),
        ((-2, 0, 1), True),
    ],
)
def test_the_message_says_when_geant4_cannot_load_a_volume(nested, components, loads):
    (message,) = messages(nested(scale(*components)))
    assert message.endswith(" Geant4 cannot load this file.") is not loads


@pytest.mark.parametrize(
    ("options", "loads"),
    [
        ({"scale": scale(2)}, True),
        ({"scale": scale(-2)}, False),
        # Reflections of the parts and of assemblies in between count too.
        ({"scale": scale(2), "inner": scale(-1)}, False),
        ({"scale": scale(2), "middle": scale(-1)}, False),
        ({"scale": scale(-2), "inner": scale(-1)}, True),
        ({"scale": scale(2), "middle": scale(-1), "inner": scale(-1)}, True),
        # An invalid rotation instead.
        ({"scale": scale(-2, 0)}, True),
        ({"scale": scale(-2), "inner": '<scale x="0"/>'}, True),
        # In an assembly, only the signs count.
        ({"middle": scale(-2)}, True),
        ({"inner": scale(-2)}, True),
    ],
)
def test_the_message_says_when_geant4_may_not_load_an_assembly(
    assemblies, options, loads
):
    found = messages(assemblies(**options))
    assert not any("cannot load" in text for text in found)
    warned = [t for t in found if "Geant4 may not be able to load this file." in t]
    assert len(warned) == (0 if loads else 1)


def test_the_message_for_an_assembly_of_an_external_file(assemblies, write_gdml):
    # Geant4 cannot load this file at all: a volname must be a volume (#242).
    part = assemblies()
    path = write_gdml(
        solids="",
        structure=f"""
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><file name="{part.name}" volname="asm"/>{scale(2)}</physvol>
</volume>""",
    )
    assert scene_builder(path).build()["meta"]["bbox"][0] == pytest.approx(9)
    (message,) = messages(path)
    assert message.endswith(MOVED.format("1, 1, 1", "2, 1, 1"))


def test_unnamed_placements_with_different_scales_are_all_reported(write_gdml):
    placements = "".join(
        f'<physvol><volumeref ref="leaf"/>{s}</physvol>'
        for s in (scale(2), scale(-3), scale(2))
    )
    path = write_gdml(
        solids=_SOLIDS,
        structure=f"""{_LEAF}
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  {placements}
</volume>""",
    )
    assert problems(scene_builder(path).build()["meta"]) == [
        reported("world/leaf:-3, 1, 1"),
        reported("world/leaf:2, 1, 1", 2),
    ]


def test_strict_fails(nested, tmp_path):
    out = str(tmp_path / "out.html")
    assert cli.main([str(nested(scale(-1))), "--out", out, "--strict"]) == 0
    assert cli.main([str(nested(scale(2))), "--out", out, "--strict"]) != 0
    assert cli.main([str(nested(with_unit("cm"))), "--out", out, "--strict"]) != 0
