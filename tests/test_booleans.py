"""Boolean solids: exact volumes, bounds and closure of csg.boolean results.

Volumes come from the divergence theorem on the result mesh and are compared
with values computed independently from the operands' dimensions. A closed
surface encloses the same volume wherever it is moved, so the translation
check catches holes and stray faces that a volume alone could hide.
"""

import math
import xml.etree.ElementTree as ET
from collections import Counter

import pytest

from gdml_inspector import csg, geometry
from gdml_inspector.feature_edges import feature_edge_masks

from .helpers import bounds, scene_builder, triangle_area, vertices


def box(x, y, z):
    return geometry.mesh_solid_primitive(
        ET.fromstring(f'<box x="{x}" y="{y}" z="{z}" lunit="mm"/>'), 24
    )


def tube(rmax, z, rmin=0, segments=48):
    return geometry.mesh_solid_primitive(
        ET.fromstring(
            f'<tube rmin="{rmin}" rmax="{rmax}" z="{z}" deltaphi="360" aunit="deg"/>'
        ),
        segments,
    )


def moved(tris, matrix):
    return geometry.transform_mesh(tris, matrix)


def volume(tris):
    return geometry.signed_volume(tris)


def assert_closed(tris):
    """A closed, consistently wound surface encloses a translation-invariant
    volume; an open one does not."""
    shifted = moved(tris, geometry.translate(101.0, -57.0, 33.0))
    assert volume(shifted) == pytest.approx(volume(tris), rel=1e-9, abs=1e-9)


T = geometry.translate


@pytest.mark.parametrize(
    "operation,second,expected",
    [
        ("union", moved(box(2, 2, 2), T(1, 0, 0)), 12.0),
        ("union", moved(box(2, 2, 2), T(2, 0, 0)), 16.0),  # shared face
        ("union", moved(box(2, 2, 2), T(5, 0, 0)), 16.0),  # disjoint
        ("union", box(2, 2, 2), 8.0),  # identical
        ("subtraction", moved(box(2, 2, 2), T(1, 1, 1)), 7.0),
        ("subtraction", moved(box(2, 2, 2), T(1, 0, 0)), 4.0),  # flush face
        ("subtraction", moved(box(2, 2, 2), T(5, 0, 0)), 8.0),  # disjoint
        ("intersection", moved(box(2, 2, 2), T(1, 1, 0)), 2.0),
        ("intersection", box(1, 1, 1), 1.0),  # contained, far from A's faces
        ("subtraction", box(1, 1, 1), 7.0),  # cavity, far from A's faces
        ("union", box(1, 1, 1), 8.0),  # swallowed
    ],
)
def test_box_booleans_have_exact_volumes_and_closed_surfaces(
    operation, second, expected
):
    result = csg.boolean(operation, box(2, 2, 2), second)
    assert volume(result) == pytest.approx(expected, abs=1e-9)
    assert_closed(result)


def test_union_of_boxes_sharing_a_face_removes_the_internal_faces():
    result = csg.boolean("union", box(2, 2, 2), moved(box(2, 2, 2), T(2, 0, 0)))
    # A 4 x 2 x 2 box; any face left between the two halves would add area.
    assert sum(map(triangle_area, result)) == pytest.approx(40.0)
    assert bounds(vertices(result)) == pytest.approx([-1, -1, -1, 3, 1, 1])


@pytest.mark.parametrize(
    "operation,second",
    [
        ("subtraction", box(4, 4, 4)),  # first inside second
        ("intersection", moved(box(2, 2, 2), T(5, 0, 0))),  # disjoint
    ],
)
def test_booleans_that_leave_nothing_return_no_triangles(operation, second):
    assert csg.boolean(operation, box(2, 2, 2), second) == []


def test_through_hole_with_coplanar_caps_keeps_the_hole_walls():
    hole = tube(1, 2)
    result = csg.boolean("subtraction", box(4, 4, 2), hole)
    assert volume(result) == pytest.approx(32 - volume(hole), rel=1e-9)
    assert_closed(result)
    # No face of the result lies strictly inside the hole.
    for triangle in result:
        cx = sum(p[0] for p in triangle) / 3
        cy = sum(p[1] for p in triangle) / 3
        assert math.hypot(cx, cy) > 0.95


def test_split_faces_are_rejoined_so_every_edge_has_a_partner():
    # Two crossed bores split the block's faces along planes on one side of
    # each seam only; without T-junction repair long edges meet several short
    # ones and the feature-edge wireframe draws the seams across flat faces.
    block = box(6, 6, 6)
    bored = csg.boolean(
        "subtraction", block, moved(tube(1.8, 10), geometry.rot_x(math.pi / 2))
    )
    bored = csg.boolean(
        "subtraction", bored, moved(tube(1.8, 10), geometry.rot_y(math.pi / 2))
    )
    edges = Counter()
    for triangle in bored:
        keys = [tuple(round(c, 7) for c in p) for p in triangle]
        for i in range(3):
            edges[tuple(sorted((keys[i], keys[(i + 1) % 3])))] += 1
    assert set(edges.values()) == {2}
    masks = feature_edge_masks(bored)
    for triangle, mask in zip(bored, masks, strict=True):
        for i in range(3):
            if mask >> i & 1:
                u, v = triangle[i], triangle[(i + 1) % 3]
                # A visible edge in a face plane must be a box edge or a bore rim.
                for axis in range(3):
                    if abs(abs(u[axis]) - 3) < 1e-9 and abs(u[axis] - v[axis]) < 1e-9:
                        others = [k for k in range(3) if k != axis]
                        on_box_edge = any(
                            abs(abs(u[k]) - 3) < 1e-9 and abs(u[k] - v[k]) < 1e-9
                            for k in others
                        )
                        on_rim = all(
                            abs(math.hypot(*(p[k] for k in others)) - 1.8) < 0.05
                            for p in (u, v)
                        )
                        assert on_box_edge or on_rim, (u, v)


def test_rotated_operands_intersect_with_the_analytic_volume():
    rotated = moved(box(2, 2, 2), geometry.rot_z(math.pi / 4))
    result = csg.boolean("intersection", box(2, 2, 2), rotated)
    # A square and the same square turned by 45 degrees overlap in a regular
    # octagon of area 8 (sqrt 2 - 1) for unit half-width; height 2.
    assert volume(result) == pytest.approx(8 * (2 * math.sqrt(2) - 2), rel=1e-9)
    assert_closed(result)


def test_a_rotated_tube_bored_through_a_box():
    bore = moved(tube(1, 6), geometry.rot_x(math.pi / 2))
    result = csg.boolean("subtraction", box(4, 4, 4), bore)
    assert volume(result) == pytest.approx(64 - volume(tube(1, 4)), rel=1e-9)
    assert_closed(result)


def test_results_keep_the_outward_winding_operands_have():
    for operation in ("union", "subtraction", "intersection"):
        result = csg.boolean(operation, box(2, 2, 2), moved(box(2, 2, 2), T(1, 1, 1)))
        assert volume(result) > 0


def test_non_finite_operands_are_rejected():
    bad = [((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, math.nan, 0.0))]
    with pytest.raises(csg.CSGError):
        csg.boolean("union", box(1, 1, 1), bad)
    with pytest.raises(csg.CSGError):
        csg.boolean("xor", box(1, 1, 1), box(1, 1, 1))


def test_deep_nesting_does_not_hit_the_recursion_limit():
    # A finely tessellated tube is convex: its BSP tree is a chain as deep as
    # its face count, which a recursive implementation could not traverse.
    fine = tube(5, 10, segments=600)
    result = csg.boolean(
        "subtraction", fine, moved(tube(2, 20, segments=600), T(1, 0, 0))
    )
    assert volume(result) > 0


# --- Through the scene builder ----------------------------------------------


def single_boolean(
    single_volume,
    operation,
    transforms="",
    second='<box name="b" x="2" y="2" z="2" lunit="mm"/>',
):
    return single_volume(f"""
<box name="a" x="2" y="2" z="2" lunit="mm"/>
{second}
<{operation} name="shape"><first ref="a"/><second ref="b"/>{transforms}</{operation}>""")


def built_mesh(path):
    builder = scene_builder(path)
    builder.build()
    return builder.solid_mesh("shape")[0], builder


@pytest.mark.parametrize(
    "operation,transforms,expected_volume,expected_bounds",
    [
        (
            "union",
            '<position x="1" y="0" z="0" unit="mm"/>',
            12.0,
            [-1, -1, -1, 2, 1, 1],
        ),
        (
            "union",
            '<firstposition x="-1" y="0" z="0" unit="mm"/>',
            12.0,
            [-2, -1, -1, 1, 1, 1],
        ),
        (
            "subtraction",
            '<position x="1" y="1" z="0" unit="mm"/>',
            6.0,
            [-1, -1, -1, 1, 1, 1],
        ),
        (
            # Rotating the first operand by 90 degrees about z changes nothing
            # for a cube, but the second is shifted: a 1 x 2 x 2 slab remains.
            "subtraction",
            '<firstrotation z="90" unit="deg"/><position x="1" y="0" z="0" unit="mm"/>',
            4.0,
            [-1, -1, -1, 0, 1, 1],
        ),
        (
            "intersection",
            '<position x="0" y="0" z="0" unit="mm"/><rotation z="45" unit="deg"/>',
            8 * (2 * math.sqrt(2) - 2),
            [-1, -1, -1, 1, 1, 1],
        ),
        (
            "intersection",
            '<firstposition x="0.5" y="0" z="0" unit="mm"/>'
            '<position x="-0.5" y="0" z="0" unit="mm"/>',
            4.0,
            [-0.5, -1, -1, 0.5, 1, 1],
        ),
    ],
)
def test_builder_applies_both_operand_transforms(
    single_volume, operation, transforms, expected_volume, expected_bounds
):
    tris, builder = built_mesh(single_boolean(single_volume, operation, transforms))
    assert volume(tris) == pytest.approx(expected_volume, rel=1e-9)
    assert bounds(vertices(tris)) == pytest.approx(expected_bounds, abs=1e-9)
    assert builder.solid_fidelity["shape"] == "exact"
    assert not builder.scene.diagnostics


def test_builder_resolves_named_operand_transforms(write_gdml):
    path = write_gdml(
        define='<position name="shift" x="1" y="0" z="0" unit="mm"/>',
        solids="""
<box name="a" x="2" y="2" z="2" lunit="mm"/>
<box name="b" x="2" y="2" z="2" lunit="mm"/>
<subtraction name="shape"><first ref="a"/><second ref="b"/><positionref ref="shift"/></subtraction>""",
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol>
</volume>""",
    )
    tris, _ = built_mesh(path)
    assert volume(tris) == pytest.approx(4.0)


def test_nested_booleans_compose(single_volume):
    path = single_volume("""
<box name="a" x="2" y="2" z="2" lunit="mm"/>
<box name="b" x="2" y="2" z="2" lunit="mm"/>
<box name="c" x="1" y="1" z="4" lunit="mm"/>
<union name="ab"><first ref="a"/><second ref="b"/><position x="2" y="0" z="0" unit="mm"/></union>
<subtraction name="shape"><first ref="ab"/><second ref="c"/><position x="1" y="0" z="0" unit="mm"/></subtraction>""")
    tris, builder = built_mesh(path)
    # A 4 x 2 x 2 bar with a 1 x 1 x 2 notch removed through its middle.
    assert volume(tris) == pytest.approx(16 - 2)
    assert_closed(tris)
    assert builder.solid_fidelity == {
        "a": "exact",
        "b": "exact",
        "c": "exact",
        "ab": "exact",
        "shape": "exact",
    }


def test_an_empty_boolean_result_is_diagnosed_and_not_drawn(single_volume):
    path = single_boolean(
        single_volume, "intersection", '<position x="5" y="0" z="0" unit="mm"/>'
    )
    scene = scene_builder(path).build()
    assert scene["meta"]["objects"] == 0
    (diagnostic,) = scene["meta"]["diagnostics"]
    assert diagnostic["code"] == "boolean-empty"
    assert diagnostic["category"] == "geometry"
    assert diagnostic["identifier"] == "shape"
    assert scene["meta"]["completeness"]["placements"]["notMeshed"] == 1


def test_a_boolean_over_an_approximated_operand_is_itself_approximated(single_volume):
    path = single_volume("""
<box name="a" x="2" y="2" z="2" lunit="mm"/>
<hype name="s" rmax="1" z="2" lunit="mm"/>
<union name="inner"><first ref="a"/><second ref="s"/></union>
<box name="b" x="1" y="1" z="1" lunit="mm"/>
<subtraction name="shape"><first ref="inner"/><second ref="b"/></subtraction>""")
    builder = scene_builder(path)
    scene = builder.build()
    assert builder.solid_fidelity["inner"] == "approximated"
    assert builder.solid_fidelity["shape"] == "approximated"
    assert scene["meta"]["completeness"]["placements"]["approximated"] == 1


def test_a_dangling_operand_is_reported_even_when_traversal_never_reaches_it(
    write_gdml,
):
    # Like cms2018.gdml, whose union MBSLPhiGas names a physvol as an operand.
    path = write_gdml(
        solids="""
<box name="a" x="2" y="2" z="2" lunit="mm"/>
<union name="broken"><first ref="a"/><second ref="not_a_solid"/></union>""",
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="a"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol>
</volume>""",
    )
    scene = scene_builder(path).build()
    (diagnostic,) = scene["meta"]["diagnostics"]
    assert diagnostic["code"] == "missing-solid-reference"
    assert diagnostic["severity"] == "error"
    assert diagnostic["construct"] == "union"
    assert diagnostic["identifier"] == "not_a_solid"
    assert "'broken'" in diagnostic["message"]
    assert "second operand" in diagnostic["message"]


def test_elliptical_shell_from_two_eltubes():
    """COCOA's pixel support tube: an eltube minus a slightly smaller, longer
    one leaves a thin elliptical shell open at both ends.

    The two ellipses are not similar, so a fan line of the outer cap meets
    the inner polygon a few microns from an inner corner. Clipping treats
    that corner as on the plane (within eps) and T-junction repair puts it
    back, bending a 2.3 m wall edge by under 0.2 microns: watertight, but the
    thin shell's volume is only right to about 5e-7."""
    n = 96

    def eltube(dx, dy, dz):
        return geometry.mesh_solid_primitive(
            ET.fromstring(f'<eltube dx="{dx}" dy="{dy}" dz="{dz}" lunit="mm"/>'), n
        )

    shell = csg.boolean("subtraction", eltube(332, 326, 1150), eltube(330, 324, 1151))
    area = lambda a, b: n / 2 * a * b * math.sin(2 * math.pi / n)  # noqa: E731
    assert volume(shell) == pytest.approx(
        (area(332, 326) - area(330, 324)) * 2300, rel=1e-6
    )
    assert bounds(vertices(shell)) == pytest.approx([-332, -326, -1150, 332, 326, 1150])
    assert_closed(shell)
