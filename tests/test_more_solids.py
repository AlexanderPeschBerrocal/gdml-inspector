"""Sphere, orb, ellipsoid, para, tet and tessellated solids (#104).

The reference volumes and extents come from Geant4 11.4.0: the fixture below
was read with G4GDMLParser and each solid's GetCubicVolume() and
BoundingLimits() printed. Planar solids must match exactly; curved ones are
inscribed tessellations, so their volume falls short by a known amount that
shrinks as the segment count grows.
"""

import math
import xml.etree.ElementTree as ET

import pytest

from gdml_inspector import geometry

from .helpers import bounds, scene_builder, vertices
from .test_solid_orientation import unmatched_directed_edges

DEFINE = """
<position name="v0" x="0" y="0" z="0" unit="mm"/>
<position name="v1" x="10" y="0" z="0" unit="mm"/>
<position name="v2" x="0" y="10" z="0" unit="mm"/>
<position name="v3" x="0" y="0" z="10" unit="mm"/>
<position name="c1" x="1" y="0" z="0" unit="cm"/>
<position name="c2" x="0" y="2" z="0" unit="cm"/>
<position name="c3" x="0" y="0" z="3" unit="cm"/>
<position name="q0" x="-5" y="-5" z="-5"/><position name="q1" x="5" y="-5" z="-5"/>
<position name="q2" x="5" y="5" z="-5"/><position name="q3" x="-5" y="5" z="-5"/>
<position name="q4" x="-5" y="-5" z="5"/><position name="q5" x="5" y="-5" z="5"/>
<position name="q6" x="5" y="5" z="5"/><position name="q7" x="-5" y="5" z="5"/>
<position name="d10" x="10" y="0" z="0"/><position name="d01" x="0" y="10" z="0"/>
<constant name="R" value="4"/>"""

SOLIDS = """
<orb name="Orb" r="1.5" lunit="cm"/>
<orb name="OrbExpr" r="R*2"/>
<sphere name="Sphere" rmin="2" rmax="5" startphi="0" deltaphi="360" starttheta="0" deltatheta="180" aunit="deg"/>
<sphere name="SphereSeg" rmin="2" rmax="5" startphi="30" deltaphi="90" starttheta="20" deltatheta="60" aunit="deg"/>
<sphere name="SphereCap" rmin="0" rmax="5" startphi="0" deltaphi="90" starttheta="100" deltatheta="80" aunit="deg"/>
<ellipsoid name="Ellipsoid" ax="3" by="4" cz="5"/>
<ellipsoid name="EllipsoidCut" ax="3" by="4" cz="5" zcut1="-2" zcut2="4"/>
<ellipsoid name="EllipsoidTopOnly" ax="3" by="4" cz="5" zcut1="0" zcut2="3"/>
<ellipsoid name="EllipsoidBottomOnly" ax="3" by="4" cz="5" zcut1="-3" zcut2="0"/>
<ellipsoid name="EllipsoidBeyond" ax="3" by="4" cz="5" zcut1="-9" zcut2="2" lunit="cm"/>
<para name="Para" x="4" y="6" z="8" alpha="20" theta="15" phi="30" aunit="deg"/>
<para name="ParaCm" x="4" y="6" z="8" alpha="0.2" theta="0.1" phi="1.0" lunit="cm"/>
<tet name="Tet" vertex1="v0" vertex2="v1" vertex3="v2" vertex4="v3"/>
<tet name="TetCm" vertex1="v0" vertex2="c1" vertex3="c2" vertex4="c3"/>
<tet name="TetLunit" vertex1="v0" vertex2="v1" vertex3="v2" vertex4="v3" lunit="cm"/>
<tessellated name="Cube">
  <quadrangular vertex1="q0" vertex2="q3" vertex3="q2" vertex4="q1"/>
  <quadrangular vertex1="q4" vertex2="q5" vertex3="q6" vertex4="q7"/>
  <quadrangular vertex1="q0" vertex2="q1" vertex3="q5" vertex4="q4"/>
  <quadrangular vertex1="q1" vertex2="q2" vertex3="q6" vertex4="q5"/>
  <quadrangular vertex1="q2" vertex2="q3" vertex3="q7" vertex4="q6"/>
  <quadrangular vertex1="q3" vertex2="q0" vertex3="q4" vertex4="q7"/>
</tessellated>
<tessellated name="TessRelLunit">
  <triangular vertex1="v0" vertex2="d01" vertex3="d10" type="RELATIVE" lunit="cm"/>
  <triangular vertex1="v0" vertex2="v1" vertex3="v3" lunit="cm"/>
  <triangular vertex1="v1" vertex2="v2" vertex3="v3" lunit="cm"/>
  <triangular vertex1="v0" vertex2="v3" vertex3="v2" lunit="cm"/>
</tessellated>"""

# name: (Geant4 cubic volume in mm3, [xmin, ymin, zmin, xmax, ymax, zmax] in mm)
GEANT4 = {
    "Orb": (14137.1669, [-15, -15, -15, 15, 15, 15]),
    "OrbExpr": (2144.66058, [-8, -8, -8, 8, 8, 8]),
    "Sphere": (490.088454, [-5, -5, -5, 5, 5, 5]),
    "SphereSeg": (
        46.9286921,
        [-2.46201938, 0.342020143, 0.347296355, 4.26434266, 4.92403877, 4.6984631],
    ),
    "SphereCap": (54.0846003, [0, 0, -5, 4.92403877, 4.92403877, 0]),
    "Ellipsoid": (251.327412, [-3, -4, -5, 3, 4, 5]),
    "EllipsoidCut": (190.003524, [-3, -4, -2, 3, 4, 4]),
    # One zero cut is a real cut at z = 0; only both zero means uncut.
    "EllipsoidTopOnly": (99.5256553, [-3, -4, 0, 3, 4, 3]),
    "EllipsoidBottomOnly": (99.5256553, [-3, -4, -3, 3, 4, 0]),
    "EllipsoidBeyond": (197040.691, [-30, -40, -50, 30, 40, 20]),
    "Para": (192, [-4.02011393, -3.53589838, -4, 4.02011393, 3.53589838, 4]),
    "ParaCm": (192000, [-28.2497433, -33.3771486, -40, 28.2497433, 33.3771486, 40]),
    "Tet": (166.666667, [0, 0, 0, 10, 10, 10]),
    "TetCm": (1000, [0, 0, 0, 10, 20, 30]),
    # lunit scales the referenced positions, which carry their own unit.
    "TetLunit": (166666.667, [0, 0, 0, 100, 100, 100]),
    "Cube": (1000, [-5, -5, -5, 5, 5, 5]),
    "TessRelLunit": (166666.667, [0, 0, 0, 100, 100, 100]),
}
PLANAR = {"Para", "ParaCm", "Tet", "TetCm", "TetLunit", "Cube", "TessRelLunit"}


@pytest.fixture(scope="module")
def builder(tmp_path_factory):
    volumes = "".join(
        f'<volume name="V{n}"><materialref ref="G4_Si"/><solidref ref="{n}"/></volume>'
        for n in GEANT4
    )
    placements = "".join(
        f'<physvol name="P{n}"><volumeref ref="V{n}"/>'
        f'<position name="p{n}" x="{100 * i - 800}" y="0" z="0"/></physvol>'
        for i, n in enumerate(GEANT4)
    )
    path = tmp_path_factory.mktemp("solids") / "solids.gdml"
    path.write_text(f"""<?xml version="1.0"?>
<gdml>
  <define>{DEFINE}</define>
  <materials>
    <material name="Galactic" Z="1"><D value="1e-25" unit="g/cm3"/><atom value="1.01"/></material>
    <material name="G4_Si" Z="14"><D value="2.33" unit="g/cm3"/><atom value="28.0855"/></material>
  </materials>
  <solids><box name="world_box" x="2000" y="1000" z="1000"/>{SOLIDS}</solids>
  <structure>{volumes}
    <volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>{placements}</volume>
  </structure>
  <setup name="Default" version="1.0"><world ref="world"/></setup>
</gdml>""")
    built = scene_builder(path, quality="high")
    built.parse()
    return built


@pytest.mark.parametrize("name", sorted(GEANT4))
def test_solid_matches_geant4(builder, name):
    tris, kind = builder.solid_mesh(name)
    assert builder.solid_fidelity[name] == "exact"
    assert unmatched_directed_edges(tris) == 0
    volume, extent = GEANT4[name]
    size = max(hi - lo for lo, hi in zip(extent[:3], extent[3:], strict=True))
    if name in PLANAR:
        assert geometry.signed_volume(tris) == pytest.approx(volume, rel=1e-8)
        assert bounds(vertices(tris)) == pytest.approx(extent, abs=1e-6 * size)
    else:
        # 48 segments: an inscribed polygon misses about 0.7% of the volume.
        assert geometry.signed_volume(tris) == pytest.approx(volume, rel=1e-2)
        assert geometry.signed_volume(tris) < volume
        assert bounds(vertices(tris)) == pytest.approx(extent, abs=2e-3 * size)


def test_new_solids_raise_no_diagnostics(builder):
    for name in GEANT4:
        builder.solid_mesh(name)
    assert not builder.scene.diagnostics


@pytest.mark.parametrize(
    "xml,exact",
    [
        ('<orb r="5"/>', 4 / 3 * math.pi * 125),
        ('<ellipsoid ax="3" by="4" cz="5"/>', 4 / 3 * math.pi * 60),
        (
            '<sphere rmin="2" rmax="5" startphi="30" deltaphi="90" starttheta="20" '
            'deltatheta="60" aunit="deg"/>',
            (125 - 8)
            / 3
            * math.radians(90)
            * (math.cos(math.radians(20)) - math.cos(math.radians(80))),
        ),
    ],
)
def test_curved_solids_converge_to_their_analytic_volume(xml, exact):
    errors = [
        exact
        - geometry.signed_volume(geometry.mesh_solid_primitive(ET.fromstring(xml), n))
        for n in (24, 96)
    ]
    # Inscribed facets: always short, and the error falls as 1/n^2.
    assert 0 < errors[1] < errors[0] / 10
    assert errors[1] / exact < 3e-3


def test_sphere_parameters_are_shown_in_mm_and_radians():
    el = ET.fromstring(
        '<sphere rmin="1" rmax="2" startphi="10" deltaphi="90" starttheta="20" '
        'deltatheta="30" aunit="deg" lunit="cm"/>'
    )
    params = geometry.solid_params(el)
    assert params["rmax"] == pytest.approx(20)
    assert params["starttheta"] == pytest.approx(math.radians(20))
    assert params["deltatheta"] == pytest.approx(math.radians(30))


def test_new_solids_are_boolean_operands(single_volume):
    path = single_volume("""
<box name="a" x="20" y="20" z="20" lunit="mm"/>
<orb name="b" r="5" lunit="mm"/>
<subtraction name="shape"><first ref="a"/><second ref="b"/></subtraction>""")
    built = scene_builder(path, quality="high")
    built.parse()
    tris, kind = built.solid_mesh("shape")
    assert kind == "subtraction/box"
    assert built.solid_fidelity["shape"] == "exact"
    orb = geometry.signed_volume(
        geometry.mesh_solid_primitive(ET.fromstring('<orb r="5"/>'), built.segments)
    )
    assert geometry.signed_volume(tris) == pytest.approx(8000 - orb, rel=1e-9)
    assert unmatched_directed_edges(tris) == 0


@pytest.mark.parametrize(
    "solid",
    [
        '<tet name="shape" vertex1="v0" vertex2="v1" vertex3="v2" vertex4="nowhere"/>',
        # Four coplanar vertices enclose nothing.
        '<tet name="shape" vertex1="v0" vertex2="v1" vertex3="v2" vertex4="v0"/>',
        '<tessellated name="shape"><triangular vertex1="v0" vertex2="v1" vertex3="nowhere"/></tessellated>',
        '<ellipsoid name="shape" ax="3" by="4" cz="5" zcut1="2" zcut2="1"/>',
        '<ellipsoid name="shape" ax="3" by="4" cz="5" zcut1="6" zcut2="7"/>',
        '<sphere name="shape" rmin="3" rmax="2"/>',
        '<para name="shape" x="0" y="1" z="1"/>',
    ],
)
def test_invalid_new_solids_are_diagnosed(write_gdml, solid):
    path = write_gdml(
        define="""<position name="v0" x="0" y="0" z="0"/>
<position name="v1" x="1" y="0" z="0"/><position name="v2" x="0" y="1" z="0"/>""",
        solids=solid,
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol>
</volume>""",
    )
    built = scene_builder(path)
    built.parse()
    tris, _ = built.solid_mesh("shape")
    assert tris == []
    assert [d.code for d in built.scene.diagnostics.values()] == ["invalid-solid"]
