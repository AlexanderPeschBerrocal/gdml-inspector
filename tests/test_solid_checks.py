"""Solids that Geant4 cannot load, and unusual ones that it can.

Every case was loaded with Geant4 11.4.0, which aborts on the first group and
reads the second one.
"""

import math

import pytest

from gdml_inspector import cli
from gdml_inspector.geometry import has_volume, mesh_box
from gdml_inspector.pyg4ometry_backend import Pyg4ometrySceneBuilder

from .helpers import (
    DEFAULT_OPTIONS,
    api_geometry,
    gltf_document,
    lazy_builder,
    scene_builder,
)

FULL = 'startphi="0" deltaphi="360" aunit="deg"'
TRAP = 'name="shape" z="10" y1="2" y2="2" x1="2" x2="4" x3="2"'
DEFINE = """<position name="v0" x="0" y="0" z="0"/>
<position name="v1" x="1" y="0" z="0"/><position name="v2" x="0" y="1" z="0"/>
<position name="flat" x="1" y="1" z="0"/><position name="top" x="0" y="0" z="1"/>
<position name="almost" x="0" y="0" z="5e-9"/>"""


def planes(kind, *values, attributes=FULL):
    body = "".join(f'<zplane z="{z}" rmin="{a}" rmax="{b}"/>' for z, a, b in values)
    return f'<{kind} name="shape" {attributes}>{body}</{kind}>'


def xtru(corners, zs=(0, 5)):
    body = "".join(f'<twoDimVertex x="{x}" y="{y}"/>' for x, y in corners)
    body += "".join(
        f'<section zOrder="{i}" zPosition="{z}" xOffset="0" yOffset="0" '
        'scalingFactor="1"/>'
        for i, z in enumerate(zs)
    )
    return f'<xtru name="shape">{body}</xtru>'


def tet(last):
    return (
        f'<tet name="shape" vertex1="v0" vertex2="v1" vertex3="v2" vertex4="{last}"/>'
    )


def cut_tube(attributes, z=10):
    return f'<cutTube name="shape" rmax="5" z="{z}" {FULL} {attributes}/>'


def full_cut_tube(high):
    """A full turn from 6 degrees whose cuts almost touch at the wall."""
    return (
        '<cutTube name="shape" rmax="10" z="9.97" startphi="6" deltaphi="360" '
        f'aunit="deg" lowZ="-1" {high} highZ="1"/>'
    )


SQUARE = [(0, 0), (4, 0), (4, 4), (0, 4)]

REJECTED = {
    # For a full turn Geant4 looks at 0, 12, 24, ... degrees whatever startphi is.
    "cutTube-crossing-at-0": (full_cut_tube('highX="-1"'), "the two cuts cross"),
    "box-negative": ('<box name="shape" x="-2" y="4" z="6"/>', "x is -2 mm"),
    "box-zero": ('<box name="shape" x="0" y="4" z="6"/>', "x is 0 mm"),
    "box-missing": ('<box name="shape" y="4" z="6"/>', "x is missing"),
    "box-thin": (
        '<box name="shape" x="3.9e-9" y="4" z="6"/>',
        "x is 3.9e-09 mm, but must be at least 4e-09 mm",
    ),
    "tube-rmin-above-rmax": (
        f'<tube name="shape" rmin="8" rmax="5" z="10" {FULL}/>',
        "rmin (8 mm) must be smaller than rmax (5 mm)",
    ),
    "tube-rmin-is-rmax": (
        f'<tube name="shape" rmin="5" rmax="5" z="10" {FULL}/>',
        "rmin (5 mm) must be smaller",
    ),
    "tube-rmin-negative": (
        f'<tube name="shape" rmin="-1" rmax="5" z="10" {FULL}/>',
        "rmin is -1 mm",
    ),
    "tube-no-z": (f'<tube name="shape" rmax="5" {FULL}/>', "z is missing"),
    "tube-no-deltaphi": (
        '<tube name="shape" rmax="5" z="10"/>',
        "deltaphi is missing",
    ),
    "cone-negative-z": (
        f'<cone name="shape" rmax1="5" rmax2="2" z="-1" {FULL}/>',
        "z is -1 mm",
    ),
    "cone-radii": (
        f'<cone name="shape" rmin1="5" rmax1="5" rmin2="-1" rmax2="2" z="1" {FULL}/>',
        "rmin2 is -1 mm",
    ),
    "cone-no-deltaphi": (
        '<cone name="shape" rmax1="5" rmax2="2" z="1"/>',
        "deltaphi is missing",
    ),
    "sphere-no-deltatheta": (
        f'<sphere name="shape" rmax="5" {FULL}/>',
        "deltatheta is missing",
    ),
    "sphere-negative-starttheta": (
        f'<sphere name="shape" rmax="5" starttheta="-10" deltatheta="50" {FULL}/>',
        "starttheta is -10 degrees",
    ),
    "sphere-negative-deltatheta": (
        f'<sphere name="shape" rmax="5" starttheta="90" deltatheta="-30" {FULL}/>',
        "deltatheta is -30 degrees",
    ),
    "orb": ('<orb name="shape"/>', "r is missing"),
    "torus-rtor": (
        f'<torus name="shape" rmax="5" rtor="4" {FULL}/>',
        "rtor (4 mm) must be larger than rmax (5 mm)",
    ),
    "torus-touching": (
        f'<torus name="shape" rmax="5" rtor="5" {FULL}/>',
        "rtor (5 mm) must be larger than rmax (5 mm) by at least 1e-06 mm",
    ),
    "torus-almost-touching": (
        f'<torus name="shape" rmax="5" rtor="5.0000005" {FULL}/>',
        "rtor (5.0000005 mm) must be larger than rmax (5 mm) by at least 1e-06 mm",
    ),
    "tube-radii-differ-in-the-last-digit": (
        f'<tube name="shape" rmin="5.000000000000001" rmax="5" z="1" {FULL}/>',
        "rmin (5.000000000000001 mm) must be smaller than rmax (5.0 mm)",
    ),
    "trap-almost-planar": (
        '<trap name="shape" z="10" y1="2" y2="2" x1="2" x2="4" x3="2" x4="4.00001"/>',
        "but at most 1e-06 mm are allowed",
    ),
    "polycone-radii": (
        planes("polycone", (0, 3, 2), (5, 1, 4)),
        "rmin (3 mm) is larger than rmax (2 mm) in zplane 1",
    ),
    "polycone-negative": (planes("polycone", (0, -1, 2), (5, 1, 4)), "zplane 1"),
    "polycone-one-plane": (planes("polycone", (0, 0, 2)), "two zplanes"),
    "polycone-gap": (
        planes("polycone", (0, 0, 2), (5, 0, 2), (5, 3, 4), (6, 3, 4)),
        "zplanes 2 and 3",
    ),
    "polycone-flat": (planes("polycone", (5, 0, 2), (5, 0, 3)), "no area"),
    "polycone-crossing": (
        planes("polycone", (0, 1, 3), (5, 1, 3), (2, 2, 6)),
        "crosses itself",
    ),
    "polyhedra-no-numsides": (
        planes("polyhedra", (0, 0, 2), (5, 0, 2)),
        "numsides is missing",
    ),
    "polyhedra-numsides": (
        planes("polyhedra", (0, 0, 2), (5, 0, 2), attributes=f'numsides="4.5" {FULL}'),
        "numsides is 4.5",
    ),
    "trd": ('<trd name="shape" x1="0" x2="0" y1="2" y2="2" z="5"/>', "x1 and x2"),
    "trd-negative": (
        '<trd name="shape" x1="-1" x2="3" y1="2" y2="2" z="5"/>',
        "x1 is -1 mm",
    ),
    "trap-zero": (f'<trap {TRAP} x4="0"/>', "x4 is 0 mm"),
    "trap-not-planar": (f'<trap {TRAP} x4="6"/>', "off the plane of a side face"),
    "para": ('<para name="shape" x="2" y="0" z="1"/>', "y is 0 mm"),
    "ellipsoid": ('<ellipsoid name="shape" ax="3" by="4"/>', "cz is missing"),
    "ellipsoid-cuts": (
        '<ellipsoid name="shape" ax="3" by="4" cz="5" zcut1="2" zcut2="1"/>',
        "nothing is left",
    ),
    "eltube": ('<eltube name="shape" dx="3" dy="0" dz="5"/>', "dy is 0 mm"),
    "cutTube-low": (
        cut_tube('lowX="0" lowY="0" lowZ="1" highX="0" highY="0" highZ="1"'),
        "lowZ is 1",
    ),
    "cutTube-no-lowZ": (
        cut_tube('lowX="0.5" highX="0" highY="0" highZ="1"'),
        "lowZ is 0",
    ),
    "cutTube-crossing": (
        cut_tube('lowX="-0.7" lowZ="-0.7" highX="-0.7" highZ="0.7"', z=5),
        "the two cuts cross",
    ),
    "tet": (tet("flat"), "in one plane"),
    "xtru-sections": (xtru([*SQUARE, (-1, 2)], (5, 0)), "increasing z"),
    "xtru-line": (xtru([(0, 0), (1, 1), (2, 2)]), "on one line"),
    "xtru-two-corners": (xtru([(0, 0), (1, 1)]), "three twoDimVertex"),
    "xtru-four-concave": (xtru([(0, 0), (4, 0), (1, 1), (0, 4)]), "concave"),
}

ACCEPTED = {
    "box-thin": '<box name="shape" x="4.1e-9" y="4" z="6"/>',
    "tube-thin": f'<tube name="shape" rmin="999.999" rmax="1000" z="1" {FULL}/>',
    "cone-tip": f'<cone name="shape" rmax1="5" z="10" {FULL}/>',
    "cone-shell-tip": (
        f'<cone name="shape" rmin1="1" rmax1="5" rmin2="3" rmax2="3" z="10" {FULL}/>'
    ),
    "cone-crossing": (
        f'<cone name="shape" rmin1="0" rmax1="5" rmin2="5" rmax2="0" z="10" {FULL}/>'
    ),
    "polycone-nm": planes(
        "polycone",
        (0, 125, 225),
        (25, 250, 250),
        (75, 50, 225),
        (150, 175, 175),
        attributes=f'lunit="nm" {FULL}',
    ),
    "sphere-clipped": (
        f'<sphere name="shape" rmax="5" starttheta="90" deltatheta="180" {FULL}/>'
    ),
    "torus": f'<torus name="shape" rmax="5" rtor="5.001" {FULL}/>',
    "polycone-tip": planes("polycone", (0, 0, 0), (5, 0, 4)),
    "polycone-pinched": planes("polycone", (0, 1, 3), (5, 2, 2), (10, 1, 3)),
    "polycone-touching-step": planes(
        "polycone", (0, 1, 2), (5, 1, 2), (5, 2, 4), (9, 2, 4)
    ),
    "polycone-descending": planes("polycone", (9, 1, 2), (5, 1, 2), (0, 0, 4)),
    "polycone-no-deltaphi": planes("polycone", (0, 1, 2), (5, 1, 2), attributes=""),
    "polyhedra": planes(
        "polyhedra", (0, 1, 2), (5, 1, 2), attributes=f'numsides="3" {FULL}'
    ),
    "trd-wedge": '<trd name="shape" x1="0" x2="3" y1="2" y2="0" z="5"/>',
    "trap": f'<trap {TRAP} x4="4" alpha1="10" alpha2="10" aunit="deg"/>',
    "cutTube-no-normals": cut_tube(""),
    "cutTube-crossing-between-the-points": full_cut_tube(
        'highX="-0.994522" highY="-0.104528"'
    ),
    "cutTube-touching": cut_tube('lowZ="-1" highX="-1" highZ="1"'),
    "ellipsoid-half": '<ellipsoid name="shape" ax="3" by="4" cz="5" zcut2="9"/>',
    "tet-flat": tet("almost"),
    "xtru-concave": xtru([(0, 0), (4, 0), (4, 4), (2, 1), (0, 4)]),
}


@pytest.fixture
def build(single_volume):
    def build(solid):
        builder = scene_builder(single_volume(solid, define=DEFINE))
        return builder, builder.build()["meta"]

    return build


@pytest.mark.parametrize("solid, text", REJECTED.values(), ids=REJECTED)
def test_a_solid_geant4_rejects_is_an_error_and_not_drawn(build, solid, text):
    _, meta = build(solid)
    (diagnostic,) = meta["diagnostics"]
    assert (diagnostic["code"], diagnostic["severity"]) == ("invalid-solid", "error")
    assert diagnostic["identifier"] == "shape"
    assert text in diagnostic["message"]
    assert meta["objects"] == 0
    placements = meta["completeness"]["placements"]
    assert (placements["represented"], placements["notMeshed"]) == (0, 1)
    assert not meta["completeness"]["complete"]


@pytest.mark.parametrize("solid", ACCEPTED.values(), ids=ACCEPTED)
def test_an_unusual_solid_geant4_loads_is_drawn(build, solid):
    _, meta = build(solid)
    assert [d for d in meta["diagnostics"] if d["severity"] == "error"] == []
    assert meta["completeness"]["placements"]["represented"] == 1


@pytest.mark.parametrize(
    "solid",
    [
        # Geant4 loads these, but they contain nothing.
        f'<cone name="shape" rmax1="5" rmax2="2" z="0" {FULL}/>',
        f'<cone name="shape" rmin1="5" rmax1="5" rmin2="2" rmax2="2" z="9" {FULL}/>',
        '<tessellated name="shape"><triangular vertex1="v0" vertex2="v1" '
        'vertex3="v2"/><triangular vertex1="v1" vertex2="flat" vertex3="v2"/>'
        "</tessellated>",
        # One side over a full turn: all triangles are lines except for rounding.
        '<polyhedra name="shape" aunit="mrad" lunit="m" startphi="-523.5987755982989" '
        'numsides="1"><zplane z="75" rmin="75" rmax="75"/>'
        '<zplane z="177.5" rmin="0" rmax="182.5"/></polyhedra>',
        # An unknown length counts as 0.
        '<box name="shape" x="unknown_name" y="4" z="6"/>',
    ],
)
def test_a_mesh_without_volume_is_not_represented(build, solid):
    _, meta = build(solid)
    errors = [d for d in meta["diagnostics"] if d["severity"] == "error"]
    assert [d["code"] for d in errors] == ["invalid-solid"]
    assert "no volume" in errors[0]["message"]
    assert meta["completeness"]["placements"]["notMeshed"] == 1


@pytest.mark.parametrize("attribute", ['lunit="cm"', 'unit="cm"', 'lunit="unknown"'])
def test_ignored_zplane_unit_warns_without_rejecting_the_solid(build, attribute):
    # Applying cm to the first plane would put both at z=10 with disjoint radii.
    _, meta = build(
        f'<polycone name="shape" {FULL}>'
        f'<zplane z="1" rmin="1" rmax="2" {attribute}/>'
        '<zplane z="10" rmin="1" rmax="2"/></polycone>'
    )
    (diagnostic,) = meta["diagnostics"]
    assert (diagnostic["code"], diagnostic["severity"]) == ("ignored-unit", "warning")
    assert "Geant4" in diagnostic["message"]
    assert "zplane" in diagnostic["message"]
    assert meta["objects"] == 1


def test_an_unevaluable_number_is_not_called_missing(build):
    # Without deltaphi, Geant4 rejects the tube; here the file has one.
    _, meta = build('<tube name="shape" rmax="5" z="10" deltaphi="unknown_name"/>')
    assert [d["code"] for d in meta["diagnostics"]] == ["unevaluable-expression"]
    assert meta["objects"] == 1


def test_a_tet_with_an_unevaluable_vertex_is_not_checked(single_volume):
    # The default value 0 would put the four vertices in one plane.
    path = single_volume(
        tet("top"),
        define=DEFINE.replace('name="v2" x="0" y="1"', 'name="v2" y="unknown_name"'),
    )
    builder = scene_builder(path)
    messages = [d["message"] for d in builder.build()["meta"]["diagnostics"]]
    assert builder.rejected_solids == {}
    assert not any("Geant4 cannot load" in message for message in messages)


def moved(triangles, *offset):
    return [
        tuple(tuple(v + o for v, o in zip(p, offset, strict=True)) for p in t)
        for t in triangles
    ]


def turns(triangles):
    """The same triangles, starting at each of their corners."""
    return [[t[i:] + t[:i] for t in triangles] for i in range(3)]


@pytest.mark.parametrize("offset", [(0, 0, 0), (1000.1, 1000.1, 700.3), (0, -1e6, 3)])
def test_volume_does_not_depend_on_vertex_order_or_position(offset):
    ring = [(3 * math.cos(i), 3 * math.sin(i), 0.0) for i in range(6)]
    pyramid = [((0.0, 0.0, 5.0), ring[i], ring[i + 1]) for i in range(5)]
    points = [
        [(offset[0] + 1.1 * i, offset[1] + 1.3 * j) for j in range(9)] for i in range(9)
    ]
    grid = [[(x, y, 0.3 * x + 0.7 * y) for x, y in row] for row in points]
    sheet = []
    for i in range(8):
        for j in range(8):
            a, b, c, d = grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]
            sheet += [(a, b, c), (a, c, d)]
    for triangles in turns(moved(pyramid, *offset)):
        assert has_volume(triangles)
        assert has_volume(triangles[::-1])
    for triangles in turns(sheet):
        assert not has_volume(triangles)
        assert not has_volume(triangles[::-1])


@pytest.mark.parametrize(
    "x, y, z, offset",
    [
        (1e-3, 1e3, 1e3, 0),
        (1e-3, 1e3, 1e3, 1e6),
        (1e-3, 1e-3, 1e6, 0),
        (4e-9, 1e4, 1e4, 0),
    ],
)
def test_a_thin_solid_has_volume(x, y, z, offset):
    for angle in 0, 0.7:
        c, s = math.cos(angle), math.sin(angle)
        box = [
            tuple((c * p - s * q, s * p + c * q, r) for p, q, r in t)
            for t in mesh_box({"x": str(x), "y": str(y), "z": str(z)})
        ]
        for triangles in turns(moved(box, offset, offset, offset)):
            assert has_volume(triangles)


def test_an_open_or_badly_wound_mesh_may_have_volume():
    a, b, c, d = (0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)
    triangles = [(a, b, c), (b, c, d)]
    assert has_volume(triangles)
    assert has_volume([*triangles, *((p, r, q) for p, q, r in triangles)])
    far = [tuple(tuple(v + 1e6 for v in p) for p in t) for t in triangles[:1]]
    assert not has_volume(far)
    assert not has_volume([])


def test_the_message_for_a_valid_solid_too_small_to_draw(build):
    _, meta = build('<box name="shape" lunit="nm" x="50" y="50" z="50"/>')
    (message,) = (d["message"] for d in meta["diagnostics"] if d["severity"] == "error")
    assert "too small" in message
    assert "Geant4" not in message


BAD_BOX = '<box name="bad" x="-2" y="4" z="6"/>'


def test_solids_of_undrawn_volumes_and_unused_solids_are_checked(write_gdml, tmp_path):
    path = write_gdml(
        solids=f'{BAD_BOX}<orb name="unused"/><box name="good" x="1" y="1" z="1"/>',
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="good"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="bad"/>
  <physvol><volumeref ref="leaf"/></physvol></volume>""",
    )
    meta = scene_builder(path).build()["meta"]
    assert [d["identifier"] for d in meta["diagnostics"]] == ["bad", "unused"]
    assert meta["objects"] == 1
    out = tmp_path / "out.html"
    for mode in [], ["--lazy"]:
        args = [*mode, str(path), "--validate-only", "--strict", "--out", str(out)]
        assert cli.main(args) == 5


@pytest.mark.parametrize("first, second", [("1", "-2"), ("-2", "1")])
def test_an_invalid_second_definition_is_reported(build, first, second):
    _, meta = build(
        f'<box name="shape" x="{first}" y="4" z="6"/>'
        f'<box name="shape" x="{second}" y="4" z="6"/>'
    )
    (message,) = (d["message"] for d in meta["diagnostics"] if d["severity"] == "error")
    assert "x is -2 mm" in message
    assert ("not used" in message) == (second == "-2")
    drawn = 1 if first == "1" else 0
    assert meta["completeness"]["placements"]["represented"] == drawn


@pytest.mark.parametrize(
    "kind, first, second, status",
    [
        ("union", "bad", "good", "approximated"),
        ("subtraction", "good", "bad", "approximated"),
        ("subtraction", "bad", "good", "notMeshed"),
        ("intersection", "bad", "good", "notMeshed"),
    ],
)
def test_a_boolean_of_an_invalid_solid(build, kind, first, second, status):
    _, meta = build(
        f'{BAD_BOX}<box name="good" x="1" y="1" z="1"/>'
        f'<{kind} name="shape"><first ref="{first}"/><second ref="{second}"/></{kind}>'
    )
    assert [(d["code"], d["identifier"]) for d in meta["diagnostics"]] == [
        ("boolean-approximated", "shape"),
        ("invalid-solid", "bad"),
    ]
    placements = meta["completeness"]["placements"]
    assert (placements[status], placements["represented"]) == (1, 0)


def test_touching_operands_have_an_empty_intersection(build):
    _, meta = build(
        '<box name="a" x="2" y="2" z="2"/><intersection name="shape">'
        '<first ref="a"/><second ref="a"/><position x="2"/></intersection>'
    )
    assert [d["code"] for d in meta["diagnostics"]] == ["boolean-empty"]
    assert meta["completeness"]["placements"]["notMeshed"] == 1


def test_every_export_leaves_an_invalid_solid_out(single_volume):
    path = single_volume(REJECTED["box-negative"][0])
    lazy = lazy_builder(path)
    lazy.build_chunks()
    assert lazy.total_objects == 0
    assert lazy.completeness() == scene_builder(path).build()["meta"]["completeness"]
    document, _, gltf = gltf_document(path)
    assert not document.get("meshes")
    assert gltf.completeness() == lazy.completeness()
    for builder in lazy, gltf:
        (diagnostic,) = builder.scene.diagnostics.values()
        assert (diagnostic.code, diagnostic.severity) == ("invalid-solid", "error")
    assert api_geometry(path).placements == ()


@pytest.mark.parametrize("bad", ["mother", "slice"])
def test_copies_of_an_invalid_solid_are_not_made(write_gdml, bad):
    sizes = {name: 'deltaphi="6.3"' for name in ("mother", "slice")} | {bad: ""}
    path = write_gdml(
        solids="".join(
            f'<tube name="{name}" rmax="10" z="8" {angle}/>'
            for name, angle in sizes.items()
        ),
        structure="""<volume name="layer"><solidref ref="slice"/></volume>
<volume name="world"><solidref ref="mother"/><divisionvol axis="kRho" number="4">
<volumeref ref="layer"/></divisionvol></volume>""",
    )
    meta = scene_builder(path).build()["meta"]
    found = {d["code"]: d["message"] for d in meta["diagnostics"]}
    assert f"solid '{bad}' is invalid" in found["unsupported-daughter"]
    assert "deltaphi is missing" in found["invalid-solid"]
    assert meta["completeness"]["placements"]["represented"] == 0


def test_a_paramvol_does_not_need_the_solid_of_its_mother(write_gdml):
    entries = "".join(
        f'<parameters number="{i}"><position name="p{i}" x="{10 * i}" unit="mm"/>'
        '<box_dimensions x="2" y="2" z="2" lunit="mm"/></parameters>'
        for i in (1, 2)
    )
    path = write_gdml(
        solids='<box name="cell" x="2" y="2" z="2"/>' + BAD_BOX,
        structure=f"""<volume name="leaf"><solidref ref="cell"/></volume>
<volume name="world"><solidref ref="bad"/><paramvol ncopies="2">
<volumeref ref="leaf"/><parameterised_position_size>{entries}
</parameterised_position_size></paramvol></volume>""",
    )
    meta = scene_builder(path).build()["meta"]
    assert [d["code"] for d in meta["diagnostics"]] == ["invalid-solid"]
    assert meta["completeness"]["placements"]["represented"] == 2


def test_an_invalid_solid_in_an_external_file(write_gdml):
    part = write_gdml(
        solids=BAD_BOX,
        structure='<volume name="part"><solidref ref="bad"/></volume>',
        world="part",
    )
    path = write_gdml(
        solids="",
        structure='<volume name="world"><solidref ref="world_box"/><physvol>'
        f'<file name="{part.name}"/></physvol></volume>',
    )
    meta = scene_builder(path).build()["meta"]
    assert [d["code"] for d in meta["diagnostics"]].count("invalid-solid") == 1
    assert meta["completeness"]["placements"]["notMeshed"] == 1


class _Solid:
    def __init__(self, triangles):
        self.triangles = triangles

    def mesh(self):
        points = [p for t in self.triangles for p in t]
        faces = [[i, i + 1, i + 2] for i in range(0, len(points), 3)]
        return type("Mesh", (), {"toVerticesAndPolygons": lambda _: (points, faces)})()


def _pyg4ometry_builder(path, meshes):
    """The optional backend with the given meshes in place of pyg4ometry's."""
    builder = Pyg4ometrySceneBuilder(path, **DEFAULT_OPTIONS)
    super(Pyg4ometrySceneBuilder, builder).parse()
    builder.pyg4ometry_solids = {name: _Solid(t) for name, t in meshes.items()}
    return builder


def test_pyg4ometry_meshes_of_invalid_solids_are_not_used(single_volume):
    path = single_volume(
        f'{BAD_BOX}<box name="good" x="1" y="1" z="1"/><union name="shape">'
        '<first ref="good"/><second ref="bad"/></union>'
    )
    cube = scene_builder(single_volume())
    cube.parse()
    triangles, _ = cube.solid_mesh("shape")
    builder = _pyg4ometry_builder(
        path, dict.fromkeys(("good", "bad", "shape"), triangles)
    )
    assert builder.solid_mesh("bad")[0] == []
    assert builder.solid_mesh("good")[0] == triangles
    assert len(builder.solid_mesh("shape")[0]) == len(triangles)
    assert builder.solid_fidelity["shape"] == "approximated"
    codes = {d.code for d in builder.scene.diagnostics.values()}
    assert codes == {"invalid-solid", "boolean-approximated"}


def test_pyg4ometry_placements_look_for_invalid_solids_once(single_volume, monkeypatch):
    path = single_volume(
        f'{BAD_BOX}<box name="good" x="1" y="1" z="1"/><union name="shape">'
        '<first ref="good"/><second ref="bad"/></union>'
    )
    builder = _pyg4ometry_builder(path, {})
    calls = []
    search = builder._contains_rejected_solid
    monkeypatch.setattr(
        builder,
        "_contains_rejected_solid",
        lambda ref: calls.append(ref) or search(ref),
    )
    names = ("shape", "good", "bad")
    first = [builder.solid_mesh(name) for name in names]
    found = dict(builder.scene.diagnostics)
    assert [builder.solid_mesh(name) for name in names * 3] == first * 3
    assert sorted(calls) == sorted(names)
    assert builder.scene.diagnostics == found


def test_a_flat_pyg4ometry_mesh_is_replaced(single_volume):
    flat = [((0, 0, 0), (1, 0, 0), (0, 1, 0)), ((0, 0, 0), (0, 1, 0), (1, 0, 0))]
    builder = _pyg4ometry_builder(single_volume(), {"shape": flat})
    triangles, _ = builder.solid_mesh("shape")
    assert len(triangles) == 12
    (diagnostic,) = builder.scene.diagnostics.values()
    assert "mesh without volume" in diagnostic.message


def test_a_full_turn_in_radians_reaches_theta_180(build):
    _, meta = build(
        f'<sphere name="shape" rmax="5" deltaphi="{2 * math.pi}" deltatheta="{math.pi}"/>'
    )
    assert meta["diagnostics"] == []
