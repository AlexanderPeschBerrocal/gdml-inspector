"""Conditions under which Geant4 rejects a primitive solid.

They follow the constructors of Geant4 11.4 as its GDML reader calls them: a
missing number is 0, also for ``deltaphi`` and ``deltatheta``. Everything else
Geant4 loads is left to the mesher, however odd it is.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping, Sequence

from . import geometry as g

# Geant4's default surface tolerance in mm, and its smallest half-length.
TOLERANCE = 1e-9
MIN_HALF_LENGTH = 2 * TOLERANCE
ANGULAR_TOLERANCE = 1e-9  # in rad
EPSILON = 2.0**-52  # DBL_EPSILON

Point = tuple[float, float]


class _Rejected(Exception):
    """Geant4 rejects the solid; the text says why."""


def _length(attrs: Mapping[str, str], key: str) -> float:
    return g.f(attrs, key) * g.LEN_UNITS.get(
        attrs.get("lunit") or attrs.get("unit"), 1.0
    )


def _angle(attrs: Mapping[str, str], key: str) -> float:
    return g.f(attrs, key) * g.ANGLE_UNITS.get(
        attrs.get("aunit") or attrs.get("unit"), 1.0
    )


def _written(attrs: Mapping[str, str], key: str, value: float, unit: str) -> str:
    if key not in attrs:
        return f"{key} is missing"
    return f"{key} is {_text(value)} {unit}"


def _text(value: float) -> str:
    """Enough digits to see how close a value is to a limit, but not the rounding
    of a unit conversion."""
    return f"{value:.15g}"


def _two(name1: str, value1: float, name2: str, value2: float) -> tuple[str, str]:
    """Two lengths that a message compares, with all digits if they look equal."""
    texts = _text(value1), _text(value2)
    if value1 != value2 and texts[0] == texts[1]:
        texts = repr(value1), repr(value2)
    return f"{name1} ({texts[0]} mm)", f"{name2} ({texts[1]} mm)"


def _at_least(
    attrs: Mapping[str, str], keys: str, smallest: float, scale: float = 1.0
) -> None:
    """Check the lengths ``keys``, each multiplied by ``scale``."""
    for key in keys.split():
        value = _length(attrs, key)
        if value * scale < smallest:
            limit = f"at least {smallest / scale:g} mm" if smallest else "0 or more"
            raise _Rejected(f"{_written(attrs, key, value, 'mm')}, but must be {limit}")


def _positive(attrs: Mapping[str, str], keys: str) -> None:
    for key in keys.split():
        value = _length(attrs, key)
        if value <= 0:
            raise _Rejected(f"{_written(attrs, key, value, 'mm')}, but must be > 0")


def _radii(rmin: float, rmax: float, margin: float = 0.0) -> None:
    if rmin < 0:
        raise _Rejected(f"rmin is {_text(rmin)} mm, but must not be negative")
    if rmin >= rmax - margin:
        inner, outer = _two("rmin", rmin, "rmax", rmax)
        by = f" by more than {margin:g} mm" if margin else ""
        raise _Rejected(f"{inner} must be smaller than {outer}{by}")


def _sweep(attrs: Mapping[str, str]) -> float:
    delta = _angle(attrs, "deltaphi")
    if delta <= 0:
        written = _written(attrs, "deltaphi", math.degrees(delta), "degrees")
        raise _Rejected(f"{written}, but must be > 0")
    return delta


def _box(el: ET.Element) -> None:
    _at_least(el.attrib, "x y z", MIN_HALF_LENGTH, 0.5)


def _tube(el: ET.Element) -> None:
    attrs = el.attrib
    _positive(attrs, "z")
    _radii(_length(attrs, "rmin"), _length(attrs, "rmax"))
    _sweep(attrs)


def _cut_tube(el: ET.Element) -> None:
    _tube(el)
    attrs = el.attrib
    normals = []
    for side, outward in (("low", -1.0), ("high", 1.0)):
        x, y, z = (g.f(attrs, side + axis) for axis in "XYZ")
        size = math.sqrt(x * x + y * y + z * z)
        if size == 0:
            x, y, z, size = 0.0, 0.0, outward, 1.0
        if z * outward <= 0:
            sign = "negative" if outward < 0 else "positive"
            raise _Rejected(f"{side}Z is {_text(z)}, but must be {sign}")
        if abs(z) / size < TOLERANCE:
            raise _Rejected(f"the {side} cut is parallel to the axis")
        normals.append((x / z, y / z))
    (lx, ly), (hx, hy) = normals
    # Like G4CutTubs::IsCrossingCutPlanes, look at 31 points on the outer wall.
    # Cuts that only touch there are left alone. A full turn starts at 0.
    start, delta = _angle(attrs, "startphi"), _sweep(attrs)
    if delta >= g.FULL_TURN - 0.5 * ANGULAR_TOLERANCE:
        start, delta = 0.0, g.FULL_TURN
    height = _length(attrs, "z") / _length(attrs, "rmax")
    for i in range(31):
        phi = start + delta * i / 30
        if (lx - hx) * math.cos(phi) + (ly - hy) * math.sin(phi) + height < -1e-12:
            raise _Rejected("the two cuts cross inside the tube")


def _cone(el: ET.Element) -> None:
    attrs = el.attrib
    z = _length(attrs, "z")
    if z < 0:
        raise _Rejected(f"z is {_text(z)} mm, but must not be negative")
    rmin1, rmax1 = _length(attrs, "rmin1"), _length(attrs, "rmax1")
    rmin2, rmax2 = _length(attrs, "rmin2"), _length(attrs, "rmax2")
    # Geant4 checks nothing else about the radii.
    if rmin2 < 0 and (rmin1 < 0 or rmin1 >= rmax1 or rmin2 >= rmax2):
        raise _Rejected(f"rmin2 is {_text(rmin2)} mm, but must not be negative")
    _sweep(attrs)


def _torus(el: ET.Element) -> None:
    attrs = el.attrib
    rmax, rtor = _length(attrs, "rmax"), _length(attrs, "rtor")
    if rtor < rmax + 1e3 * TOLERANCE:
        ring, tube = _two("rtor", rtor, "rmax", rmax)
        raise _Rejected(
            f"{ring} must be larger than {tube} by at least {1e3 * TOLERANCE:g} mm"
        )
    _radii(_length(attrs, "rmin"), rmax, 1e2 * TOLERANCE)
    _sweep(attrs)


def _sphere(el: ET.Element) -> None:
    attrs = el.attrib
    _at_least(attrs, "rmax", 1.1 * TOLERANCE)
    _radii(_length(attrs, "rmin"), _length(attrs, "rmax"))
    _sweep(attrs)
    start, delta = _angle(attrs, "starttheta"), _angle(attrs, "deltatheta")
    if not 0 <= start <= math.pi:
        text = _text(math.degrees(start))
        if text == "180":
            text = repr(math.degrees(start))
        raise _Rejected(f"starttheta is {text} degrees, but must be from 0 to 180")
    if delta <= 0 and start + delta < math.pi:
        written = _written(attrs, "deltatheta", math.degrees(delta), "degrees")
        raise _Rejected(f"{written}, but must be > 0")


def _orb(el: ET.Element) -> None:
    _at_least(el.attrib, "r", 10 * TOLERANCE)


def _ellipsoid(el: ET.Element) -> None:
    attrs = el.attrib
    _at_least(attrs, "ax by cz", MIN_HALF_LENGTH)
    c = _length(attrs, "cz")
    low, high = _length(attrs, "zcut1"), _length(attrs, "zcut2")
    if low == 0 and high == 0:
        return
    if low >= c or high <= -c or low >= high:
        bottom, top = _two("zcut1", low, "zcut2", high)
        raise _Rejected(f"nothing is left between {bottom} and {top}")


def _eltube(el: ET.Element) -> None:
    _at_least(el.attrib, "dx dy dz", MIN_HALF_LENGTH)


def _trd(el: ET.Element) -> None:
    attrs = el.attrib
    _at_least(attrs, "x1 x2 y1 y2", 0.0)
    _at_least(attrs, "z", MIN_HALF_LENGTH, 0.5)
    for pair in ("x1", "x2"), ("y1", "y2"):
        if all(_length(attrs, key) / 2 < MIN_HALF_LENGTH for key in pair):
            raise _Rejected(
                f"{pair[0]} and {pair[1]} must not both be smaller than "
                f"{2 * MIN_HALF_LENGTH:g} mm"
            )


def _trap(el: ET.Element) -> None:
    _positive(el.attrib, "z y1 x1 x2 y2 x3 x4")
    corners = g._trap_corners(el.attrib)
    # G4Trap::MakePlane
    for a, b, c, d in (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3):
        face = [corners[i] for i in (a, b, c, d)]
        normal = _cross(_minus(face[3], face[1]), _minus(face[2], face[0]))
        size = math.hypot(*normal)
        centre = [sum(p[i] for p in face) / 4 for i in range(3)]
        distances = [
            abs(sum(n * (p[i] - centre[i]) for i, n in enumerate(normal))) for p in face
        ]
        if max(distances) > 1e3 * TOLERANCE * size:
            raise _Rejected(
                f"a corner is {_text(max(distances) / size)} mm off the plane of a "
                f"side face, but at most {1e3 * TOLERANCE:g} mm are allowed"
            )


def _para(el: ET.Element) -> None:
    _at_least(el.attrib, "x y z", MIN_HALF_LENGTH, 0.5)


def _tet(el: ET.Element, positions: Mapping[str, ET.Element]) -> None:
    v = g._facet_vertices(el, 4, positions)
    if v is None:
        raise _Rejected("a vertex is not a defined position")
    p, q, r = (_minus(x, v[0]) for x in v[1:])
    faces = [_cross(p, q), _cross(q, r), _cross(r, p)]
    faces.append(_cross(_minus(q, p), _minus(r, p)))
    volume = abs(sum(a * b for a, b in zip(faces[0], r, strict=True)))
    if volume <= max(math.hypot(*face) for face in faces) * 4 * TOLERANCE:
        raise _Rejected("its four vertices are in one plane or nearly so")


def _z_planes(
    el: ET.Element,
) -> tuple[list[float], list[float], list[float]]:
    unit = el.get("lunit") or el.get("unit") or ""
    planes = [{"lunit": unit, **plane.attrib} for plane in g.children(el, "zplane")]
    if len(planes) < 2:
        raise _Rejected("it needs at least two zplanes")
    zs, rmins, rmaxs = (
        [_length(plane, key) for plane in planes] for key in ("z", "rmin", "rmax")
    )
    for i, (rmin, rmax) in enumerate(zip(rmins, rmaxs, strict=True)):
        if min(rmin, rmax) < 0:
            raise _Rejected(f"zplane {i + 1} has a negative radius")
    for i in range(len(zs) - 1):
        if zs[i] == zs[i + 1] and (rmins[i] > rmaxs[i + 1] or rmins[i + 1] > rmaxs[i]):
            raise _Rejected(
                f"zplanes {i + 1} and {i + 2} have the same z, but their radii "
                "do not overlap"
            )
    return zs, rmins, rmaxs


def _polycone(el: ET.Element) -> None:
    zs, rmins, rmaxs = _z_planes(el)
    for i, (rmin, rmax) in enumerate(zip(rmins, rmaxs, strict=True)):
        if rmin > rmax:
            inner, outer = _two("rmin", rmin, "rmax", rmax)
            raise _Rejected(f"{inner} is larger than {outer} in zplane {i + 1}")
    _cross_section(zs, rmins, rmaxs, 1.0)


def _polyhedra(el: ET.Element) -> None:
    sides = g.f(el.attrib, "numsides")
    if sides < 1 or not sides.is_integer():
        written = f"is {sides!r}" if "numsides" in el.attrib else "is missing"
        raise _Rejected(f"numsides {written}, but must be a whole number > 0")
    zs, rmins, rmaxs = _z_planes(el)
    delta = _angle(el.attrib, "deltaphi")
    if delta <= 0 or delta >= g.FULL_TURN * (1 - EPSILON):
        delta = g.FULL_TURN
    _cross_section(zs, rmins, rmaxs, 1 / math.cos(0.5 * delta / sides))


def _cross_section(
    zs: Sequence[float], rmins: Sequence[float], rmaxs: Sequence[float], scale: float
) -> None:
    """Check the r-z outline as G4Polycone::Create and G4Polyhedra::Create do.

    The steps and their order are those of G4ReduciblePolygon, because the last
    one compares without a tolerance. An outline that only touches itself is fine.
    """
    outline = [(r * scale, z) for r, z in zip(rmins, zs, strict=True)][::-1]
    outline += [(r * scale, z) for r, z in zip(rmaxs, zs, strict=True)]
    following = [*outline[1:], outline[0]]
    area = 0.0
    for (a, b), (c, d) in zip(outline, following, strict=True):
        area += a * d - b * c
    area *= 0.5
    if abs(area) < TOLERANCE:
        raise _Rejected("its cross-section in r and z has no area or almost none")
    if area < 0:
        outline.reverse()
    if not _simplify(outline):
        raise _Rejected("its cross-section in r and z has fewer than 3 corners")
    if _crosses_itself(outline):
        raise _Rejected("its cross-section in r and z crosses itself")


def _simplify(outline: list[Point]) -> bool:
    """Remove repeated and collinear corners; False if fewer than 3 are left."""
    i = 0
    while i < len(outline):
        (a, b), (c, d) = outline[i], outline[(i + 1) % len(outline)]
        if abs(a - c) < TOLERANCE and abs(b - d) < TOLERANCE:
            if len(outline) <= 3:
                return False
            del outline[i]
        else:
            i += 1
    i = 0
    while i < len(outline):
        a, b = outline[i]
        c, d = outline[(i + 1) % len(outline)]
        da, db = c - a, d - b
        while True:
            c, d = outline[(i + 2) % len(outline)]
            dat, dbt = c - a, d - b
            if abs(dat * db - dbt * da) > TOLERANCE * TOLERANCE:
                break
            if len(outline) <= 3:
                return False
            after = (i + 1) % len(outline)
            del outline[after]
            if after < i:
                i -= 1
            da, db = dat, dbt
        i += 1
    return True


def _crosses_itself(outline: Sequence[Point]) -> bool:
    n = len(outline)
    for i in range(n - 1):
        a, b = outline[i]
        da1, db1 = outline[i + 1][0] - a, outline[i + 1][1] - b
        for j in range(i + 2, n):
            c, d = outline[j]
            e, h = outline[(j + 1) % n]
            da2, db2 = e - c, h - d
            a12, b12 = c - a, d - b
            determinant = da1 * db2 - db1 * da2
            if determinant == 0:
                continue
            if (
                0 < (a12 * db2 - b12 * da2) / determinant < 1
                and 0 < -(da1 * b12 - db1 * a12) / determinant < 1
            ):
                return True
    return False


def _xtru(el: ET.Element) -> None:
    corners = [
        (_length_of(v, "x", el), _length_of(v, "y", el))
        for v in g.children(el, "twoDimVertex")
    ]
    zs = [_length_of(s, "zPosition", el) for s in g.children(el, "section")]
    if len(corners) < 3:
        raise _Rejected("it needs at least three twoDimVertex elements")
    if len(zs) < 2:
        raise _Rejected("it needs at least two sections")
    # Geant4 ignores zOrder.
    if any(high - low < 0.5 * TOLERANCE for low, high in zip(zs, zs[1:], strict=False)):
        raise _Rejected("its sections are not written in the order of increasing z")
    corners = _distinct_corners(corners)
    if len(corners) < 3:
        raise _Rejected("the corners of its outline are on one line or nearly so")
    if len(corners) == 4:
        turns = [_turn(*(corners[(i + k) % 4] for k in range(3))) for i in range(4)]
        if min(turns) < 0 < max(turns):
            raise _Rejected(
                "its outline has four corners and is concave or crosses itself. "
                "Geant4 accepts concave outlines only with five or more corners"
            )


def _turn(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _distinct_corners(corners: Sequence[Point]) -> list[Point]:
    """Leave out repeated and collinear corners, like
    G4GeomTools::RemoveRedundantVertices."""
    n = len(corners)
    kept = [True] * n
    tolerance = 2 * TOLERANCE
    for i in range(n):
        before = next(j % n for j in range(i - 1, i - n - 1, -1) if kept[j % n])
        after = next(j % n for j in range(i + 1, i + n + 1) if kept[j % n])
        if before == after:
            break
        a, b, c = corners[before], corners[i], corners[after]
        sides = math.dist(a, b), math.dist(b, c), math.dist(c, a)
        if min(sides) <= tolerance or abs(_turn(a, b, c)) / 2 <= tolerance * max(sides):
            kept[i] = False
    return [corner for corner, keep in zip(corners, kept, strict=True) if keep]


def _length_of(part: ET.Element, key: str, solid: ET.Element) -> float:
    unit = solid.get("lunit") or solid.get("unit")
    return g.f(part.attrib, key) * g.LEN_UNITS.get(unit, 1.0)


def _minus(a: Sequence[float], b: Sequence[float]) -> g.Vec3:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _cross(a: g.Vec3, b: g.Vec3) -> g.Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


_CHECKS: dict[str, Callable[[ET.Element], None]] = {
    "box": _box,
    "tube": _tube,
    "cutTube": _cut_tube,
    "cone": _cone,
    "torus": _torus,
    "sphere": _sphere,
    "orb": _orb,
    "ellipsoid": _ellipsoid,
    "eltube": _eltube,
    "trd": _trd,
    "trap": _trap,
    "para": _para,
    "polycone": _polycone,
    "polyhedra": _polyhedra,
    "xtru": _xtru,
}


# The numbers that Geant4's GDML reader takes from the elements of a solid. It never
# looks at the others. Solids that only pyg4ometry can mesh are not listed.
_VECTOR = "x y z"
_READ = {
    "box": "x y z",
    "cone": "rmin1 rmax1 rmin2 rmax2 z startphi deltaphi",
    "cutTube": "rmin rmax z startphi deltaphi lowX lowY lowZ highX highY highZ",
    "ellipsoid": "ax by cz zcut1 zcut2",
    "eltube": "dx dy dz",
    "orb": "r",
    "para": "x y z alpha theta phi",
    "polycone": "startphi deltaphi",
    "polyhedra": "startphi deltaphi numsides",
    "sphere": "rmin rmax startphi deltaphi starttheta deltatheta",
    "torus": "rmin rmax rtor startphi deltaphi",
    "trap": "z theta phi y1 x1 x2 alpha1 y2 x3 x4 alpha2",
    "trd": "x1 x2 y1 y2 z",
    "tube": "rmin rmax z startphi deltaphi",
    # Without numbers of their own
    **dict.fromkeys(("union", "subtraction", "intersection", "first", "second"), ""),
    **dict.fromkeys(("multiUnion", "multiUnionNode", "scaledSolid", "xtru"), ""),
    **dict.fromkeys(("tet", "tessellated", "triangular", "quadrangular"), ""),
    # Parts of solids. Geant4 does not read zOrder.
    "section": "zPosition xOffset yOffset scalingFactor",
    "twoDimVertex": "x y",
    "zplane": "rmin rmax z",
    "position": _VECTOR,
    "rotation": _VECTOR,
    "scale": _VECTOR,
    "firstposition": _VECTOR,
    "firstrotation": _VECTOR,
}
_READ_KEYS = {tag: frozenset(keys.split()) for tag, keys in _READ.items()}


def is_read(tag: str, key: str) -> bool:
    """Whether Geant4 reads the number ``key`` of an element in a solid. In an
    element that is not listed all count as read, so that no problem is missed."""
    return tag not in _READ_KEYS or key in _READ_KEYS[tag]


def rejection(el: ET.Element, positions: Mapping[str, ET.Element]) -> str | None:
    """Why Geant4 cannot load this solid, or None if it can. All its numbers must
    have been evaluated."""
    kind = g.tag_name(el)
    try:
        if kind == "tet":
            _tet(el, positions)
        elif kind in _CHECKS:
            _CHECKS[kind](el)
    except _Rejected as exc:
        return str(exc)
    return None
