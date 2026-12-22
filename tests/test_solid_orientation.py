"""Every primitive mesh is a closed surface wound outwards with the right size.

Boolean meshing (csg.py) tells inside from outside by triangle winding, so a
primitive with inverted or missing faces would corrupt every Boolean using it.
Planar solids are checked against exact volumes; GDML length conventions
follow Geant4's reader (G4GDMLReadSolids), which halves the full lengths that
GDML gives and treats polyhedra radii as distances to the side faces.
"""

import math
import xml.etree.ElementTree as ET
from collections import Counter

import pytest

from gdml_inspector import geometry

from .helpers import bounds, vertices

PRIMITIVES = {
    "box": '<box x="2" y="4" z="6"/>',
    "tube": '<tube rmin="1" rmax="3" z="4" deltaphi="360" aunit="deg"/>',
    "tube_segment": '<tube rmin="1" rmax="3" z="4" startphi="10" deltaphi="90" aunit="deg"/>',
    "solid_tube_segment": '<tube rmax="3" z="4" startphi="10" deltaphi="90" aunit="deg"/>',
    "negative_sweep": '<tube rmax="3" z="4" startphi="90" deltaphi="-90" aunit="deg"/>',
    "eltube": '<eltube dx="3" dy="2" dz="4"/>',
    "cone": '<cone rmin1="1" rmax1="2" rmin2="0.5" rmax2="3" z="4" deltaphi="360" aunit="deg"/>',
    "solid_cone_segment": '<cone rmin1="0" rmax1="2" rmin2="0" rmax2="3" z="4" deltaphi="120" aunit="deg"/>',
    "cutTube": '<cutTube rmin="1" rmax="3" z="10" deltaphi="360" aunit="deg" lowX="0" lowY="0.2" lowZ="-1" highX="0" highY="0.1" highZ="1"/>',
    "trd": '<trd x1="2" x2="4" y1="3" y2="1" z="5"/>',
    "trap": '<trap z="10" theta="10" phi="20" y1="4" x1="3" x2="5" alpha1="5" y2="4" x3="3" x4="5" alpha2="5" aunit="deg"/>',
    "polycone": '<polycone startphi="0" deltaphi="360" aunit="deg"><zplane z="-5" rmin="1" rmax="2"/><zplane z="0" rmin="1" rmax="4"/><zplane z="5" rmin="2" rmax="3"/></polycone>',
    # Adjacent planes at one z make a flat step, as in CMS's pixel cables.
    "polycone_step": '<polycone startphi="0" deltaphi="360" aunit="deg"><zplane z="0" rmin="30" rmax="187"/><zplane z="1" rmin="30" rmax="187"/><zplane z="1" rmin="30" rmax="60"/><zplane z="3" rmin="30" rmax="60"/></polycone>',
    "polycone_descending": '<polycone startphi="0" deltaphi="360" aunit="deg"><zplane z="5" rmin="0" rmax="3"/><zplane z="-5" rmin="0" rmax="2"/></polycone>',
    "polycone_segment": '<polycone startphi="0" deltaphi="90" aunit="deg"><zplane z="-5" rmin="0" rmax="2"/><zplane z="5" rmin="0" rmax="3"/></polycone>',
    "polyhedra": '<polyhedra startphi="0" deltaphi="360" numsides="8" aunit="deg"><zplane z="-5" rmin="1" rmax="2"/><zplane z="5" rmin="1" rmax="3"/></polyhedra>',
    "polyhedra_one_side": '<polyhedra aunit="deg" deltaphi="8" numsides="1" startphi="356"><zplane rmax="1866.5" rmin="1775" z="3242"/><zplane rmax="1866.5" rmin="1775" z="3704.6"/><zplane rmax="1927.03" rmin="1775" z="3750.22"/></polyhedra>',
    "torus": '<torus rmin="0" rmax="1" rtor="5" deltaphi="360" aunit="deg"/>',
    "torus_segment": '<torus rmin="0.5" rmax="1" rtor="5" deltaphi="90" aunit="deg"/>',
    "solid_torus_segment": '<torus rmin="0" rmax="1" rtor="5" startphi="30" deltaphi="90" aunit="deg"/>',
    "orb": '<orb r="3"/>',
    "sphere_shell": '<sphere rmin="2" rmax="5" deltaphi="360" deltatheta="180" aunit="deg"/>',
    "sphere_segment": '<sphere rmin="2" rmax="5" startphi="30" deltaphi="90" starttheta="20" deltatheta="60" aunit="deg"/>',
    "solid_sphere_segment": '<sphere rmin="0" rmax="5" startphi="0" deltaphi="90" starttheta="100" deltatheta="80" aunit="deg"/>',
    "ellipsoid": '<ellipsoid ax="3" by="4" cz="5"/>',
    "ellipsoid_cut": '<ellipsoid ax="3" by="4" cz="5" zcut1="-2" zcut2="4"/>',
    "para": '<para x="4" y="6" z="8" alpha="20" theta="15" phi="30" aunit="deg"/>',
}


def mesh(xml, segments=48):
    return geometry.mesh_solid_primitive(ET.fromstring(xml), segments)


def unmatched_directed_edges(tris):
    """Edges whose reverse does not occur equally often: zero for a closed,
    consistently wound surface."""
    key = lambda p: tuple(round(c, 6) for c in p)  # noqa: E731
    edges = Counter()
    for a, b, c in tris:
        for u, v in ((a, b), (b, c), (c, a)):
            edges[(key(u), key(v))] += 1
    return sum(1 for (u, v), n in edges.items() if edges.get((v, u), 0) != n)


@pytest.mark.parametrize("name", sorted(PRIMITIVES))
def test_primitive_is_closed_and_wound_outwards(name):
    tris = mesh(PRIMITIVES[name])
    assert tris
    assert unmatched_directed_edges(tris) == 0
    assert geometry.signed_volume(tris) > 0


@pytest.mark.parametrize(
    "xml,expected",
    [
        ('<box x="2" y="4" z="6"/>', 48.0),
        # Frustum of rectangles: h/3 (A1 + A2 + sqrt(A1 A2)) only holds for
        # similar faces, so use the prismatoid rule h/6 (A1 + 4 Am + A2).
        ('<trd x1="2" x2="4" y1="3" y2="1" z="5"/>', 5 / 6 * (6 + 4 * 3 * 2 + 4)),
        # A right trapezoid prism: area ((x1 + x2) / 2) * y1, times z.
        (
            '<trap z="10" theta="0" phi="0" y1="4" x1="3" x2="5" alpha1="0" y2="4" x3="3" x4="5" alpha2="0" aunit="deg"/>',
            (3 + 5) / 2 * 4 * 10,
        ),
        # Tilting and shearing a prism keeps its volume (Cavalieri).
        (
            '<trap z="10" theta="10" phi="20" y1="4" x1="3" x2="5" alpha1="5" y2="4" x3="3" x4="5" alpha2="5" aunit="deg"/>',
            (3 + 5) / 2 * 4 * 10,
        ),
        # Shearing and tilting a box keeps its volume.
        (PRIMITIVES["para"], 4 * 6 * 8),
        # Octagonal prism with apothem 2: area 8 * apothem^2 * tan(pi / 8).
        (
            '<polyhedra startphi="0" deltaphi="360" numsides="8" aunit="deg"><zplane z="0" rmin="0" rmax="2"/><zplane z="10" rmin="0" rmax="2"/></polyhedra>',
            8 * 4 * math.tan(math.pi / 8) * 10,
        ),
    ],
)
def test_planar_primitives_have_their_exact_volume(xml, expected):
    assert geometry.signed_volume(mesh(xml)) == pytest.approx(expected, rel=1e-12)


def test_eltube_reads_semi_axes_and_half_length_like_geant4():
    # G4EllipticalTube takes dx, dy, dz unhalved; with n segments the mesh is
    # the inscribed n-gon of the ellipse, area n/2 dx dy sin(2 pi / n).
    n = 48
    tris = mesh(PRIMITIVES["eltube"], segments=n)
    assert bounds(vertices(tris)) == pytest.approx([-3, -2, -4, 3, 2, 4])
    for x, y, _ in vertices(tris):
        assert (x / 3) ** 2 + (y / 2) ** 2 == pytest.approx(1) or x == y == 0
    area = n / 2 * 3 * 2 * math.sin(2 * math.pi / n)
    assert geometry.signed_volume(tris) == pytest.approx(area * 8, rel=1e-12)


def test_trap_reads_full_lengths_like_geant4():
    # CMS writes traps with z, never dz; they used to come out flat.
    tris = mesh(
        '<trap alpha1="0" alpha2="0" aunit="deg" lunit="mm" phi="0" theta="0" '
        'x1="27.13" x2="40.51" x3="27.13" x4="40.51" y1="69.10" y2="69.10" z="0.68"/>'
    )
    assert bounds(vertices(tris)) == pytest.approx(
        [-40.51 / 2, -69.10 / 2, -0.34, 40.51 / 2, 69.10 / 2, 0.34]
    )


def test_polyhedra_radii_are_distances_to_the_side_faces():
    tris = mesh(
        '<polyhedra startphi="0" deltaphi="360" numsides="4" aunit="deg">'
        '<zplane z="-1" rmin="0" rmax="2"/><zplane z="1" rmin="0" rmax="2"/></polyhedra>'
    )
    # Four sides at distance 2 from the axis, corners on the diagonals.
    assert max(math.hypot(x, y) for x, y, _ in vertices(tris)) == pytest.approx(
        2 * math.sqrt(2)
    )


def test_polyhedra_numsides_counts_sides_within_deltaphi():
    tris = mesh(PRIMITIVES["polyhedra_one_side"])
    # One flat side spanning 8 degrees: 4 corners on each of the 3 planes.
    assert len({tuple(round(c, 9) for c in p) for p in vertices(tris)}) == 12


def test_primitives_match_pyg4ometry_meshes():
    """Volumes and bounds agree with pyg4ometry's own tessellation of the
    same GDML: to 1e-6 for planar solids (pyg4ometry rounds), within the tessellation error for
    curved ones (pyg4ometry uses fewer segments)."""
    pyg4ometry = pytest.importorskip("pyg4ometry")
    from gdml_inspector.pyg4ometry_backend import extract_triangles_from_pyg4ometry_mesh

    registry = pyg4ometry.geant4.Registry()
    solid = pyg4ometry.geant4.solid
    cases = [
        (
            solid.ExtrudedSolid(
                "extrusion",
                [[0, 0], [0, 2], [3, 0]],
                [[-2, [0, 0], 1], [2, [1, 0], 2]],
                registry,
            ),
            """<xtru><twoDimVertex x="0" y="0"/><twoDimVertex x="0" y="2"/>
            <twoDimVertex x="3" y="0"/>
            <section zOrder="0" zPosition="-2" xOffset="0" yOffset="0" scalingFactor="1"/>
            <section zOrder="1" zPosition="2" xOffset="1" yOffset="0" scalingFactor="2"/></xtru>""",
            1e-6,
        ),
        (solid.Box("b", 2, 4, 6, registry), '<box x="2" y="4" z="6"/>', 1e-6),
        (solid.Trd("d", 2, 4, 3, 1, 5, registry), PRIMITIVES["trd"], 1e-6),
        (
            solid.Trap("t", 10, 10, 20, 4, 3, 5, 5, 4, 3, 5, 5, registry, aunit="deg"),
            PRIMITIVES["trap"],
            1e-6,
        ),
        (
            solid.Polyhedra(
                "p", 0, 360, 8, 2, [-5, 5], [1, 1], [2, 3], registry, aunit="deg"
            ),
            PRIMITIVES["polyhedra"],
            1e-6,
        ),
        (
            solid.EllipticalTube("e", 3, 2, 4, registry, nslice=48),
            PRIMITIVES["eltube"],
            0.01,
        ),
        (
            solid.Tubs("u", 1, 3, 4, 10, 90, registry, aunit="deg"),
            PRIMITIVES["tube_segment"],
            0.01,
        ),
    ]
    for reference, xml, tolerance in cases:
        theirs = extract_triangles_from_pyg4ometry_mesh(reference.mesh())
        ours = mesh(xml)
        assert geometry.signed_volume(ours) == pytest.approx(
            abs(geometry.signed_volume(theirs)), rel=tolerance
        ), xml
        assert bounds(vertices(ours)) == pytest.approx(
            # pyg4ometry rounds its vertex coordinates to about 1e-5.
            bounds(vertices(theirs)),
            rel=tolerance,
            abs=1e-4,
        ), xml
