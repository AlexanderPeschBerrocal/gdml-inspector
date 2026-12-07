"""Classify the edges that describe a tessellated solid's visible shape."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .geometry import Triangle, Vec3

# Edges sharper than this are shown. Coplanar triangulation diagonals and the
# small facet-to-facet changes on a normal tube are hidden; rims and box edges
# remain visible. Keep this in sync with docs/limitations.md.
FEATURE_EDGE_ANGLE_DEGREES = 30.0


def feature_edge_masks(
    triangles: Sequence[Triangle],
    threshold_degrees: float = FEATURE_EDGE_ANGLE_DEGREES,
) -> bytes:
    """Return one 3-bit edge mask per triangle (bit 0: 0-1, 1: 1-2, 2: 2-0).

    A boundary edge is always visible. A shared edge is visible when the angle
    between its incident face normals reaches the threshold. Non-manifold edges
    are kept so classification never hides ambiguous mesh boundaries.
    Coordinates are quantized relative to the mesh extent to join independently
    computed points without welding nearby features at ordinary detector scales.
    """
    if not triangles:
        return b""
    if not math.isfinite(threshold_degrees) or not 0 <= threshold_degrees <= 180:
        raise ValueError("feature-edge angle must be between 0 and 180 degrees")

    points = [point for triangle in triangles for point in triangle]
    extent = max(
        max(point[axis] for point in points) - min(point[axis] for point in points)
        for axis in range(3)
    )
    quantum = max(extent * 1e-8, 1e-12)

    def point_key(point: Vec3) -> tuple[int, int, int]:
        return (
            round(point[0] / quantum),
            round(point[1] / quantum),
            round(point[2] / quantum),
        )

    normals: list[tuple[float, float, float] | None] = []
    edges: dict[
        tuple[tuple[int, int, int], tuple[int, int, int]], list[tuple[int, int]]
    ] = defaultdict(list)
    for tri_index, triangle in enumerate(triangles):
        a, b, c = triangle
        ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
        normal = (
            ab[1] * ac[2] - ab[2] * ac[1],
            ab[2] * ac[0] - ab[0] * ac[2],
            ab[0] * ac[1] - ab[1] * ac[0],
        )
        length = math.sqrt(sum(component * component for component in normal))
        normals.append(
            (normal[0] / length, normal[1] / length, normal[2] / length)
            if length > 0
            else None
        )
        for edge_index, (start, end) in enumerate(((a, b), (b, c), (c, a))):
            first, second = sorted((point_key(start), point_key(end)))
            edges[(first, second)].append((tri_index, edge_index))

    visible = bytearray(len(triangles))
    threshold_cos = math.cos(math.radians(threshold_degrees))
    for incident in edges.values():
        keep = len(incident) != 2
        if not keep:
            normal_a, normal_b = (normals[index] for index, _ in incident)
            if normal_a is None or normal_b is None:
                keep = True
            else:
                # Absolute dot treats reversed winding on one face as the same
                # geometric plane while still measuring the crease angle.
                cosine = abs(
                    sum(a * b for a, b in zip(normal_a, normal_b, strict=True))
                )
                keep = cosine <= threshold_cos
        if keep:
            for triangle_index, edge_index in incident:
                visible[triangle_index] |= 1 << edge_index
    return bytes(visible)
