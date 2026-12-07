"""The edge classifier separates solid creases from tessellation seams."""

import math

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
