"""The edge classifier separates solid creases from tessellation seams."""

import math

import pytest

from gdml_inspector.feature_edges import feature_edge_masks
from gdml_inspector.geometry import mesh_box, mesh_tube_like


def visible_edge_count(triangles, masks):
    result = set()
    for triangle, mask in zip(triangles, masks, strict=True):
        for bit, (start, end) in enumerate(((0, 1), (1, 2), (2, 0))):
            if mask & (1 << bit):
                result.add(tuple(sorted((triangle[start], triangle[end]))))
    return result


def test_tessellated_box_keeps_its_twelve_solid_edges():
    triangles = mesh_box({"x": "2", "y": "4", "z": "6"})
    edges = visible_edge_count(triangles, feature_edge_masks(triangles))
    assert len(edges) == 12


def test_tube_keeps_rims_without_coplanar_or_shallow_axial_seams():
    segments = 24
    triangles = mesh_tube_like(0, 3, 0, 3, 10, 0, 2 * math.pi, segments)
    edges = visible_edge_count(triangles, feature_edge_masks(triangles))
    assert len(edges) == segments * 2
    assert all(
        math.isclose(math.hypot(edge[0][0], edge[0][1]), 3)
        and math.isclose(math.hypot(edge[1][0], edge[1][1]), 3)
        for edge in edges
    )


def test_boundary_edges_are_kept_even_when_the_mesh_is_open():
    triangle = (((0, 0, 0), (1, 0, 0), (0, 1, 0)),)
    assert feature_edge_masks(triangle) == bytes([0b111])


def folded_pair(angle, axis=0, shift=0.0, reverse=False):
    """Two triangles of different size that share an edge along ``axis``, with
    ``angle`` degrees between them; ``oblique`` turns them off every axis. The
    shared edge is their first."""
    angle = math.radians(angle)
    corners = [
        (0, 0, 0),
        (5, 0, 0),
        (1, 3, 0),
        (4, -7 * math.cos(angle), -7 * math.sin(angle)),
    ]
    if axis == "oblique":
        # The rows of this matrix are orthogonal unit vectors.
        rows = [(2 / 3, -2 / 3, 1 / 3), (1 / 3, 2 / 3, 2 / 3), (2 / 3, 1 / 3, -2 / 3)]
        corners = [
            tuple(sum(r * x for r, x in zip(row, p, strict=True)) for row in rows)
            for p in corners
        ]
        axis = 0
    a, b, c, d = (
        tuple(p[(i - axis) % 3] + shift * (i + 1) for i in range(3)) for p in corners
    )
    return [(a, b, c), (a, b, d) if reverse else (b, a, d)]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("shift", [0.0, 40.0])
@pytest.mark.parametrize("axis", [0, 1, 2, "oblique"])
@pytest.mark.parametrize("angle", [0, 29, 31, 60, 90, 120, 149, 151])
def test_an_edge_shows_when_its_faces_meet_at_the_angle(angle, axis, shift, reverse):
    masks = feature_edge_masks(folded_pair(angle, axis, shift, reverse))
    # Winding is not trusted, so 151 degrees counts as 29.
    shared = 0b001 if 30 < angle < 150 else 0
    assert masks == bytes([0b110 | shared] * 2)


def test_the_angle_can_be_chosen_and_reaching_it_is_enough():
    assert feature_edge_masks(folded_pair(40), 45) == bytes([0b110] * 2)
    assert feature_edge_masks(folded_pair(50), 45) == bytes([0b111] * 2)
    assert feature_edge_masks(folded_pair(0), 0) == bytes([0b111] * 2)


def test_edges_of_a_triangle_without_area_are_kept():
    flat, _ = folded_pair(0)
    a, b, _ = flat
    sliver = (b, a, tuple((x + y) / 2 for x, y in zip(a, b, strict=True)))
    assert feature_edge_masks([flat, sliver]) == bytes([0b111] * 2)


def test_an_edge_of_three_triangles_is_kept():
    first, second = folded_pair(0)
    masks = feature_edge_masks([first, second, folded_pair(10)[1]])
    assert masks == bytes([0b111] * 3)
