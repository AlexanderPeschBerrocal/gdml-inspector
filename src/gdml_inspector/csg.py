"""Boolean union, subtraction and intersection of closed triangle meshes.

A pure-Python constructive solid geometry (CSG) mesher built on binary space
partitioning (BSP) trees, following the clipping scheme of Evan Wallace's
csg.js: each operand's surface is clipped against a BSP tree of the other, and
the surviving pieces form the result. Operands must be closed surfaces wound
counter-clockwise seen from outside, as ``geometry.mesh_solid_primitive``
produces; the result has the same orientation.

Everything is iterative rather than recursive: a convex operand turns into a
BSP chain as deep as its face count, which would exceed Python's recursion
limit for a finely tessellated tube.

Two shortcuts avoid most of the work for detector geometry, where Boolean
operands are often far apart or overlap only locally: a polygon outside the
other operand's bounding box is known to lie outside that operand without
consulting its BSP tree, and a tree is only built when some polygon needs it.

The result is a tessellation of the exact Boolean solid of the two *meshes*;
curved operands carry their own tessellation error into it. Faces split on one
side of a seam only are re-joined (T-junction repair) so the surface stays
watertight and feature edges show only real creases.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .geometry import Triangle, Vec3

# A polygon: its vertices and the plane (nx, ny, nz, w) it lies in, with
# n . p = w for every vertex p. Fragments keep their parent's plane, so no
# normal is ever recomputed from a thin sliver.
Plane = tuple[float, float, float, float]
Polygon = tuple[tuple["Vec3", ...], Plane]
Bounds = tuple[float, float, float, float, float, float]

# Coplanarity tolerance relative to the operands' combined extent: 1 micron
# for a 10 m structure, far below any detector feature that is meshed.
RELATIVE_EPSILON = 1e-7

_COPLANAR, _FRONT, _BACK, _SPANNING = 0, 1, 2, 3


class CSGError(ValueError):
    """An operand cannot take part in a Boolean operation."""


class _Node:
    __slots__ = ("plane", "front", "back")

    def __init__(self) -> None:
        self.plane: Plane | None = None
        self.front: _Node | None = None
        self.back: _Node | None = None


def _polygons_from_triangles(tris: Sequence[Triangle]) -> list[Polygon]:
    polygons: list[Polygon] = []
    for a, b, c in tris:
        ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        length = math.sqrt(nx * nx + ny * ny + nz * nz)
        if length <= 0 or not math.isfinite(length):
            continue
        nx, ny, nz = nx / length, ny / length, nz / length
        polygons.append(((a, b, c), (nx, ny, nz, nx * a[0] + ny * a[1] + nz * a[2])))
    return polygons


def _triangles_from_polygons(
    polygons: Sequence[Polygon], eps: float = 0.0
) -> list[Triangle]:
    """Triangulate the convex result polygons, first removing T-junctions.

    Clipping splits a face along a plane on one side of a seam but not the
    other, so a long edge can meet several shorter ones. Inserting those
    vertices into the long edge (``_repair_t_junctions``) gives every edge an
    exact partner, which keeps the surface watertight and lets feature-edge
    classification see the seam as the flat join it is. A polygon that
    gained collinear vertices is fanned from an original corner whose two
    sides gained none, which avoids zero-area triangles; only when no such
    corner exists is it fanned from its vertex average, which lies strictly
    inside it.
    """
    repaired, original = (
        _repair_t_junctions(polygons, eps) if eps else (list(polygons), {})
    )
    tris: list[Triangle] = []
    for index, (vertices, _plane) in enumerate(repaired):
        flags = original.get(index)
        if flags is not None:
            n = len(vertices)
            apex = next(
                (
                    j
                    for j in range(n)
                    if flags[j] and flags[j - 1] and flags[(j + 1) % n]
                ),
                None,
            )
            if apex is not None:
                ring = vertices[apex:] + vertices[:apex]
                for i in range(1, n - 1):
                    tris.append((ring[0], ring[i], ring[i + 1]))
                continue
            centre = (
                sum(v[0] for v in vertices) / n,
                sum(v[1] for v in vertices) / n,
                sum(v[2] for v in vertices) / n,
            )
            for i in range(n):
                tris.append((centre, vertices[i], vertices[(i + 1) % n]))
            continue
        first = vertices[0]
        for i in range(1, len(vertices) - 1):
            tris.append((first, vertices[i], vertices[i + 1]))
    return tris


def _repair_t_junctions(
    polygons: Sequence[Polygon], eps: float
) -> tuple[list[Polygon], dict[int, list[bool]]]:
    """Insert into each polygon edge the vertices lying on it.

    Only edges without an exact partner are examined. Every edge on the
    same line reachable from one through shared endpoints forms its seam;
    the seam's vertices strictly inside the edge are inserted in order.
    Following shared endpoints tolerates the rounding in computed split
    points, which hashing whole lines would not. Returns the polygons and
    for each one that changed, which of its vertices are original.
    """
    quantum = eps

    def key(p: Vec3) -> tuple[int, int, int]:
        return (round(p[0] / quantum), round(p[1] / quantum), round(p[2] / quantum))

    EdgeKey = tuple[tuple[int, int, int], tuple[int, int, int]]
    edges: dict[EdgeKey, list[tuple[int, int]]] = {}
    for pi, (vertices, _plane) in enumerate(polygons):
        n = len(vertices)
        for i in range(n):
            a, b = key(vertices[i]), key(vertices[(i + 1) % n])
            if a == b:
                continue
            edges.setdefault((a, b) if a < b else (b, a), []).append((pi, i))
    unpaired = [k for k, incident in edges.items() if len(incident) == 1]
    if not unpaired:
        return list(polygons), {}
    at_point: dict[tuple[int, int, int], list[EdgeKey]] = {}
    for k in edges:
        at_point.setdefault(k[0], []).append(k)
        at_point.setdefault(k[1], []).append(k)
    geometry: dict[EdgeKey, tuple[Vec3, Vec3, tuple[float, float, float] | None]] = {}

    def edge_geometry(
        k: EdgeKey,
    ) -> tuple[Vec3, Vec3, tuple[float, float, float] | None]:
        cached = geometry.get(k)
        if cached is None:
            pi, i = edges[k][0]
            vertices = polygons[pi][0]
            start, end = vertices[i], vertices[(i + 1) % len(vertices)]
            d = (end[0] - start[0], end[1] - start[1], end[2] - start[2])
            length = math.sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
            direction = (
                (d[0] / length, d[1] / length, d[2] / length) if length > 0 else None
            )
            cached = geometry[k] = (start, end, direction)
        return cached

    seam_of: dict[EdgeKey, int] = {}
    seam_points: list[list[Vec3]] = []
    for seed in unpaired:
        if seed in seam_of or edge_geometry(seed)[2] is None:
            continue
        seam = len(seam_points)
        seam_of[seed] = seam
        points: list[Vec3] = []
        queue = [seed]
        while queue:
            k = queue.pop()
            start, end, d1 = edge_geometry(k)
            points.extend((start, end))
            assert d1 is not None
            for point_key in k:
                for other in at_point[point_key]:
                    if other in seam_of:
                        continue
                    d2 = edge_geometry(other)[2]
                    if d2 is None:
                        continue
                    cx = d1[1] * d2[2] - d1[2] * d2[1]
                    cy = d1[2] * d2[0] - d1[0] * d2[2]
                    cz = d1[0] * d2[1] - d1[1] * d2[0]
                    if cx * cx + cy * cy + cz * cz < 1e-10:
                        seam_of[other] = seam
                        queue.append(other)
        seam_points.append(points)

    insertions: dict[int, dict[int, list[Vec3]]] = {}
    for k in unpaired:
        seam_index = seam_of.get(k)
        if seam_index is None:
            continue
        pi, i = edges[k][0]
        vertices = polygons[pi][0]
        start, end = vertices[i], vertices[(i + 1) % len(vertices)]
        d = (end[0] - start[0], end[1] - start[1], end[2] - start[2])
        length2 = d[0] * d[0] + d[1] * d[1] + d[2] * d[2]
        if length2 <= 0:
            continue
        start_key, end_key = key(start), key(end)
        inside: dict[tuple[int, int, int], tuple[float, Vec3]] = {}
        for point in seam_points[seam_index]:
            pk = key(point)
            if pk == start_key or pk == end_key or pk in inside:
                continue
            t = (
                (point[0] - start[0]) * d[0]
                + (point[1] - start[1]) * d[1]
                + (point[2] - start[2]) * d[2]
            ) / length2
            if 0.0 < t < 1.0:
                inside[pk] = (t, point)
        if inside:
            insertions.setdefault(pi, {})[i] = [p for _, p in sorted(inside.values())]
    repaired = list(polygons)
    original: dict[int, list[bool]] = {}
    for pi, by_edge in insertions.items():
        vertices, plane = polygons[pi]
        merged: list[Vec3] = []
        flags: list[bool] = []
        for i, vertex in enumerate(vertices):
            merged.append(vertex)
            flags.append(True)
            extra = by_edge.get(i, ())
            merged.extend(extra)
            flags.extend([False] * len(extra))
        repaired[pi] = (tuple(merged), plane)
        original[pi] = flags
    return repaired, original


def _flip(polygon: Polygon) -> Polygon:
    vertices, (nx, ny, nz, w) = polygon
    return (vertices[::-1], (-nx, -ny, -nz, -w))


def _bounds(polygons: Sequence[Polygon]) -> Bounds | None:
    if not polygons:
        return None
    xs = [v[0] for vertices, _ in polygons for v in vertices]
    ys = [v[1] for vertices, _ in polygons for v in vertices]
    zs = [v[2] for vertices, _ in polygons for v in vertices]
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


def _split_by_bounds(
    polygons: Sequence[Polygon], box: Bounds | None, margin: float
) -> tuple[list[Polygon], list[Polygon]]:
    """Separate polygons whose bounds touch ``box`` (grown by ``margin``)
    from those that cannot intersect it."""
    if box is None:
        return [], list(polygons)
    x0, y0, z0 = box[0] - margin, box[1] - margin, box[2] - margin
    x1, y1, z1 = box[3] + margin, box[4] + margin, box[5] + margin
    near: list[Polygon] = []
    far: list[Polygon] = []
    for polygon in polygons:
        vertices = polygon[0]
        if (
            max(v[0] for v in vertices) < x0
            or min(v[0] for v in vertices) > x1
            or max(v[1] for v in vertices) < y0
            or min(v[1] for v in vertices) > y1
            or max(v[2] for v in vertices) < z0
            or min(v[2] for v in vertices) > z1
        ):
            far.append(polygon)
        else:
            near.append(polygon)
    return near, far


def _split_polygon(
    plane: Plane,
    polygon: Polygon,
    eps: float,
    coplanar_front: list[Polygon],
    coplanar_back: list[Polygon],
    front: list[Polygon],
    back: list[Polygon],
) -> None:
    pnx, pny, pnz, pw = plane
    vertices, poly_plane = polygon
    polygon_type = 0
    types: list[int] = []
    distances: list[float] = []
    for v in vertices:
        t = pnx * v[0] + pny * v[1] + pnz * v[2] - pw
        if t < -eps:
            kind = _BACK
        elif t > eps:
            kind = _FRONT
        else:
            kind = _COPLANAR
        polygon_type |= kind
        types.append(kind)
        distances.append(t)
    if polygon_type == _COPLANAR:
        dot = pnx * poly_plane[0] + pny * poly_plane[1] + pnz * poly_plane[2]
        (coplanar_front if dot > 0 else coplanar_back).append(polygon)
    elif polygon_type == _FRONT:
        front.append(polygon)
    elif polygon_type == _BACK:
        back.append(polygon)
    else:
        f: list[Vec3] = []
        b: list[Vec3] = []
        count = len(vertices)
        for i in range(count):
            j = (i + 1) % count
            ti, tj = types[i], types[j]
            vi, vj = vertices[i], vertices[j]
            if ti != _BACK:
                f.append(vi)
            if ti != _FRONT:
                b.append(vi)
            if (ti | tj) == _SPANNING:
                di, dj = distances[i], distances[j]
                s = di / (di - dj)
                p = (
                    vi[0] + (vj[0] - vi[0]) * s,
                    vi[1] + (vj[1] - vi[1]) * s,
                    vi[2] + (vj[2] - vi[2]) * s,
                )
                f.append(p)
                b.append(p)
        if len(f) >= 3:
            front.append((tuple(f), poly_plane))
        if len(b) >= 3:
            back.append((tuple(b), poly_plane))


def _build(polygons: list[Polygon], eps: float) -> _Node:
    """A BSP tree whose splitting planes are the polygons' planes."""
    root = _Node()
    stack: list[tuple[_Node, list[Polygon]]] = [(root, polygons)]
    while stack:
        node, items = stack.pop()
        if not items:
            continue
        plane = items[0][1]
        node.plane = plane
        front: list[Polygon] = []
        back: list[Polygon] = []
        # Polygons coplanar with the node lie on its plane; they need no
        # further partitioning and are not kept (only the planes matter here).
        on_plane: list[Polygon] = []
        for polygon in items:
            _split_polygon(plane, polygon, eps, on_plane, on_plane, front, back)
        if front:
            node.front = _Node()
            stack.append((node.front, front))
        if back:
            node.back = _Node()
            stack.append((node.back, back))
    return root


def _clip(
    root: _Node, polygons: list[Polygon], eps: float, inverted: bool = False
) -> list[Polygon]:
    """The parts of ``polygons`` outside the solid ``root`` describes.

    With ``inverted``, the tree is read as its complement (planes flipped,
    children swapped), which keeps the parts *inside* the original solid.
    Coplanar pieces go with the side their own normal faces, as in csg.js.
    """
    if root.plane is None:
        return list(polygons)
    kept: list[Polygon] = []
    stack: list[tuple[_Node, list[Polygon]]] = [(root, polygons)]
    while stack:
        node, items = stack.pop()
        plane = node.plane
        assert plane is not None
        if inverted:
            plane = (-plane[0], -plane[1], -plane[2], -plane[3])
            front_child, back_child = node.back, node.front
        else:
            front_child, back_child = node.front, node.back
        front: list[Polygon] = []
        back: list[Polygon] = []
        for polygon in items:
            _split_polygon(plane, polygon, eps, front, back, front, back)
        if front:
            if front_child is not None:
                stack.append((front_child, front))
            else:
                kept.extend(front)
        if back and back_child is not None:
            stack.append((back_child, back))
    return kept


def _epsilon(a: Bounds | None, b: Bounds | None) -> float:
    extent = 0.0
    for box in (a, b):
        if box is not None:
            extent = max(extent, box[3] - box[0], box[4] - box[1], box[5] - box[2])
    return RELATIVE_EPSILON * max(extent, 1.0)


def _validate(tris: Sequence[Triangle], label: str) -> None:
    for triangle in tris:
        for point in triangle:
            if not all(math.isfinite(c) for c in point):
                raise CSGError(f"{label} operand has a non-finite vertex")


def boolean(
    operation: str, first: Sequence[Triangle], second: Sequence[Triangle]
) -> list[Triangle]:
    """Return ``first`` united with, minus, or intersected with ``second``.

    ``operation`` is the GDML tag: ``union``, ``subtraction`` or
    ``intersection``. An empty operand is treated as the empty solid.
    """
    if operation not in {"union", "subtraction", "intersection"}:
        raise CSGError(f"Unknown Boolean operation {operation!r}")
    _validate(first, "first")
    _validate(second, "second")
    a = _polygons_from_triangles(first)
    b = _polygons_from_triangles(second)
    box_a, box_b = _bounds(a), _bounds(b)
    eps = _epsilon(box_a, box_b)
    # Polygons of one operand outside the other's (slightly grown) bounding
    # box cannot meet it; only the near ones need clipping.
    a_near, a_far = _split_by_bounds(a, box_b, 2 * eps)
    b_near, b_far = _split_by_bounds(b, box_a, 2 * eps)

    if operation == "union":
        result = a_far + b_far
        if a_near:
            result += _clip(_build(b, eps), a_near, eps)
        if b_near:
            tree_a = _build(a, eps)
            b_kept = _clip(tree_a, b_near, eps)
            # Drop B faces coinciding with A faces of the same orientation,
            # which the first pass keeps on both operands.
            b_kept = [_flip(p) for p in _clip(tree_a, [_flip(p) for p in b_kept], eps)]
            result += b_kept
        return _triangles_from_polygons(result, eps)

    if operation == "subtraction":
        result = list(a_far)
        if a_near:
            tree_b = _build(b, eps)
            result += [_flip(p) for p in _clip(tree_b, [_flip(p) for p in a_near], eps)]
        if b_near:
            tree_a = _build(a, eps)
            # Parts of B inside A become the walls of the cavity, facing in;
            # the second pass drops B faces lying on A's surface.
            b_in = _clip(tree_a, b_near, eps, inverted=True)
            result += _clip(tree_a, [_flip(p) for p in b_in], eps, inverted=True)
        return _triangles_from_polygons(result, eps)

    # intersection: the csg.js sequence (A.invert, B.clipTo(A), B.invert,
    # A.clipTo(B), B.clipTo(A), A.build(B), A.invert) with the tree
    # inversions expressed through _clip's ``inverted`` flag. Far polygons
    # are outside the other operand and cannot survive; an operand with no
    # near polygon may still lie wholly inside the other.
    result = []
    if a_near:
        tree_b = _build(b, eps)
        result += [
            _flip(p)
            for p in _clip(tree_b, [_flip(p) for p in a_near], eps, inverted=True)
        ]
    if b_near:
        tree_a = _build(a, eps)
        b_in = _clip(tree_a, b_near, eps, inverted=True)
        result += [
            _flip(p)
            for p in _clip(tree_a, [_flip(p) for p in b_in], eps, inverted=True)
        ]
    return _triangles_from_polygons(result, eps)
