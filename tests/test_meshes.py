"""Independent surface equations, areas, and edge closure for supported solids."""

import math
import xml.etree.ElementTree as ET

import pytest

from gdml_inspector import geometry

from .helpers import (
    assert_closed_edges,
    assert_valid_triangles,
    bounds,
    scene_builder,
    triangle_area,
    vertices,
)


def mesh(xml, segments=24):
    return geometry.mesh_solid_primitive(ET.fromstring(xml), segments)


def test_box_has_six_rectangular_faces_with_the_expected_total_area():
    triangles = mesh('<box x="2" y="4" z="6" lunit="mm"/>')
    assert_valid_triangles(triangles)
    assert_closed_edges(triangles)
    assert len(triangles) == 12
    assert bounds(vertices(triangles)) == [-1, -2, -3, 1, 2, 3]
    assert sum(map(triangle_area, triangles)) == pytest.approx(88)


@pytest.mark.parametrize("inner_radius", [0, 1])
def test_full_tube_radii_length_and_closed_surface(inner_radius):
    triangles = mesh(
        f'<tube rmin="{inner_radius}" rmax="3" z="10" '
        'startphi="0" deltaphi="360" aunit="deg" lunit="mm"/>'
    )
    assert_valid_triangles(triangles)
    assert_closed_edges(triangles)
    points = vertices(triangles)
    assert bounds(points) == pytest.approx([-3, -3, -5, 3, 3, 5])
    for x, y, z in points:
        assert abs(z) == 5
        radius = math.hypot(x, y)
        assert radius == pytest.approx(inner_radius) or radius == pytest.approx(3)


@pytest.mark.parametrize(
    "angles", ['deltaphi="90" aunit="deg"', f'deltaphi="{math.pi / 2}" aunit="rad"']
)
def test_hollow_quarter_tube_closes_its_two_radial_faces(angles):
    triangles = mesh(f'<tube rmin="1" rmax="3" z="4" startphi="0" {angles}/>')
    assert_valid_triangles(triangles)
    assert_closed_edges(triangles)
    assert bounds(vertices(triangles)) == pytest.approx([0, 0, -2, 3, 3, 2], abs=1e-12)
    for x, y, _ in vertices(triangles):
        assert x >= -1e-12 and y >= -1e-12
        assert 1 - 1e-12 <= math.hypot(x, y) <= 3 + 1e-12


def test_hollow_cone_has_the_specified_radii_at_each_end():
    triangles = mesh(
        '<cone rmin1="1" rmax1="2" rmin2="2" rmax2="4" z="8" '
        'startphi="0" deltaphi="360" aunit="deg" lunit="mm"/>'
    )
    assert_valid_triangles(triangles)
    assert_closed_edges(triangles)
    assert bounds(vertices(triangles)) == pytest.approx([-4, -4, -4, 4, 4, 4])
    for x, y, z in vertices(triangles):
        assert abs(z) == 4
        inner, outer = (1, 2) if z < 0 else (2, 4)
        radius = math.hypot(x, y)
        assert radius == pytest.approx(inner) or radius == pytest.approx(outer)


def test_cut_tube_vertices_lie_on_its_declared_planes():
    triangles = mesh(
        '<cutTube rmin="1" rmax="3" z="8" startphi="0" deltaphi="360" '
        'aunit="deg" lunit="mm" lowX="0.25" lowY="0" lowZ="-1" '
        'highX="-0.5" highY="0" highZ="1"/>'
    )
    assert_valid_triangles(triangles)
    assert_closed_edges(triangles)
    on_low = on_high = 0
    for x, y, z in vertices(triangles):
        radius = math.hypot(x, y)
        assert radius == pytest.approx(1) or radius == pytest.approx(3)
        low = math.isclose(0.25 * x - (z + 4), 0, abs_tol=1e-12)
        high = math.isclose(-0.5 * x + (z - 4), 0, abs_tol=1e-12)
        assert low or high
        on_low += low
        on_high += high
    assert on_low and on_high


def test_degenerate_triangles_are_not_added():
    triangles = []
    geometry.add_tri(triangles, (0, 0, 0), (1, 1, 1), (2, 2, 2))
    geometry.add_tri(triangles, (0, 0, 0), (0, 0, 0), (1, 0, 0))
    assert triangles == []


@pytest.mark.parametrize("z", [0, -1])
def test_nonpositive_tube_length_produces_no_triangles(z):
    assert mesh(f'<tube rmin="0" rmax="3" z="{z}" deltaphi="360" aunit="deg"/>') == []


@pytest.mark.parametrize(
    "kind,xml,expected",
    [
        (
            "trd",
            '<trd x1="2" x2="4" y1="6" y2="8" z="10" lunit="mm"/>',
            [-2, -4, -5, 2, 4, 5],
        ),
        (
            "trap",
            # Full lengths, like G4GDMLReadSolids::TrapRead (z, y and x halved).
            '<trap x1="2" x2="2" x3="2" x4="2" y1="6" y2="6" z="10" theta="0" phi="0" alpha1="0" alpha2="0" lunit="mm" aunit="deg"/>',
            [-1, -3, -5, 1, 3, 5],
        ),
    ],
)
def test_trapezoid_family_has_finite_mesh_and_expected_bounds(kind, xml, expected):
    triangles = mesh(xml)
    assert_valid_triangles(triangles)
    assert_closed_edges(triangles)
    assert bounds(vertices(triangles)) == pytest.approx(expected)


def test_polycone_connects_zplanes_and_closes_ends():
    triangles = mesh(
        '<polycone startphi="0" deltaphi="360" aunit="deg" lunit="mm"><zplane z="-2" rmin="0" rmax="2"/><zplane z="2" rmin="0" rmax="3"/></polycone>'
    )
    assert_valid_triangles(triangles)
    assert_closed_edges(triangles)
    assert bounds(vertices(triangles)) == pytest.approx([-3, -3, -2, 3, 3, 2])


def test_polycone_inherits_parent_length_unit_for_zplanes():
    triangles = mesh(
        '<polycone lunit="cm" startphi="0" deltaphi="360" aunit="deg">'
        '<zplane z="-2" rmin="0" rmax="2"/>'
        '<zplane z="2" rmin="0" rmax="3"/>'
        "</polycone>"
    )
    assert bounds(vertices(triangles)) == pytest.approx([-30, -30, -20, 30, 30, 20])


def test_hollow_polycone_inner_wall_normals_point_into_the_cavity():
    triangles = mesh(
        '<polycone lunit="mm" startphi="0" deltaphi="360" aunit="deg">'
        '<zplane z="-2" rmin="1" rmax="2"/>'
        '<zplane z="2" rmin="1" rmax="2"/>'
        "</polycone>"
    )
    inner_wall = []
    for tri in triangles:
        if not all(math.isclose(math.hypot(x, y), 1) for x, y, _ in tri):
            continue
        if len({z for _, _, z in tri}) == 1:
            continue
        a, b, c = tri
        ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        normal = (
            ab[1] * ac[2] - ab[2] * ac[1],
            ab[2] * ac[0] - ab[0] * ac[2],
            ab[0] * ac[1] - ab[1] * ac[0],
        )
        center = tuple(sum(point[i] for point in tri) / 3 for i in range(3))
        inner_wall.append(normal[0] * center[0] + normal[1] * center[1])
    assert inner_wall
    assert all(value < 0 for value in inner_wall)


def test_polyhedra_uses_declared_side_count():
    triangles = mesh(
        '<polyhedra numsides="6" startphi="0" deltaphi="360" aunit="deg" lunit="mm"><zplane z="-1" rmin="0" rmax="2"/><zplane z="1" rmin="0" rmax="2"/></polyhedra>'
    )
    assert_valid_triangles(triangles)
    assert_closed_edges(triangles)
    assert len(triangles) < len(
        mesh('<tube rmin="0" rmax="2" z="2" deltaphi="360" aunit="deg"/>')
    )


def test_torus_is_tessellated_with_expected_radial_bounds():
    triangles = mesh(
        '<torus rmin="1" rmax="2" rtor="5" startphi="0" deltaphi="360" aunit="deg" lunit="mm"/>'
    )
    assert_valid_triangles(triangles)
    points = vertices(triangles)
    assert max(math.hypot(x, y) for x, y, _ in points) == pytest.approx(7)
    assert min(math.hypot(x, y) for x, y, _ in points) == pytest.approx(3)


def test_partial_torus_closes_its_sector_faces():
    triangles = mesh(
        '<torus rmin="1" rmax="2" rtor="5" startphi="0" deltaphi="90" aunit="deg" lunit="mm"/>'
    )
    assert_valid_triangles(triangles)
    assert_closed_edges(triangles)


@pytest.mark.parametrize(
    "zcut1, zcut2, drawn",
    [
        (-4, 4, (-4, 4)),
        (-9, 9, (-4, 4)),  # cuts beyond the ellipsoid
        (3.9, 9, (3.9, 4)),
        (-9, -3.9, (-4, -3.9)),
        (4, 9, None),
        (4.2, 9, None),
        (-9, -4.2, None),
        (5, 9, None),
        (-9, -4, None),
        (-9, -5, None),
        (1, 1, None),
        (2, 1, None),
    ],
)
def test_ellipsoid_cuts_at_their_limits(zcut1, zcut2, drawn):
    triangles = mesh(
        f'<ellipsoid ax="2" by="3" cz="4" zcut1="{zcut1}" zcut2="{zcut2}" lunit="mm"/>'
    )
    if drawn is None:
        assert triangles == []
    else:
        assert_closed_edges(triangles)
        box = bounds(vertices(triangles))
        assert (box[2], box[5]) == pytest.approx(drawn)


@pytest.mark.parametrize("axis", ["ax", "by", "cz"])
def test_an_ellipsoid_without_extent_is_not_drawn(axis):
    axes = {"ax": 2, "by": 3, "cz": 4, axis: 0}
    attributes = " ".join(f'{k}="{v}"' for k, v in axes.items())
    assert mesh(f'<ellipsoid {attributes} lunit="mm"/>') == []


@pytest.mark.parametrize(
    "corners, z, scale, drawn",
    [
        (3, 1, 0.5, True),
        (2, 1, 0.5, False),
        (3, 1, 0, False),
        (3, 1, -1, False),
        (3, -1, 1, False),  # both sections at one z
        (3, -2, 1, False),
    ],
)
def test_extrusions_need_three_corners_and_rising_sections(corners, z, scale, drawn):
    points = [(0, 0), (0, 2), (3, 0)][:corners]
    polygon = "".join(f'<twoDimVertex x="{x}" y="{y}"/>' for x, y in points)
    triangles = mesh(
        f"""<xtru lunit="mm">{polygon}
        <section zOrder="0" zPosition="-1" xOffset="0" yOffset="0" scalingFactor="1"/>
        <section zOrder="1" zPosition="{z}" xOffset="0" yOffset="0" scalingFactor="{scale}"/>
        </xtru>"""
    )
    assert bool(triangles) is drawn


@pytest.mark.parametrize("orders", [("0", "1"), ("1", "0"), ("n/a", ""), None])
def test_the_z_order_of_an_extrusion_does_not_matter(single_volume, orders):
    # Geant4 11.4.0 does not read it and takes the sections as they are written.
    names = [f'zOrder="{order}"' for order in orders or ()] or ["", ""]
    sections = "".join(
        f'<section {name} zPosition="{z}"/>'
        for name, z in zip(names, (-1, 3), strict=True)
    )
    polygon = "".join(
        f'<twoDimVertex x="{x}" y="{y}"/>' for x, y in [(0, 0), (0, 2), (3, 0)]
    )
    path = single_volume(f'<xtru name="shape">{polygon}{sections}</xtru>')
    meta = scene_builder(path).build()["meta"]
    assert meta["bbox"] == pytest.approx([0, 0, -1, 3, 2, 3])
    assert meta["diagnostics"] == []
