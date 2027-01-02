"""GDML scene graph, primitive meshing, and shared geometry helpers."""

from __future__ import annotations

import base64
import hashlib
import math
import re
import sys
import xml.etree.ElementTree as ET
from array import array
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _distribution_version
from pathlib import Path
from typing import NamedTuple, TypedDict, cast

from . import __version__, csg, loops, placements, solid_checks, xmlfile
from .expressions import MatrixValues, evaluate_expression, plain_number
from .feature_edges import feature_edge_masks
from .units import ANGLE_UNITS, LEN_UNITS, PREDEFINED, QUANTITY_UNITS

Vec3 = tuple[float, float, float]
Mat4 = list[list[float]]
Triangle = tuple[Vec3, Vec3, Vec3]

BACKENDS = ("python", "pyg4ometry", "auto")
BACKEND_HELP = (
    "Solid mesher: 'python' is built in, 'pyg4ometry' needs that "
    "package; 'auto' is the same as 'python'"
)
QUALITY_SEGMENTS = {"fast": 12, "medium": 24, "high": 48}
# Matches ROOT Explorer's limit: deep enough for real detectors, shallow
# enough to fail with an actionable error well before the Python call stack.
MAX_NESTING_DEPTH = 256
# Largest sum of deviations from 1 or -1 that Geant4 accepts in a reflection.
SCALE_TOLERANCE = 1e-8
BOOLEAN_SOLIDS = frozenset({"union", "subtraction", "intersection"})
# Solids the Python backend meshes itself (mesh_solid_primitive).
PRIMITIVE_SOLIDS = frozenset(
    {
        "box",
        "tube",
        "cutTube",
        "xtru",
        "eltube",
        "cone",
        "trd",
        "trap",
        "para",
        "polycone",
        "polyhedra",
        "torus",
        "sphere",
        "orb",
        "ellipsoid",
        "tet",
        "tessellated",
    }
)

# Declarations left after normalization have unknown contents.
UNSUPPORTED_DAUGHTERS = {"replicavol", "paramvol", "divisionvol", "file", "loop"}
# Replicas and divisions fill their mother, which is therefore still drawn as
# an approximation; parameterised, external and looped daughters make it a
# container.
CONTAINER_DAUGHTERS = {"paramvol", "file", "loop"}
# Numeric attributes that may hold a GDML expression instead of a literal
# number; every other key (name, ref, unit, material, ...) is left alone.
NUMERIC_EXPRESSION_KEYS = {
    "x",
    "y",
    "z",
    "rmin",
    "rmax",
    "rmin1",
    "rmax1",
    "rmin2",
    "rmax2",
    "startphi",
    "deltaphi",
    "lowX",
    "lowY",
    "lowZ",
    "highX",
    "highY",
    "highZ",
    "dx",
    "dy",
    "dz",
    "theta",
    "phi",
    "alpha1",
    "alpha2",
    "x1",
    "x2",
    "x3",
    "x4",
    "y1",
    "y2",
    "rtor",
    "numsides",
    "r",
    "starttheta",
    "deltatheta",
    "alpha",
    "ax",
    "by",
    "cz",
    "zcut1",
    "zcut2",
}
_EXTRA_KEYS = {
    "section": {"scalingFactor", "xOffset", "yOffset", "zPosition"},
    # Solids that only pyg4ometry can mesh
    "arb8": {f"v{corner}{axis}" for corner in range(1, 9) for axis in "xy"},
    "elcone": {"zmax", "zcut"},
    "hype": {"inst", "outst"},
    "paraboloid": {"rlo", "rhi"},
    "reflectedSolid": {"sx", "sy", "sz", "rx", "ry", "rz"},
    "twistedbox": {"PhiTwist"},
    "twistedtrap": {"PhiTwist", "Theta", "Phi", "Alph"},
    "twistedtrd": {"PhiTwist"},
    "twistedtubs": {"twistedangle", "totphi", "nseg", "zlen", "negativeEndz"}
    | {"positiveEndz", "endinnerrad", "endouterrad", "midinnerrad", "midouterrad"},
    "direction": {"rho"},
    "width": {"value"},
    "offset": {"value"},
    "replicavol": {"number"},
    "divisionvol": {"number", "width", "offset"},
    "paramvol": {"ncopies"},
    "parameters": {"number"},
    "physvol": {"copynumber"},
}


class FileScope(NamedTuple):
    """The names that expressions and materials of one file can use."""

    constants: dict[str, float]
    matrices: MatrixValues
    materials: list[ET.Element]  # the <materials> sections


def shorten(text: str, limit: int = 80) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}... ({len(text):,} characters)"


def quoted(value: str | None, limit: int = 80) -> str:
    """A value from the GDML file for use in a message. Only the start of a long
    one: it can be the text of a whole included file, and exported pages and
    reports hold the messages."""
    if value is None or len(value) <= limit:
        return repr(value)
    return f"{value[:limit]!r}... ({len(value):,} characters)"


MATERIAL_COLORS = {
    "Material_ECAL": (55, 130, 245, 185),
    "Material_HCAL": (235, 150, 35, 190),
    "G4_Si": (80, 195, 120, 220),
    "G4_Fe": (160, 165, 175, 225),
    "Galactic": (220, 230, 255, 18),
}


def tag_name(el: ET.Element | str) -> str:
    tag = el.tag if isinstance(el, ET.Element) else el
    return tag.rsplit("}", 1)[-1]


def child(el: ET.Element, name: str) -> ET.Element | None:
    for item in list(el):
        if tag_name(item) == name:
            return item
    return None


def children(el: ET.Element, name: str) -> list[ET.Element]:
    """All children with this tag. A file can have several sections of each kind,
    which Geant4 reads in document order."""
    return [item for item in list(el) if tag_name(item) == name]


def numeric_keys(el: ET.Element) -> set[str]:
    """The attributes of an element that hold a number or an expression."""
    keys = NUMERIC_EXPRESSION_KEYS.intersection(el.attrib)
    extra = _EXTRA_KEYS.get(tag_name(el))
    if extra:
        keys.update(extra.intersection(el.attrib))
    return keys


@dataclass(frozen=True)
class Setups:
    """The worlds named in the <setup> elements of a file, and which one is used."""

    # Pairs of setup name and world. None if no setup names a world.
    used: tuple[str, str] | None
    # Without those that have an empty world.
    others: tuple[tuple[str, str], ...]
    # Whether Geant4 finds this world too. It takes the setup named "Default", or
    # the only one whatever its name is. The last world of a name replaces the
    # others, and setups without a world do not count.
    found_by_geant4: bool

    @classmethod
    def read(cls, root: ET.Element) -> Setups:
        named = [
            (setup.get("name", ""), world.get("ref", ""))
            for setup in children(root, "setup")
            for world in children(setup, "world")
        ]
        worlds = dict(named)
        if not worlds:
            return cls(None, (), False)
        name = "Default" if "Default" in worlds else next(iter(worlds))
        used = (name, worlds[name])
        others = tuple(p for p in dict.fromkeys(named) if p != used and p[1])
        return cls(used, others, name == "Default" or len(worlds) == 1)

    @cached_property
    def _shared_names(self) -> set[str]:
        """Names of several worlds that differ only in the address."""
        pairs = (*self.others, self.used) if self.used else ()
        count = Counter(semantic_name(world) for world in {w for _, w in pairs})
        return {name for name, number in count.items() if number > 1}

    def _plain(self, world: str, prefix: str) -> str:
        """A world for a message, without the prefix of an external file. It keeps the
        address that Geant4 appended only if another world has the same name."""
        name = semantic_name(world)
        if name in self._shared_names:
            name = world
        return quoted(name.removeprefix(prefix))

    def used_text(self, prefix: str) -> str:
        assert self.used is not None
        setup, world = self.used
        return f"{self._plain(world, prefix)} from setup {quoted(setup)}"

    def others_text(self, prefix: str) -> str:
        # A file can have thousands of setups.
        first = self.others[:5]
        shown = [f"{self._plain(w, prefix)} from {quoted(s)}" for s, w in first]
        if len(self.others) > 5:
            shown.append(f"{len(self.others) - 5} more")
        return ", ".join(shown)

    def missing_text(self, world: str, prefix: str = "") -> str:
        """Why there is no world, if no volume has the name of the one used."""
        if self.used is None:
            return f"World volume {quoted(world.removeprefix(prefix))} was not found"
        setup, world = self.used
        name = world.removeprefix(prefix)
        if name:
            text = f"World volume {quoted(name)} of setup {quoted(setup)} was not found"
        else:
            text = f"Setup {quoted(setup)} does not say which volume is the world"
        if self.others:
            text += f"; other worlds in <setup>: {self.others_text(prefix)}"
        return text


def f(attrs: Mapping[str, str], key: str, default: float = 0.0) -> float:
    value = plain_number(attrs[key]) if key in attrs else None
    return default if value is None else value


def length(attrs: dict[str, str], key: str, default: float = 0.0) -> float:
    return f(attrs, key, default) * LEN_UNITS.get(
        attrs.get("lunit") or attrs.get("unit"), 1.0
    )


def angle(attrs: dict[str, str], key: str, default_deg: float = 0.0) -> float:
    """Return an angle in radians.

    A missing or unparseable attribute uses ``default_deg`` degrees; a present
    value without an aunit/unit falls back to radians, per the GDML schema.
    """
    value = plain_number(attrs[key]) if key in attrs else None
    if value is None:
        return math.radians(default_deg)
    return value * ANGLE_UNITS.get(attrs.get("aunit") or attrs.get("unit"), 1.0)


def identity() -> Mat4:
    return [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]


def matmul(a: Mat4, b: Mat4) -> Mat4:
    out = [[0.0] * 4 for _ in range(4)]
    for i in range(4):
        for k in range(4):
            aik = a[i][k]
            if aik:
                for j in range(4):
                    out[i][j] += aik * b[k][j]
    return out


def translate(x: float, y: float, z: float) -> Mat4:
    m = identity()
    m[0][3], m[1][3], m[2][3] = x, y, z
    return m


def rot_x(a: float) -> Mat4:
    c, s = math.cos(a), math.sin(a)
    return [[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1]]


def rot_y(a: float) -> Mat4:
    c, s = math.cos(a), math.sin(a)
    return [[c, 0, s, 0], [0, 1, 0, 0], [-s, 0, c, 0], [0, 0, 0, 1]]


def rot_z(a: float) -> Mat4:
    c, s = math.cos(a), math.sin(a)
    return [[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]


def euler_xyz(rx: float, ry: float, rz: float) -> Mat4:
    return matmul(rot_z(rz), matmul(rot_y(ry), rot_x(rx)))


# The stretch of an assembly whose daughters keep their positions.
UNSTRETCHED = identity()


def stretched(stretch: Mat4, local: Mat4) -> tuple[Mat4, Mat4]:
    """Move a daughter of a stretched assembly without resizing it. Returns its
    transform and, for a nested assembly, the stretch in its own frame."""
    if stretch is UNSTRETCHED:
        return local, UNSTRETCHED
    x, y, z = (row[3] for row in local[:3])
    turn = [[*row[:3], 0.0] for row in local[:3]] + [[0.0, 0.0, 0.0, 1.0]]
    inverse = [list(column) for column in zip(*turn, strict=True)]
    moved = translate(*transform_point(stretch, (x, y, z)))
    return matmul(moved, turn), matmul(inverse, matmul(stretch, turn))


def transform_point(m: Mat4, p: Vec3) -> Vec3:
    x, y, z = p
    return (
        m[0][0] * x + m[0][1] * y + m[0][2] * z + m[0][3],
        m[1][0] * x + m[1][1] * y + m[1][2] * z + m[1][3],
        m[2][0] * x + m[2][1] * y + m[2][2] * z + m[2][3],
    )


def transform_mesh(tris: list[Triangle], m: Mat4) -> list[Triangle]:
    return [
        (transform_point(m, a), transform_point(m, b), transform_point(m, c))
        for a, b, c in tris
    ]


def parse_vec(el: ET.Element | None, unit_map: dict[str | None, float]) -> Vec3:
    if el is None:
        return (0.0, 0.0, 0.0)
    unit = unit_map.get(el.attrib.get("unit"), 1.0)
    return (
        f(el.attrib, "x") * unit,
        f(el.attrib, "y") * unit,
        f(el.attrib, "z") * unit,
    )


def parse_scale(el: ET.Element | None) -> Vec3:
    if el is None:
        return (1.0, 1.0, 1.0)
    # Geant4 accepts a unit of any kind here, and multiplies by it. It ignores the
    # unit of a named scale, which _parse_local() removes.
    unit = QUANTITY_UNITS.get(el.attrib.get("unit"), 1.0)
    x, y, z = (f(el.attrib, axis, 1.0) * unit for axis in "xyz")
    return (x, y, z)


def scale_signs(scale: Vec3) -> Vec3:
    """The part of a placement's scale that Geant4 uses for the volume."""
    x, y, z = (-1.0 if v < 0 else 1.0 for v in scale)
    return (x, y, z)


def is_reflection_scale(scale: Vec3) -> bool:
    """Whether every component is 1 or -1, with Geant4's tolerance for
    reflections (G4ReflectionFactory::CheckScale)."""
    return sum(abs(abs(v) - 1) for v in scale) <= SCALE_TOLERANCE


def scale_handedness(scale: Vec3) -> int:
    """-1 for a reflection, otherwise 1; 0 if a component is 0 or not a number."""
    product = scale[0] * scale[1] * scale[2]
    return (product > 0) - (product < 0)


def _components(vector: Vec3) -> str:
    return ", ".join(f"{v:.12g}" for v in vector)


def assembly_stretch(scale: Vec3) -> Mat4:
    """How far a scaled assembly moves its daughters apart, if at all."""
    if is_reflection_scale(scale):
        return UNSTRETCHED
    x, y, z = (abs(v) if v and math.isfinite(v) else 1.0 for v in scale)
    return scale_matrix(x, y, z)


def scale_matrix(sx: float, sy: float, sz: float) -> Mat4:
    m = identity()
    m[0][0], m[1][1], m[2][2] = sx, sy, sz
    return m


def transform_element(
    parent: ET.Element, tag: str, definitions: dict[str, ET.Element] | None = None
) -> ET.Element | None:
    """Resolve an inline or named transform; never silently ignore a broken reference."""
    inline = child(parent, tag)
    if inline is not None:
        return inline
    reference = child(parent, f"{tag}ref")
    if reference is None:
        return None
    name = reference.attrib.get("ref", "")
    if definitions is None or name not in definitions:
        raise ValueError(f"Missing GDML {tag} reference: {name}")
    return definitions[name]


def placement_matrix(
    physvol: ET.Element,
    positions: dict[str, ET.Element] | None = None,
    rotations: dict[str, ET.Element] | None = None,
    scales: dict[str, ET.Element] | None = None,
) -> Mat4:
    """Return the transform that places a daughter volume in its mother.

    Like Geant4's GDML reader (G4GDMLReadStructure::PhysvolRead), the placement
    uses the inverse of the rotation matrix built from the x, y and z angles: a
    physvol rotation describes the rotation of the daughter's frame, so the
    volume itself is turned the opposite way. Boolean operands are different
    and use the rotation as given (see GDMLSceneBuilder.solid_mesh). An
    optional reflection, a scale such as x = -1, is applied before the
    rotation. Geant4 never resizes a volume, so only the signs of the scale
    count; GDMLSceneBuilder.check_scales() reports other values.
    """
    pos = parse_vec(transform_element(physvol, "position", positions), LEN_UNITS)
    rx, ry, rz = parse_vec(
        transform_element(physvol, "rotation", rotations), ANGLE_UNITS
    )
    sx, sy, sz = scale_signs(parse_scale(transform_element(physvol, "scale", scales)))
    # (Rz Ry Rx)^-1 = Rx(-x) Ry(-y) Rz(-z)
    inverse_rotation = matmul(rot_x(-rx), matmul(rot_y(-ry), rot_z(-rz)))
    scale = scale_matrix(sx, sy, sz)
    return matmul(translate(*pos), matmul(inverse_rotation, scale))


def add_tri(tris: list[Triangle], a: Vec3, b: Vec3, c: Vec3) -> None:
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    if nx * nx + ny * ny + nz * nz > 1e-16:
        tris.append((a, b, c))


def add_quad(tris: list[Triangle], a: Vec3, b: Vec3, c: Vec3, d: Vec3) -> None:
    add_tri(tris, a, b, c)
    add_tri(tris, a, c, d)


def signed_volume(tris: Sequence[Triangle]) -> float:
    """Volume enclosed by a closed triangle surface (divergence theorem).

    Positive when the triangles wind counter-clockwise seen from outside,
    which is the orientation every primitive mesher below produces and the
    Boolean mesher (csg.py) relies on to tell inside from outside.
    """
    total = 0.0
    for a, b, c in tris:
        total += (
            a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0])
        )
    return total / 6.0


def has_volume(tris: Sequence[Triangle], solid: ET.Element | None = None) -> bool:
    """Whether the mesh of a solid is more than a flat sheet or, for a solid with
    radii, a shell without thickness.

    The enclosed volume does not tell: Geant4 loads cones whose surfaces cross, so
    that parts of it cancel, and tessellated solids with badly wound facets.
    """
    return bool(tris) and not (solid is not None and _is_shell(solid) or _is_flat(tris))


def _is_flat(tris: Sequence[Triangle]) -> bool:
    """Whether all corners are in the plane of the largest triangle, except for the
    rounding of the coordinates."""

    def minus(p: Vec3, q: Vec3) -> Vec3:
        return p[0] - q[0], p[1] - q[1], p[2] - q[2]

    def cross(p: Vec3, q: Vec3) -> Vec3:
        return (
            p[1] * q[2] - p[2] * q[1],
            p[2] * q[0] - p[0] * q[2],
            p[0] * q[1] - p[1] * q[0],
        )

    def dot(p: Vec3, q: Vec3) -> float:
        return p[0] * q[0] + p[1] * q[1] + p[2] * q[2]

    def area(tri: Triangle) -> float:
        n = cross(minus(tri[1], tri[0]), minus(tri[2], tri[0]))
        return dot(n, n)

    a, b, c = max(tris, key=area)
    # Start at the corner opposite the longest side, which cancels the least.
    a, b, c = max(
        ((a, b, c), (b, c, a), (c, a, b)), key=lambda t: math.dist(t[1], t[2])
    )
    u, v = minus(b, a), minus(c, a)
    n = cross(u, v)
    n2 = dot(n, n)
    corners = {p for tri in tris for p in tri}
    rounding = 8 * 2.0**-52 * max(abs(x) for p in corners for x in p)
    if math.sqrt(n2) <= 2 * rounding * math.dist(b, c):
        return True  # even the largest triangle is only a line
    for p in corners:
        d = minus(p, a)
        # In the plane, p is a + s*u + t*v. Far from the triangle, the rounding of
        # its corners tilts the plane more.
        s, t = dot(cross(d, v), n) / n2, dot(cross(u, d), n) / n2
        reach = 1 + abs(1 - s - t) + abs(s) + abs(t)
        if abs(dot(d, n)) > rounding * reach * math.sqrt(n2):
            return False
    return True


def _is_shell(solid: ET.Element) -> bool:
    """Whether the inner and outer radii of a solid are the same everywhere."""
    if tag_name(solid) == "cone":
        pairs = [("rmin1", "rmax1"), ("rmin2", "rmax2")]
        parts = [solid.attrib]
    else:
        pairs = [("rmin", "rmax")]
        parts = [plane.attrib for plane in children(solid, "zplane")]
        if tag_name(solid) in {"tube", "cutTube", "torus"}:
            parts = [solid.attrib]
    return bool(parts) and all(
        f(attrs, inner) == f(attrs, outer) for attrs in parts for inner, outer in pairs
    )


def orient_outward(tris: list[Triangle]) -> list[Triangle]:
    """Flip a consistently wound closed surface that faces inwards.

    Profiles given in descending z or with a negative deltaphi are meshed
    with the same code as ascending ones, which winds them inside out.
    """
    if signed_volume(tris) < 0:
        return [(a, c, b) for a, b, c in tris]
    return tris


FULL_TURN = 2 * math.pi
PHI_SWEPT_SOLIDS = {
    "tube",
    "cutTube",
    "cone",
    "polycone",
    "polyhedra",
    "torus",
    "sphere",
}


def _positive_sweep(start: float, delta: float) -> tuple[float, float]:
    """Return an equivalent (start, delta) with 0 <= delta <= a full turn. A turn
    that is only rounded down, such as 6.28318 rad, becomes a full one."""
    if delta < 0:
        start, delta = start + delta, -delta
    return start, FULL_TURN if delta > FULL_TURN * (1 - 1e-5) else delta


def _phi_sweep(attrs: dict[str, str], kind: str) -> tuple[float, float]:
    start, delta = angle(attrs, "startphi"), angle(attrs, "deltaphi", 360)
    if delta <= 0 and kind in {"polycone", "polyhedra"}:
        delta = FULL_TURN  # as in Geant4
    return _positive_sweep(start, delta)


def angle_problem(el: ET.Element) -> str | None:
    """What is unusual about a swept solid's angles and how it is drawn. Angles
    that are only rounded, such as 6.2832 rad, are fine. Angles that Geant4
    rejects are found by solid_checks."""
    kind, attrs = tag_name(el), el.attrib
    if kind not in PHI_SWEPT_SOLIDS:
        return None
    delta = angle(attrs, "deltaphi", 360)
    written = f"deltaphi is {math.degrees(delta):g} degrees"
    if delta > FULL_TURN * 1.001:
        return f"{written}; drawn as a full turn, as in Geant4"
    if delta <= 0 and kind in {"polycone", "polyhedra"}:
        return f"{written}; drawn as a full turn, as in Geant4"
    if kind != "sphere":
        return None
    start, delta = angle(attrs, "starttheta"), angle(attrs, "deltatheta", 180)
    written = (
        f"theta goes from {math.degrees(start):g} to "
        f"{math.degrees(start + delta):g} degrees"
    )
    if start + delta > math.pi * 1.001:
        return f"{written}; drawn up to 180, as in Geant4"
    return None


def mesh_tube_like(
    rmin0: float,
    rmax0: float,
    rmin1: float,
    rmax1: float,
    zlen: float,
    start: float,
    delta: float,
    segments: int,
    low_plane: Vec3 | None = None,
    high_plane: Vec3 | None = None,
) -> list[Triangle]:
    if zlen <= 0 or max(rmax0, rmax1) <= 0:
        return []
    start, delta = _positive_sweep(start, delta)
    if delta == 0:
        return []
    frac = delta / FULL_TURN
    n = max(3, int(math.ceil(segments * frac)))
    full = delta == FULL_TURN
    phis = [start + delta * i / n for i in range(n + 1)]
    z0, z1 = -zlen / 2.0, zlen / 2.0

    def z_at(base: float, plane: Vec3 | None, x: float, y: float) -> float:
        if plane is None or abs(plane[2]) < 1e-12:
            return base
        return base - (plane[0] * x + plane[1] * y) / plane[2]

    lo_o: list[Vec3] = []
    hi_o: list[Vec3] = []
    lo_i: list[Vec3] = []
    hi_i: list[Vec3] = []
    for phi in phis:
        co, si = math.cos(phi), math.sin(phi)
        x, y = rmax0 * co, rmax0 * si
        lo_o.append((x, y, z_at(z0, low_plane, x, y)))
        x, y = rmax1 * co, rmax1 * si
        hi_o.append((x, y, z_at(z1, high_plane, x, y)))
        x, y = rmin0 * co, rmin0 * si
        lo_i.append((x, y, z_at(z0, low_plane, x, y)))
        x, y = rmin1 * co, rmin1 * si
        hi_i.append((x, y, z_at(z1, high_plane, x, y)))

    tris: list[Triangle] = []
    has_hole = max(rmin0, rmin1) > 1e-9
    lo_axis = (0.0, 0.0, z0)
    hi_axis = (0.0, 0.0, z1)
    for i in range(n):
        j = i + 1
        add_quad(tris, lo_o[i], lo_o[j], hi_o[j], hi_o[i])
        if has_hole:
            add_quad(tris, lo_i[j], lo_i[i], hi_i[i], hi_i[j])
            add_quad(tris, lo_i[i], lo_i[j], lo_o[j], lo_o[i])
            add_quad(tris, hi_i[j], hi_i[i], hi_o[i], hi_o[j])
        else:
            add_tri(tris, lo_axis, lo_o[j], lo_o[i])
            add_tri(tris, hi_axis, hi_o[i], hi_o[j])
    if not full:
        # Close the two phi faces of a segment; a solid segment's faces
        # reach the axis instead of the inner wall.
        first_in = (lo_i[0], hi_i[0]) if has_hole else (lo_axis, hi_axis)
        last_in = (lo_i[-1], hi_i[-1]) if has_hole else (lo_axis, hi_axis)
        add_quad(tris, first_in[0], lo_o[0], hi_o[0], first_in[1])
        add_quad(tris, lo_o[-1], last_in[0], last_in[1], hi_o[-1])
    return tris


def mesh_box(attrs: dict[str, str]) -> list[Triangle]:
    x, y, z = length(attrs, "x") / 2, length(attrs, "y") / 2, length(attrs, "z") / 2
    return _mesh_hexahedron(
        [
            (-x, -y, -z),
            (x, -y, -z),
            (-x, y, -z),
            (x, y, -z),
            (-x, -y, z),
            (x, -y, z),
            (-x, y, z),
            (x, y, z),
        ]
    )


def _mesh_revolved_profile(
    zs: Sequence[float],
    rmins: Sequence[float],
    rmaxs: Sequence[float],
    start: float,
    delta: float,
    n: int,
    radius_scale: float = 1.0,
) -> list[Triangle]:
    """Mesh a polycone/polyhedra from its z planes: the outer radii up the
    planes and the inner radii back down, swept through ``n`` steps."""
    return _mesh_revolved_loop(
        [(r * radius_scale, z) for r, z in zip(rmaxs, zs, strict=True)],
        [(r * radius_scale, z) for r, z in zip(rmins, zs, strict=True)],
        start,
        delta,
        n,
    )


def _mesh_revolved_loop(
    outer: Sequence[tuple[float, float]],
    inner: Sequence[tuple[float, float]],
    start: float,
    delta: float,
    n: int,
) -> list[Triangle]:
    """Sweep a closed (rho, z) cross-section through ``n`` azimuthal steps.

    ``outer`` and ``inner`` are matching point lists; the cross-section is
    one closed loop -- along the outer points, across to the last inner
    point, back along the inner points and across to the first outer point.
    Meshing every loop edge the same way keeps the winding consistent,
    including steps where adjacent points share a z value; points on the
    axis produce degenerate triangles that ``add_tri`` drops. Partial sweeps
    are closed by one quad per step between the inner and outer points at
    each end. The loop direction decides the winding;
    ``mesh_solid_primitive`` turns it outwards.
    """
    phis = [start + delta * i / n for i in range(n + 1)]
    cos_sin = [(math.cos(p), math.sin(p)) for p in phis]

    def ring(rho: float, z: float) -> list[Vec3]:
        return [(rho * c, rho * s, z) for c, s in cos_sin]

    outer_rings = [ring(rho, z) for rho, z in outer]
    inner_rings = [ring(rho, z) for rho, z in inner]
    loop = outer_rings + inner_rings[::-1]
    tris: list[Triangle] = []
    for k in range(len(loop)):
        ra, rb = loop[k], loop[(k + 1) % len(loop)]
        for i in range(n):
            add_quad(tris, ra[i], ra[i + 1], rb[i + 1], rb[i])
    if delta < FULL_TURN:
        o, m = outer_rings, inner_rings
        for k in range(len(outer) - 1):
            add_quad(tris, m[k][0], o[k][0], o[k + 1][0], m[k + 1][0])
            add_quad(tris, m[k + 1][n], o[k + 1][n], o[k][n], m[k][n])
    return tris


def _mesh_sphere(
    rmin: float,
    rmax: float,
    start: float,
    delta: float,
    theta_start: float,
    theta_delta: float,
    segments: int,
) -> list[Triangle]:
    """A spherical shell section, like G4Sphere: theta is measured from +z
    and the theta range is clipped to [0, pi]."""
    start, delta = _positive_sweep(start, delta)
    theta_start, theta_delta = _positive_sweep(theta_start, theta_delta)
    t0 = max(0.0, theta_start)
    t1 = min(math.pi, theta_start + theta_delta)
    if rmax <= 0 or rmin < 0 or rmin >= rmax or delta <= 0 or t1 <= t0:
        return []
    n = max(3, int(math.ceil(segments * delta / (2 * math.pi))))
    m = max(2, int(math.ceil(segments / 2 * (t1 - t0) / math.pi)))
    thetas = [t0 + (t1 - t0) * k / m for k in range(m + 1)]
    return _mesh_revolved_loop(
        [(rmax * math.sin(t), rmax * math.cos(t)) for t in thetas],
        [(rmin * math.sin(t), rmin * math.cos(t)) for t in thetas],
        start,
        delta,
        n,
    )


def _mesh_ellipsoid(attrs: dict[str, str], segments: int) -> list[Triangle]:
    """Like G4Ellipsoid: ax, by, cz are semi-axes; zcut1/zcut2 cut it below
    and above, both zero meaning uncut, and cuts beyond cz are clipped."""
    a, b, c = length(attrs, "ax"), length(attrs, "by"), length(attrs, "cz")
    low, high = length(attrs, "zcut1"), length(attrs, "zcut2")
    if low == 0 and high == 0:
        low, high = -c, c
    if min(a, b, c) <= 0 or low >= c or high <= -c or low >= high:
        return []
    low, high = max(low, -c), min(high, c)
    t0, t1 = math.acos(high / c), math.acos(low / c)
    m = max(2, int(math.ceil(segments / 2 * (t1 - t0) / math.pi)))
    # Unit sphere section with its cut caps flat (inner points on the axis),
    # stretched to the semi-axes; positive scaling keeps the winding.
    zs = [math.cos(t0 + (t1 - t0) * k / m) for k in range(m + 1)]
    zs[0], zs[-1] = high / c, low / c
    unit = _mesh_revolved_loop(
        [(math.sqrt(max(0.0, 1 - z * z)), z) for z in zs],
        [(0.0, z) for z in zs],
        0.0,
        2 * math.pi,
        max(3, segments),
    )

    def stretch(p: Vec3) -> Vec3:
        return (p[0] * a, p[1] * b, p[2] * c)

    return [(stretch(p), stretch(q), stretch(r)) for p, q, r in unit]


def _mesh_para(attrs: dict[str, str]) -> list[Triangle]:
    """Like G4GDMLReadSolids::ParaRead: x, y, z are full lengths; alpha
    shears x along y, theta/phi tilt the line joining the z face centres."""
    dx, dy, dz = length(attrs, "x") / 2, length(attrs, "y") / 2, length(attrs, "z") / 2
    if min(dx, dy, dz) <= 0:
        return []
    tan_alpha = math.tan(angle(attrs, "alpha"))
    theta, phi = angle(attrs, "theta"), angle(attrs, "phi")
    tx, ty = math.tan(theta) * math.cos(phi), math.tan(theta) * math.sin(phi)
    return _mesh_hexahedron(
        [
            (z * tx + y * tan_alpha + x, z * ty + y, z)
            for z in (-dz, dz)
            for y in (-dy, dy)
            for x in (-dx, dx)
        ]
    )


def _facet_vertices(
    facet: ET.Element, count: int, positions: Mapping[str, ET.Element]
) -> list[Vec3] | None:
    """A tet's or facet's vertices, like G4GDMLReadSolids: each names a
    <define> position (in its own unit) and is then scaled by the element's
    lunit. RELATIVE facets give later vertices as offsets from the first."""
    scale = LEN_UNITS.get(facet.get("lunit"), 1.0)
    points: list[Vec3] = []
    for i in range(1, count + 1):
        position = positions.get(facet.get(f"vertex{i}", ""))
        if position is None:
            return None
        x, y, z = parse_vec(position, LEN_UNITS)
        points.append((x * scale, y * scale, z * scale))
    if facet.get("type", "ABSOLUTE") == "RELATIVE":
        x0, y0, z0 = points[0]
        points[1:] = [(x0 + x, y0 + y, z0 + z) for x, y, z in points[1:]]
    return points


def _mesh_tet(el: ET.Element, positions: Mapping[str, ET.Element]) -> list[Triangle]:
    v = _facet_vertices(el, 4, positions)
    if v is None:
        return []
    tris: list[Triangle] = []
    for a, b, c in ((0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)):
        add_tri(tris, v[a], v[b], v[c])
    return tris if abs(signed_volume(tris)) > 1e-12 else []


def _mesh_tessellated(
    el: ET.Element, positions: Mapping[str, ET.Element]
) -> list[Triangle]:
    """Facets as given; Geant4 requires them anticlockwise seen from outside."""
    tris: list[Triangle] = []
    for facet in el:
        kind = tag_name(facet)
        count = {"triangular": 3, "quadrangular": 4}.get(kind)
        if count is None:
            continue
        v = _facet_vertices(facet, count, positions)
        if v is None:
            return []
        add_tri(tris, v[0], v[1], v[2])
        if count == 4:
            add_tri(tris, v[0], v[2], v[3])
    return tris


def _mesh_xtru(el: ET.Element) -> list[Triangle]:
    """Ear-clip a simple polygon once, then connect corresponding section edges."""
    unit = LEN_UNITS.get(el.get("lunit"), 1.0)
    try:
        polygon = [
            (float(v.attrib["x"]), float(v.attrib["y"]))
            for v in children(el, "twoDimVertex")
        ]
        rings: list[list[Vec3]] = []
        # Geant4 takes them in document order and does not read zOrder.
        for section in children(el, "section"):
            scale = float(section.get("scalingFactor", "1"))
            dx = float(section.get("xOffset", "0"))
            dy = float(section.get("yOffset", "0"))
            z = float(section.attrib["zPosition"]) * unit
            if len(polygon) < 3 or scale <= 0 or (rings and z <= rings[-1][0][2]):
                return []
            rings.append(
                [
                    ((x * scale + dx) * unit, (y * scale + dy) * unit, z)
                    for x, y in polygon
                ]
            )
    except (ValueError, KeyError):
        return []
    if len(rings) < 2:
        return []

    def cross(a: int, b: int, c: int) -> float:
        x, y = polygon[a]
        u, v = polygon[b]
        p, q = polygon[c]
        return (u - x) * (q - y) - (v - y) * (p - x)

    tris: list[Triangle] = []
    remaining = list(range(len(polygon)))
    if sum(cross(0, i - 1, i) for i in remaining) < 0:
        remaining.reverse()
    for lower, upper in zip(rings, rings[1:], strict=False):
        for i, b in enumerate(remaining):
            a = remaining[i - 1]
            add_quad(tris, lower[a], lower[b], upper[b], upper[a])
    while len(remaining) >= 3:
        for i, b in enumerate(remaining):
            a, c = remaining[i - 1], remaining[(i + 1) % len(remaining)]
            if cross(a, b, c) <= 0:
                continue
            if any(
                min(cross(a, b, p), cross(b, c, p), cross(c, a, p)) >= 0
                for p in remaining
                if p not in (a, b, c)
            ):
                continue
            add_tri(tris, rings[0][c], rings[0][b], rings[0][a])
            add_tri(tris, rings[-1][a], rings[-1][b], rings[-1][c])
            remaining.pop(i)
            break
        else:
            return []
    return tris


def mesh_solid_primitive(
    el: ET.Element,
    segments: int,
    positions: Mapping[str, ET.Element] | None = None,
) -> list[Triangle]:
    """Mesh one primitive GDML solid as a closed, outward-wound surface.

    ``positions`` maps <define> position names to their elements, for the
    solids whose vertices reference them (tet, tessellated).
    """
    tris = _mesh_primitive(el, segments, positions or {})
    return orient_outward(tris) if tris else tris


def _mesh_primitive(
    el: ET.Element, segments: int, positions: Mapping[str, ET.Element]
) -> list[Triangle]:
    attrs = el.attrib
    kind = tag_name(el)
    if kind == "sphere":
        return _mesh_sphere(
            length(attrs, "rmin"),
            length(attrs, "rmax"),
            angle(attrs, "startphi"),
            angle(attrs, "deltaphi", 360),
            angle(attrs, "starttheta"),
            angle(attrs, "deltatheta", 180),
            segments,
        )
    if kind == "orb":
        return _mesh_sphere(
            0.0, length(attrs, "r"), 0.0, 2 * math.pi, 0.0, math.pi, segments
        )
    if kind == "ellipsoid":
        return _mesh_ellipsoid(attrs, segments)
    if kind == "para":
        return _mesh_para(attrs)
    if kind == "tet":
        return _mesh_tet(el, positions)
    if kind == "tessellated":
        return _mesh_tessellated(el, positions)
    if kind == "xtru":
        return _mesh_xtru(el)
    if kind == "box":
        return mesh_box(attrs)
    if kind == "tube":
        return mesh_tube_like(
            length(attrs, "rmin"),
            length(attrs, "rmax"),
            length(attrs, "rmin"),
            length(attrs, "rmax"),
            length(attrs, "z"),
            angle(attrs, "startphi"),
            angle(attrs, "deltaphi", 360),
            segments,
        )
    if kind == "cutTube":
        low = (f(attrs, "lowX"), f(attrs, "lowY"), f(attrs, "lowZ", -1.0))
        high = (f(attrs, "highX"), f(attrs, "highY"), f(attrs, "highZ", 1.0))
        return mesh_tube_like(
            length(attrs, "rmin"),
            length(attrs, "rmax"),
            length(attrs, "rmin"),
            length(attrs, "rmax"),
            length(attrs, "z"),
            angle(attrs, "startphi"),
            angle(attrs, "deltaphi", 360),
            segments,
            low,
            high,
        )
    if kind == "eltube":
        # Like G4GDMLReadSolids::EltubeRead: dx and dy are the semi-axes and
        # dz the half-length, none of them halved. Mesh a unit-radius tube
        # and stretch it; positive scaling keeps the outward winding.
        dx, dy, dz = length(attrs, "dx"), length(attrs, "dy"), length(attrs, "dz")
        if min(dx, dy, dz) <= 0:
            return []
        unit = mesh_tube_like(0.0, 1.0, 0.0, 1.0, 2 * dz, 0.0, 2 * math.pi, segments)

        def stretch(p: Vec3) -> Vec3:
            return (p[0] * dx, p[1] * dy, p[2])

        return [(stretch(a), stretch(b), stretch(c)) for a, b, c in unit]
    if kind == "cone":
        return mesh_tube_like(
            length(attrs, "rmin1"),
            length(attrs, "rmax1"),
            length(attrs, "rmin2"),
            length(attrs, "rmax2"),
            length(attrs, "z"),
            angle(attrs, "startphi"),
            angle(attrs, "deltaphi", 360),
            segments,
        )
    if kind in {"polycone", "polyhedra"}:
        planes = [p for p in el if tag_name(p) == "zplane"]
        if len(planes) < 2:
            return []
        start, delta = _phi_sweep(attrs, kind)
        plane_unit = LEN_UNITS.get(attrs.get("lunit"), 1.0)
        zs: list[float] = []
        rmins: list[float] = []
        rmaxs: list[float] = []
        for plane in planes:
            zs.append(f(plane.attrib, "z") * plane_unit)
            rmins.append(f(plane.attrib, "rmin") * plane_unit)
            rmaxs.append(f(plane.attrib, "rmax") * plane_unit)
        if kind == "polyhedra":
            # Like G4Polyhedra, numsides counts the sides within deltaphi and
            # the radii are distances to the side faces, not to the corners.
            n = max(1, int(f(attrs, "numsides", 0)))
            radius_scale = 1.0 / math.cos(delta / (2 * n))
        else:
            n = max(3, int(math.ceil(segments * delta / FULL_TURN)))
            radius_scale = 1.0
        return _mesh_revolved_profile(zs, rmins, rmaxs, start, delta, n, radius_scale)
    if kind == "torus":
        major = length(attrs, "rtor")
        rmin, rmax = length(attrs, "rmin"), length(attrs, "rmax")
        start, delta = _phi_sweep(attrs, kind)
        if rmax <= 0 or delta <= 0:
            return []
        nphi = max(8, segments)
        ntheta = max(8, int(math.ceil(segments * delta / FULL_TURN)))
        torus_tris: list[Triangle] = []
        swept: dict[float, list[list[Vec3]]] = {}
        # Outer and inner swept surfaces, with end caps for partial toruses.
        # Walking the tube circle (j) then the sweep (i) winds a quad towards
        # the tube's centre line: right for the inner wall, reversed for the
        # outer one.
        for radius, reverse in ((rmax, True), *([(rmin, False)] if rmin > 0 else [])):
            torus_grid = [
                [
                    (
                        (major + radius * math.cos(2 * math.pi * j / nphi))
                        * math.cos(start + delta * i / ntheta),
                        (major + radius * math.cos(2 * math.pi * j / nphi))
                        * math.sin(start + delta * i / ntheta),
                        radius * math.sin(2 * math.pi * j / nphi),
                    )
                    for j in range(nphi + 1)
                ]
                for i in range(ntheta + 1)
            ]
            swept[radius] = torus_grid
            for i in range(ntheta):
                for j in range(nphi):
                    quad = (
                        torus_grid[i][j],
                        torus_grid[i][j + 1],
                        torus_grid[i + 1][j + 1],
                        torus_grid[i + 1][j],
                    )
                    add_quad(torus_tris, *(quad[::-1] if reverse else quad))
        if delta < FULL_TURN:
            outer_grid = swept[rmax]
            inner_grid = swept.get(rmin) if rmin > 0 else None
            for end in (0, ntheta):
                if inner_grid is None:
                    center = (
                        major * math.cos(start + delta * end / ntheta),
                        major * math.sin(start + delta * end / ntheta),
                        0.0,
                    )
                    for j in range(nphi):
                        if end == 0:
                            add_tri(
                                torus_tris,
                                center,
                                outer_grid[end][j],
                                outer_grid[end][j + 1],
                            )
                        else:
                            add_tri(
                                torus_tris,
                                center,
                                outer_grid[end][j + 1],
                                outer_grid[end][j],
                            )
                else:
                    for j in range(nphi):
                        torus_quad = (
                            inner_grid[end][j],
                            outer_grid[end][j],
                            outer_grid[end][j + 1],
                            inner_grid[end][j + 1],
                        )
                        add_quad(
                            torus_tris,
                            *(torus_quad if end == 0 else torus_quad[::-1]),
                        )
        return torus_tris
    if kind == "trd":
        # GDML gives full lengths; Geant4's reader halves them.
        dz = length(attrs, "z") / 2
        x1, x2 = length(attrs, "x1") / 2, length(attrs, "x2") / 2
        y1, y2 = length(attrs, "y1") / 2, length(attrs, "y2") / 2
        return _mesh_hexahedron(
            [
                (-x1, -y1, -dz),
                (x1, -y1, -dz),
                (-x1, y1, -dz),
                (x1, y1, -dz),
                (-x2, -y2, dz),
                (x2, -y2, dz),
                (-x2, y2, dz),
                (x2, y2, dz),
            ]
        )
    if kind == "trap":
        return _mesh_hexahedron(_trap_corners(attrs)) if length(attrs, "z") > 0 else []
    return []


def _trap_corners(attrs: dict[str, str]) -> list[Vec3]:
    # Like G4GDMLReadSolids::TrapRead: z, y1, y2 and x1..x4 are full
    # lengths. x1/x2 (x3/x4) are the widths at -y1/+y1 (-y2/+y2) of the
    # face at -z (+z); theta/phi tilt the line joining the face centres
    # and alpha1/alpha2 shear each face along x.
    dz = length(attrs, "z") / 2
    theta, phi = angle(attrs, "theta"), angle(attrs, "phi")
    cx, cy = (
        dz * math.tan(theta) * math.cos(phi),
        dz * math.tan(theta) * math.sin(phi),
    )
    vertices: list[Vec3] = []
    for z, xa, xb, yy, alpha in (
        (
            -dz,
            length(attrs, "x1"),
            length(attrs, "x2"),
            length(attrs, "y1") / 2,
            angle(attrs, "alpha1"),
        ),
        (
            dz,
            length(attrs, "x3"),
            length(attrs, "x4"),
            length(attrs, "y2") / 2,
            angle(attrs, "alpha2"),
        ),
    ):
        shiftx = (z / dz) * cx
        shifty = (z / dz) * cy
        for y, halfx in ((-yy, xa / 2), (yy, xb / 2)):
            sx = shiftx + y * math.tan(alpha)
            vertices.extend(((sx - halfx, y + shifty, z), (sx + halfx, y + shifty, z)))
    return vertices


def _mesh_hexahedron(v: Sequence[Vec3]) -> list[Triangle]:
    """Mesh eight corners ordered (-x,-y), (+x,-y), (-x,+y), (+x,+y) at -z,
    then the same at +z, with every face wound outwards."""
    tris: list[Triangle] = []
    for a, b, c, d in (
        (0, 2, 3, 1),  # -z
        (4, 5, 7, 6),  # +z
        (0, 1, 5, 4),  # -y
        (2, 6, 7, 3),  # +y
        (0, 4, 6, 2),  # -x
        (1, 3, 7, 5),  # +x
    ):
        add_quad(tris, v[a], v[b], v[c], v[d])
    return tris


def color_for_material(name: str) -> tuple[int, int, int, int]:
    for key, rgba in MATERIAL_COLORS.items():
        if name.startswith(key):
            return rgba
    h = 2166136261
    for ch in name:
        h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
    return (80 + (h & 127), 80 + ((h >> 8) & 127), 80 + ((h >> 16) & 127), 195)


def material_names(*sections: ET.Element) -> set[str]:
    """The materials defined in <materials> sections, without Geant4's address
    suffixes."""
    return {
        semantic_name(el.get("name", ""))
        for section in sections
        for el in section.iter()
        if tag_name(el) == "material"
    }


# At the end of a name. The copies of a replica, a division or a parameterised volume have
# their number after it: Cube0x78f900[0].
_ADDRESS = re.compile(r"0x[0-9a-fA-F]+(?=(?:\[\d+\])?(/|$))")


def semantic_name(name: str) -> str:
    """The name without the address that Geant4 appends."""
    if "0x" not in name:
        return name
    return _ADDRESS.sub(lambda found: found[0] if found[1] else "", name)


def semantic_path(path: str) -> str:
    """A placement path with Geant4-regenerated address suffixes stripped
    from every segment, for comparing placements across separate exports."""
    return _ADDRESS.sub("", path) if "0x" in path else path


# Geant4 cuts any hexadecimal number off. A real address is longer than an index such as in
# cell10x20: the lowest pages of the memory are never used.
_LONG_ADDRESS = re.compile(_ADDRESS.pattern.replace("+", "{5,}", 1))


def shown_name(name: str) -> str:
    """The name without an address, but with an index that only looks like one."""
    if "0x" not in name:
        return name
    return _LONG_ADDRESS.sub(lambda found: found[0] if found[1] else "", name)


def shown_path(path: str) -> str:
    """The same for every segment of a path."""
    return _LONG_ADDRESS.sub("", path) if "0x" in path else path


# Solid attributes solid_params() reads as lengths vs. angles; together this
# is exactly NUMERIC_EXPRESSION_KEYS, split by which unit conversion applies.
_SOLID_LENGTH_PARAM_KEYS = set(NUMERIC_EXPRESSION_KEYS)
_SOLID_ANGLE_PARAM_KEYS = {
    "startphi",
    "deltaphi",
    "starttheta",
    "deltatheta",
    "theta",
    "phi",
    "alpha",
    "alpha1",
    "alpha2",
}
_SOLID_LENGTH_PARAM_KEYS -= _SOLID_ANGLE_PARAM_KEYS | {"numsides"}
# Parts of solids whose lengths are in the unit of the solid, whatever they say.
_PARTS_WITHOUT_UNIT = {"zplane", "rzpoint", "twoDimVertex", "section"}


def solid_params(el: ET.Element) -> dict[str, float]:
    """A solid's own numeric attributes, normalized to mm/radians via the
    same length()/angle() unit conversion used to mesh it. Only attributes
    actually present on this element are included, so a box yields x/y/z
    while a tube also yields rmin/rmax/startphi/deltaphi, and a Boolean
    solid (no numeric attributes of its own) yields an empty dict."""
    attrs = el.attrib
    # In the order the GDML file declares them: iterating the key *sets* made
    # the order (and so the exported bytes) depend on the process's hash seed.
    params: dict[str, float] = {}
    for key in attrs:
        if key in _SOLID_LENGTH_PARAM_KEYS:
            params[key] = length(attrs, key)
        elif key in _SOLID_ANGLE_PARAM_KEYS:
            params[key] = angle(attrs, key)
        elif key == "numsides":
            params[key] = f(attrs, key)
    return params


class SolidInfo(TypedDict):
    """A solid's kind and own declared parameters, shared by every
    placement that references it -- built once per solid ref, not per
    placement. Used by standalone.py's placement inspector."""

    type: str
    params: dict[str, float]


def source_digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


# Version of the scene/manifest metadata layout. 1 is everything exported
# before issue #10 (no provenance block, no digests); 2 adds `provenance`
# and, for lazy exports, per-chunk digests.
SCHEMA_VERSION = 2


def backend_version(backend_name: str) -> str:
    """The tessellation backend's own version, recorded for provenance. The
    pure-Python backend is part of this package, so it reports the tool's."""
    if backend_name == "pyg4ometry":
        try:
            return _distribution_version("pyg4ometry")
        except PackageNotFoundError:
            return "unknown"
    return __version__


def little_endian_bytes(values: array) -> bytes:
    if sys.byteorder == "little":
        return values.tobytes()
    copied = array(values.typecode, values)
    copied.byteswap()
    return copied.tobytes()


@dataclass
class VolumeDef:
    name: str
    material: str
    solid: str
    element: ET.Element
    seq: int


# Severities that a --strict export can be told to fail on.
DIAGNOSTIC_SEVERITIES = ("error", "warning")
# Classifies *why* a diagnostic exists, independent of how serious it is:
# a GDML construct this backend does not implement, a reference that does
# not resolve, a configured object/vertex budget, a numeric expression that
# could not be evaluated, a solid that one backend could not mesh, or a
# well-formed solid whose geometry is degenerate (an empty Boolean result).
DIAGNOSTIC_CATEGORIES = (
    "unsupported",
    "reference",
    "budget",
    "numeric",
    "backend",
    "geometry",
)
# How each placement reached by traversal ended up in an export, so a report
# can separate geometry that is drawn, drawn approximately, could not be
# meshed, was left out by the export options, or was cut by a budget.
PLACEMENT_STATUSES = (
    "represented",
    "approximated",
    "notMeshed",
    "excluded",
    "truncated",
)


class CompletenessDict(TypedDict):
    placements: dict[str, int]
    knownPlacements: int
    knownPlacementsIsLowerBound: bool
    unexpandedConstructs: dict[str, int]
    # The file holds nothing but the world, which is therefore included
    # although the export options leave it out.
    worldOnly: bool
    complete: bool


# Both CLIs exit with this code for a --strict validation failure, distinct
# from their other documented exit codes (2: input not found, 3: requested
# backend unavailable, 4: lazy --reuse-assets failure).
STRICT_EXIT_CODE = 5


class DiagnosticDict(TypedDict):
    code: str
    severity: str
    category: str
    construct: str
    identifier: str
    backend: str
    message: str
    count: int


@dataclass
class Diagnostic:
    code: str
    severity: str
    category: str
    construct: str
    message: str
    identifier: str = ""
    backend: str = ""
    count: int = 1

    def as_dict(self) -> DiagnosticDict:
        return {
            "code": self.code,
            "severity": self.severity,
            "category": self.category,
            "construct": self.construct,
            "identifier": self.identifier,
            "backend": self.backend,
            "message": self.message,
            "count": self.count,
        }


class ObjectRecord(TypedDict):
    """What identifies one rendered placement, independent of where its
    vertices end up: the single-file scene and the lazy chunks both record
    exactly this (lazy in its placements asset), so the two modes describe
    the same placement identically."""

    id: int
    name: str
    semanticName: str
    volume: str
    semanticVolume: str
    material: str
    solid: str
    solidType: str
    bbox: list[float]
    path: str


class ObjectDict(ObjectRecord):
    """One rendered placement in the single-file scene, as recorded by
    ``add_volume()``: its record plus where its vertices are."""

    firstVertex: int
    vertexCount: int


def object_record(
    object_id: int,
    volume: VolumeDef,
    path: str,
    solid_type: str,
    lo: Sequence[float],
    hi: Sequence[float],
) -> ObjectRecord:
    leaf = path.rsplit("/", 1)[-1]
    return {
        "id": object_id,
        "name": leaf,
        "semanticName": shown_name(leaf),
        "volume": volume.name,
        "semanticVolume": shown_name(volume.name),
        "material": volume.material or "(none)",
        "solid": volume.solid,
        "solidType": solid_type,
        "bbox": [*lo, *hi],
        "path": path,
    }


@dataclass
class Scene:
    positions: list[float] = field(default_factory=list)
    colors: list[int] = field(default_factory=list)
    ids: list[int] = field(default_factory=list)
    feature_edges: bytearray = field(default_factory=bytearray)
    objects: list[ObjectDict] = field(default_factory=list)
    diagnostics: dict[tuple[str, str, str], Diagnostic] = field(default_factory=dict)
    bbox_min: list[float] = field(default_factory=lambda: [float("inf")] * 3)
    bbox_max: list[float] = field(default_factory=lambda: [float("-inf")] * 3)

    def diagnose(
        self,
        code: str,
        severity: str,
        category: str,
        construct: str,
        message: str,
        identifier: str = "",
        backend: str = "",
    ) -> None:
        """Record a diagnostic, aggregating repeats of the same code/construct/
        identifier into a single entry with an occurrence count."""
        key = (code, construct, identifier)
        existing = self.diagnostics.get(key)
        if existing is not None:
            existing.count += 1
            return
        self.diagnostics[key] = Diagnostic(
            code=code,
            severity=severity,
            category=category,
            construct=construct,
            message=message,
            identifier=identifier,
            backend=backend,
        )

    @property
    def warning_messages(self) -> list[str]:
        """Human-readable messages, one per distinct diagnostic (no counts)."""
        return [d.message for d in self.diagnostics.values()]


def format_warnings(diagnostics: dict[tuple[str, str, str], Diagnostic]) -> list[str]:
    """The pre-existing human-readable ``meta.warnings`` shape: one line per
    distinct diagnostic, annotated with a repeat count above one."""
    return [
        f"{d.message} (x{d.count})" if d.count > 1 else d.message
        for d in sorted(diagnostics.values(), key=lambda d: d.message)
    ]


def format_completeness(completeness: CompletenessDict) -> list[str]:
    """CLI lines summarising ``GDMLSceneBuilder.completeness()``.

    Counts are placements, not volume or material: a placement of a large
    yoke and of a small sensor each count once.
    """
    counts = completeness["placements"]
    known = completeness["knownPlacements"]
    bound = "at least " if completeness["knownPlacementsIsLowerBound"] else ""
    drawn = counts["represented"] + counts["approximated"]
    lines = [
        f"Completeness: drew {drawn:,} of {bound}{known:,} placements"
        + (" (complete)" if completeness["complete"] else "")
    ]
    details = [
        ("approximated", "drawn with an approximated solid"),
        ("notMeshed", "not drawn: solid could not be meshed"),
        ("excluded", "not drawn by choice: containers/world (export options)"),
        ("truncated", "not drawn: object/vertex budget reached"),
    ]
    for key, label in details:
        if counts[key]:
            lines.append(f"  {counts[key]:,} {label}")
    if completeness["worldOnly"]:
        lines.append("  the world is the only volume, so it is included")
    for tag, count in completeness["unexpandedConstructs"].items():
        lines.append(f"  {count:,} unexpanded <{tag}> daughter(s): contents unknown")
    return lines


def diagnostics_list(
    diagnostics: dict[tuple[str, str, str], Diagnostic],
) -> list[DiagnosticDict]:
    return [
        d.as_dict()
        for d in sorted(
            diagnostics.values(), key=lambda d: (d.code, d.construct, d.identifier)
        )
    ]


def diagnostics_summary(
    diagnostics: dict[tuple[str, str, str], Diagnostic],
) -> dict[str, dict[str, int]]:
    by_severity = dict.fromkeys(DIAGNOSTIC_SEVERITIES, 0)
    by_category = dict.fromkeys(DIAGNOSTIC_CATEGORIES, 0)
    for d in diagnostics.values():
        by_severity[d.severity] = by_severity.get(d.severity, 0) + d.count
        by_category[d.category] = by_category.get(d.category, 0) + d.count
    return {"bySeverity": by_severity, "byCategory": by_category}


def diagnostics_matching(
    diagnostics: list[DiagnosticDict], fail_on: set[str]
) -> list[DiagnosticDict]:
    """Entries from a serialized ``meta.diagnostics`` list whose severity or
    category is in ``fail_on``; used by each CLI's ``--strict``, which always
    includes 'error'."""
    return [
        d for d in diagnostics if d["severity"] in fail_on or d["category"] in fail_on
    ]


class SceneMeta(TypedDict):
    schemaVersion: int
    provenance: dict[str, object]
    source: str
    sourceFile: str
    backend: str
    quality: str
    world: str
    objects: int
    vertices: int
    triangles: int
    bbox: list[float]
    materials: dict[str, int]
    materialColors: dict[str, list[int]]
    solidTypes: dict[str, int]
    semanticVolumeCounts: dict[str, int]
    warnings: list[str]
    diagnostics: list[DiagnosticDict]
    diagnosticSummary: dict[str, dict[str, int]]
    completeness: CompletenessDict


class SceneDict(TypedDict):
    meta: SceneMeta
    positions: list[float]
    colors: list[int]
    ids: list[int]
    featureEdges: str
    objects: list[ObjectDict]


class GDMLSceneBuilder:
    # Set by the CLIs after construction (adding a constructor parameter
    # would ripple through every mixin's signature): omit the absolute
    # source path from everything embedded in the output.
    redact_paths: bool = False
    # Remember each physvol's local transform. It saves recomputing them when
    # mothers are placed many times (CMS), but costs memory per physvol that
    # exports with one placement per physvol never recover, so only the
    # semantic diff turns it on.
    cache_local_matrices: bool = False

    def __init__(
        self,
        gdml: Path,
        quality: str,
        include_containers: bool,
        include_world: bool,
        max_objects: int,
        max_vertices: int,
        input_directory: Path | None = None,
        referenced: set[Path] | None = None,
    ) -> None:
        self.gdml = gdml
        self.quality = quality
        self.segments = QUALITY_SEGMENTS[quality]
        self.include_containers = include_containers
        self.include_world = include_world
        self.max_objects = max_objects
        self.max_vertices = max_vertices
        # Every other file named so far, also those that could not be read.
        self.referenced: set[Path] = set() if referenced is None else referenced
        # Called once all files are read, before anything is meshed.
        self.on_parsed: Callable[[], None] | None = None
        # Files named inside the GDML must be in this directory, by default its own.
        document = xmlfile.Document(
            gdml, input_directory or gdml.resolve().parent, self.referenced
        )
        self.root = document.root
        self.entity_problems = document.problems
        self.solids: dict[str, ET.Element] = {}
        self.volumes: dict[str, VolumeDef] = {}
        self.assemblies: dict[str, ET.Element] = {}
        self.positions: dict[str, ET.Element] = {}
        self.rotations: dict[str, ET.Element] = {}
        self.scales: dict[str, ET.Element] = {}
        self._transforms = {
            "position": self.positions,
            "rotation": self.rotations,
            "scale": self.scales,
        }
        # The key of the last definition, by kind and name, if a later <define>
        # repeats a name.
        self._redefined: dict[tuple[str, str], str] = {}
        self.constants: dict[str, float] = {}
        self.matrices: MatrixValues = {}
        # External files by the prefix of their names.
        self.scopes: dict[str, FileScope] = {}
        # The order in which Geant4 reads the <materials> sections, volumes, placements,
        # and optical, skin and border surfaces of all files, with the prefix of their
        # file.
        self.reading_order: list[tuple[str, ET.Element]] = []
        # The placements that replace a replica, division or parameterised volume.
        self.expanded: dict[int, list[ET.Element]] = {}
        # Names in Geant4 of <physvol>s and volume references, where they differ from
        # the attribute: with a literal [index], or numbered by loops.py.
        self.placement_names: dict[ET.Element, str] = {}
        # Identifiers of the invalid scales whose effect in Geant4 is not certain.
        self.uncertain_scales: set[str] = set()
        self.variables: set[str] = set()  # names a <loop> may count with
        self.dependencies: dict[Path, str] = dict(document.files)
        self.has_files = bool(document.files or document.problems)
        self.generated_solids: set[str] = set()
        # Why Geant4 rejects a solid, for each one that it rejects.
        self.rejected_solids: dict[str, str] = {}
        self._inventory_cache: tuple[int, Counter[str]] | None = None
        self.world = ""
        self.setups = Setups(None, (), False)
        self.world_only = False
        self.mesh_cache: dict[str, tuple[list[Triangle], str]] = {}
        # "exact", "approximated" or "none" for every solid meshed so far; a
        # Boolean is approximated when it or any operand fell back.
        self.solid_fidelity: dict[str, str] = {}
        self.placement_counts = dict.fromkeys(PLACEMENT_STATUSES, 0)
        self.feature_edge_cache: dict[str, bytes] = {}
        self._local_matrices: dict[int, Mat4] = {}
        # The physvol whose volume is being traversed; None for the world and in an
        # assembly.
        self.current_physvol: ET.Element | None = None
        # Each volume's daughter lists, found once however often the volume
        # is placed.
        self._daughters: dict[
            str, tuple[list[ET.Element], dict[str, list[ET.Element]]]
        ] = {}
        # Set when add_volume() rejects an object that would break the object
        # or vertex budget; traversal then stops (see _admit_object()).
        self.budget_stop: dict[str, object] | None = None
        self._budget_reported = False
        self.scene = Scene()
        self.backend_name = "python"

    def _diagnose_duplicate(self, kind: str, name: str, used: str) -> None:
        self.scene.diagnose(
            "duplicate-definition",
            "warning",
            "reference",
            kind,
            f"Duplicate GDML {kind} definition: {name} ({used})",
            identifier=name,
        )

    def _register(
        self, store: dict[str, ET.Element], kind: str, el: ET.Element
    ) -> None:
        """Geant4 looks solids and assemblies up in stores that return the first
        match."""
        name = el.attrib.get("name")
        if name is None:
            return
        if name in store:
            self._diagnose_duplicate(kind, name, "using the first")
            return
        store[name] = el

    def _resolve_expression_attributes(self, element: ET.Element) -> None:
        """Rewrite non-numeric-looking attributes in place to their evaluated
        value, using the constants/variables collected from <define>. Plain
        numeric literals are left untouched; everything else continues to the
        element's usual numeric parsing, which already defaults gracefully on
        unparseable input."""
        for key in numeric_keys(element):
            value = element.attrib[key]
            if plain_number(value) is not None:
                continue
            resolved = evaluate_expression(value, self.constants, self.matrices)
            if resolved is None:
                if key == "copynumber":
                    continue  # not geometry; the comparison reports it
                construct = tag_name(element)
                # A part in the wrong place looks right, so this is an error.
                misplaced = construct in {
                    "position",
                    "rotation",
                    "scale",
                } and solid_checks.is_read(construct, key)
                # Geant4 loads an infinite result, such as 1e308*10.
                effect = (
                    "Geant4 normally cannot load this file. A solid that needs it is not drawn, "
                    "and a placement is drawn with the default value, so in the wrong "
                    "place or orientation."
                    if misplaced
                    else "A solid that needs it is not drawn; elsewhere its default "
                    "value is used."
                )
                self.scene.diagnose(
                    "unevaluable-expression",
                    "error" if misplaced else "warning",
                    "numeric",
                    construct,
                    f"Could not evaluate GDML expression {key}={quoted(value)} on "
                    f"<{construct}>. {effect} Correct the expression or define the "
                    "names in it.",
                    identifier=key,
                )
                continue
            element.attrib[key] = str(resolved)

    def _diagnose_units(self, solids: list[ET.Element]) -> None:
        """Report geometry-unit fallbacks, excluding material density units.

        Preserve inspection exports while making strict validation reject
        dimensions and transforms whose units cannot be trusted.
        """
        solid_elements = {el for section in solids for el in section.iter()}
        named_scales = {
            el
            for define in self.root.iter()
            if tag_name(define) == "define"
            for el in children(define, "scale")
        }
        for element in self.root.iter():
            construct = tag_name(element)
            checks: list[tuple[str, dict[str | None, float], str]] = []
            if element in solid_elements and construct not in _PARTS_WITHOUT_UNIT:
                checks.extend(
                    [("lunit", LEN_UNITS, "mm"), ("aunit", ANGLE_UNITS, "rad")]
                )
                if not element.attrib.get("lunit"):
                    checks.append(("unit", LEN_UNITS, "mm"))
                if not element.attrib.get(
                    "aunit"
                ) and _SOLID_ANGLE_PARAM_KEYS.intersection(element.attrib):
                    checks.append(("unit", ANGLE_UNITS, "rad"))
            if construct in {"position", "firstposition"}:
                checks = [("unit", LEN_UNITS, "mm")]
            elif construct in {"rotation", "firstrotation"}:
                checks = [("unit", ANGLE_UNITS, "rad")]
            elif construct == "quantity":  # read_define checks its unit
                checks = []
            elif construct == "scale":
                checks = (
                    []
                    if element in named_scales
                    else [("unit", QUANTITY_UNITS, "a factor of 1")]
                )
            for attribute, units, fallback in checks:
                unit = element.attrib.get(attribute)
                if unit in units:
                    continue
                identifier = element.attrib.get("name", "")
                context = f" {identifier!r}" if identifier else ""
                self.scene.diagnose(
                    "unknown-unit",
                    "error",
                    "numeric",
                    construct,
                    f"Unknown GDML unit {attribute}={quoted(unit)} on "
                    f"<{construct}>{context}; assuming {fallback}. "
                    "Use a supported unit before trusting dimensions or transforms.",
                    identifier=f"{identifier}:{attribute}:"
                    f"{unit and shorten(unit)}:{fallback}",
                )

    def _diagnose_ignored_units(self, solids: ET.Element) -> None:
        """Report units on the parts of a solid that would change its size. Geant4
        and the inspector use the unit of the solid instead."""
        for solid in solids.iter():
            own = solid.get("lunit") or "mm"
            name = solid.get("name", "")
            for part in solid:
                construct = tag_name(part)
                if construct not in _PARTS_WITHOUT_UNIT:
                    continue
                for attribute in ("lunit", "unit"):
                    unit = part.get(attribute)
                    if not unit or LEN_UNITS.get(unit) == LEN_UNITS.get(own, 1.0):
                        continue
                    self.scene.diagnose(
                        "ignored-unit",
                        "warning",
                        "numeric",
                        construct,
                        f"Geant4 ignores {attribute}={quoted(unit)} on a <{construct}>; "
                        f"using the unit of the solid {name!r}, {quoted(own)}. "
                        "Write the values in that unit and remove the attribute.",
                        identifier=f"{name}:{attribute}:{shorten(unit)}",
                    )

    def parse(self) -> None:
        self._parse_local()
        self.diagnose_setups(self.gdml.name, self)
        placements.resolve_files(self)
        placements.expand(self)
        self._inventory_cache = None
        if self.on_parsed is not None:
            self.on_parsed()

    def world_volume(self) -> VolumeDef:
        world = self.volumes.get(self.world)
        if world is None:
            raise ValueError(f"{self.setups.missing_text(self.world)}.")
        return world

    def diagnose_setups(
        self, name: str, document: GDMLSceneBuilder, prefix: str = ""
    ) -> None:
        """Report a file, this one or an external one, in which Geant4 finds no
        world or that names several. The name must not be that of another file."""
        setups = document.setups
        if setups.used is None:
            world = quoted(semantic_name(document.world.removeprefix(prefix)))
            self.scene.diagnose(
                "missing-setup",
                "warning",
                "reference",
                "setup",
                f"{name} has no <setup> that names the world volume; using the last "
                f"volume, {world}. Geant4 finds no world in "
                "this file.",
                identifier=name,
            )
            return
        using = f"using {setups.used_text(prefix)}"
        others = f" Not used: {setups.others_text(prefix)}." if setups.others else ""
        if not setups.found_by_geant4:
            self.scene.diagnose(
                "missing-setup",
                "warning",
                "reference",
                "setup",
                f"{name} has several setups, but none is named 'Default'; {using}."
                f"{others} Geant4 finds no world in this file by default.",
                identifier=name,
            )
        elif any(world != setups.used[1] for _, world in setups.others):
            self.scene.diagnose(
                "several-worlds",
                "warning",
                "reference",
                "setup",
                f"{name} names several worlds in <setup>; {using}, as Geant4 does by "
                f"default.{others}",
                identifier=name,
            )

    def check_material(
        self, volume: ET.Element, known: set[str], own: set[str]
    ) -> None:
        """Report a volume's material if nothing read so far defines it. ``own`` are
        all materials of its file, also those defined later."""
        ref = child(volume, "materialref")
        name = ref.get("ref", "") if ref is not None else None
        # Geant4 builds the materials of its own database when they are used.
        if name is None or name.startswith("G4_") or semantic_name(name) in known:
            return
        self.scene.diagnose(
            "undefined-material",
            "warning",
            "reference",
            "materialref",
            f"Material {name!r} is not defined; Geant4 cannot load this file."
            if semantic_name(name) not in own
            else f"Material {name!r} is used before it is defined; Geant4 cannot load "
            "this file. Move its <materials> before the <structure> that uses it.",
            identifier=name,
        )

    def _reflects_a_part(self, assembly: str, handedness: int) -> bool:
        """Whether an assembly placed with this handedness has a reflected volume.
        The scales in it, also of nested assemblies, count too."""
        todo = [(assembly, handedness)]
        seen = set(todo)
        while todo:
            name, outer = todo.pop()
            for pv in children(self.assemblies[name], "physvol"):
                try:
                    scale = parse_scale(transform_element(pv, "scale", self.scales))
                except ValueError:
                    continue  # a missing definition, raised if this is placed
                total = outer * scale_handedness(scale)
                target = child(pv, "volumeref")
                part = (target.get("ref", "") if target is not None else "", total)
                if part[0] not in self.assemblies:
                    if total < 0:
                        return True
                elif part not in seen:
                    seen.add(part)
                    todo.append(part)
        return False

    def check_scales(self, structure: ET.Element) -> None:
        """Report scales that are not reflections, also in unplaced volumes,
        which Geant4 reads too. External files must be resolved before."""
        for owner in structure:
            if tag_name(owner) not in {"volume", "assembly"}:
                continue
            for pv in children(owner, "physvol"):
                try:
                    scale_el = transform_element(pv, "scale", self.scales)
                except ValueError:
                    continue  # a missing definition, raised if this is placed
                scale = parse_scale(scale_el)
                if is_reflection_scale(scale):
                    continue
                target = child(pv, "volumeref")
                ref = target.get("ref", "") if target is not None else "physvol"
                name = pv.get("name") or ref
                parent = owner.get("name", "")
                given, used = _components(scale), _components(scale_signs(scale))
                stretch = UNSTRETCHED
                if tag_name(owner) == "volume":
                    stretch = assembly_stretch(scale)
                factors = (stretch[0][0], stretch[1][1], stretch[2][2])
                if ref not in self.assemblies:
                    effect = (
                        f"Geant4 never resizes a volume; using ({used}). "
                        "To resize it, change its solid."
                    )
                elif factors == (1, 1, 1):
                    effect = (
                        "The parts of this assembly are neither resized nor moved "
                        f"apart; using ({used}) for the assembly as a whole."
                    )
                else:
                    effect = (
                        "The parts of this assembly are not resized, but their "
                        f"positions are multiplied by ({_components(factors)}); "
                        f"using ({used}) for the assembly as a whole."
                    )
                # Geant4 only checks what it places in a volume
                # (G4ReflectionFactory::CheckScale).
                if tag_name(owner) == "volume":
                    handedness = scale_handedness(scale)
                    if ref not in self.assemblies:
                        if handedness < 0:
                            effect += " Geant4 cannot load this file."
                    elif self._reflects_a_part(ref, handedness):
                        effect += " Geant4 may not be able to load this file."
                if 0 in scale:
                    effect += (
                        " 0 is taken as 1; in Geant4 it gives an invalid rotation."
                    )
                unit = scale_el.get("unit") if scale_el is not None else None
                if QUANTITY_UNITS.get(unit, 1.0) != 1:
                    effect += (
                        f" Geant4 multiplies the components by the unit {unit!r}; "
                        "remove the unit."
                    )
                identifier = f"{parent}/{name}:{given}"
                if ref in self.assemblies or min(scale) <= 0:
                    self.uncertain_scales.add(identifier)
                self.scene.diagnose(
                    "invalid-scale",
                    "error",
                    "numeric",
                    "scale",
                    f"Placement {name!r} in {parent!r} has the scale ({given}), but "
                    f"Geant4 only supports 1 and -1. {effect}",
                    identifier=identifier,
                )

    def read_define(self, define: ET.Element) -> None:
        """Read one <define>. A file can have several of them, also in <materials>
        and <solids>; see loops.resolve()."""
        # Evaluated in document order: a constant/variable's value may
        # reference any name already defined earlier in the same block.
        for el in define:
            tag = tag_name(el)
            if tag not in {
                "constant",
                "variable",
                "quantity",
                "matrix",
                "expression",
            }:
                continue
            name = el.attrib.get("name")
            if name is None:
                continue
            if tag == "matrix":
                columns = evaluate_expression(
                    el.get("coldim", ""), self.constants, self.matrices
                )
                entries = [
                    evaluate_expression(token, self.constants, self.matrices)
                    for token in el.get("values", "").split()
                ]
                if (
                    not columns
                    or not columns.is_integer()
                    or columns < 1
                    or not entries
                    or len(entries) % int(columns)
                    or None in entries
                ):
                    self.scene.diagnose(
                        "unevaluable-expression",
                        "warning",
                        "numeric",
                        tag,
                        f"Invalid GDML matrix {name!r}: check coldim and values.",
                        identifier=name,
                    )
                    continue
                if name in self.matrices:
                    self._diagnose_duplicate(tag, name, "using the last")
                self.matrices[name] = (
                    int(columns),
                    [v for v in entries if v is not None],
                )
                continue
            value_text = el.get("value", el.text or "")
            if tag != "expression":  # only spaces are an error there
                value_text = value_text.strip()
            value = evaluate_expression(value_text, self.constants, self.matrices)
            if tag == "quantity" and value is not None:
                unit = el.get("unit")
                factor = QUANTITY_UNITS.get(unit)
                if factor is None:
                    self.scene.diagnose(
                        "unknown-unit",
                        "error",
                        "numeric",
                        tag,
                        f"Unsupported unit {quoted(unit)} for quantity {name!r}.",
                        identifier=name,
                    )
                    continue
                value *= factor
            if value is None:
                self.scene.diagnose(
                    "unevaluable-expression",
                    "warning",
                    "numeric",
                    tag,
                    f"Could not evaluate GDML {tag} {name!r} value "
                    f"{quoted(value_text)}; it is unavailable to other expressions.",
                    identifier=name,
                )
                continue
            if name in self.constants:
                self._diagnose_duplicate(
                    tag, name, "using the last; Geant4 rejects the file"
                )
            elif name in PREDEFINED:
                self.scene.diagnose(
                    "duplicate-definition",
                    "warning",
                    "reference",
                    tag,
                    f"GDML {tag} {name!r} has the name of a unit or constant "
                    "that Geant4 predefines; using the file's value. Geant4 "
                    "rejects the file.",
                    identifier=name,
                )
            self.constants[name] = value
            if tag == "variable":
                self.variables.add(name)
        for kind, store in self._transforms.items():
            here: set[str] = set()
            for el in children(define, kind):
                if kind == "scale":
                    el.attrib.pop("unit", None)  # Geant4 ignores it here
                name = el.attrib.get("name")
                if name is None:
                    continue
                if name in here:
                    self._diagnose_duplicate(kind, name, "using the last")
                elif name in store:
                    # Geant4 looks a name up where it is used, so what was read
                    # before keeps the earlier definition.
                    self._diagnose_duplicate(
                        kind, name, "each reference uses the last one before it"
                    )
                    number = 2
                    while (key := f"{name} ({number})") in store:
                        number += 1
                    self._redefined[kind, name] = key
                here.add(name)
                store[self._redefined.get((kind, name), name)] = el

    def bind_transforms(self, el: ET.Element) -> None:
        """Make a reference to a name that several <define> sections define find the
        last definition read so far."""
        if not self._redefined:
            return
        tag = tag_name(el)
        if tag.endswith("ref") and "ref" in el.attrib:
            kind = tag.removesuffix("ref").removeprefix("first")
            name = el.attrib["ref"]
            el.set("ref", self._redefined.get((kind, name), name))
        for key in ("vertex1", "vertex2", "vertex3", "vertex4"):
            if key in el.attrib:
                name = el.attrib[key]
                el.set(key, self._redefined.get(("position", name), name))

    def _parse_local(self) -> None:
        problems = [
            f"Cannot read {name!r}, included in {self.gdml.name} as an XML entity: "
            f"{reason}"
            for name, reason in self.entity_problems.items()
        ]
        solids = children(self.root, "solids")
        structures = children(self.root, "structure")
        if not solids or not structures:
            raise ValueError(
                " ".join(
                    ["GDML must contain <solids> and <structure> sections.", *problems]
                )
            )
        for file, message in zip(self.entity_problems, problems, strict=True):
            self.scene.diagnose(
                "external-file",
                "error",
                "reference",
                "ENTITY",
                message,
                identifier=f"{self.gdml.name}/{file}",
            )
        self._diagnose_units(solids)
        for section in solids:
            self._diagnose_ignored_units(section)
        loops.resolve(self)
        for section in solids:
            for el in section:
                self._register(self.solids, "solid", el)
        self._check_boolean_references()
        for section in solids:
            self._check_dimensions(section)
        for section in structures:
            for el in children(section, "assembly"):
                self._register(self.assemblies, "assembly", el)
        counts: dict[str, int] = {}
        for el in (v for s in structures for v in children(s, "volume")):
            name = el.attrib.get("name", f"volume_{len(counts)}")
            seq = counts.get(name, 0)
            counts[name] = seq + 1
            if name in self.volumes:
                self._diagnose_duplicate("volume", name, "using the first")
                continue
            mat = child(el, "materialref")
            solid = child(el, "solidref")
            self.volumes[name] = VolumeDef(
                name=name,
                material=mat.attrib.get("ref", "") if mat is not None else "",
                solid=solid.attrib.get("ref", "") if solid is not None else "",
                element=el,
                seq=seq,
            )
        self.setups = Setups.read(self.root)
        self.world = (
            self.setups.used[1]
            if self.setups.used is not None
            else next(reversed(self.volumes))
        )

    def solid_mesh(
        self, ref: str, depth: int = 0, ancestors: frozenset[str] = frozenset()
    ) -> tuple[list[Triangle], str]:
        if ref in self.mesh_cache:
            return self.mesh_cache[ref]
        el = self.solids.get(ref)
        if el is None:
            self.scene.diagnose(
                "missing-solid-reference",
                "error",
                "reference",
                "solidref",
                f"Missing solid reference: {ref}",
                identifier=ref,
            )
            self.mesh_cache[ref] = ([], "missing")
            self.solid_fidelity[ref] = "none"
            return self.mesh_cache[ref]
        if ref in ancestors:
            raise ValueError(f"Cyclic GDML solid reference: {ref}")
        if depth >= MAX_NESTING_DEPTH:
            raise ValueError(
                f"GDML solid nesting exceeds the supported depth of {MAX_NESTING_DEPTH}"
            )
        kind = tag_name(el)
        if ref in self.rejected_solids:  # reported by _check_dimensions
            tris = []
            self.solid_fidelity[ref] = "none"
        elif kind in PRIMITIVE_SOLIDS:
            tris = mesh_solid_primitive(el, self.segments, self.positions)
            if not has_volume(tris, el):
                tris = []
            self.solid_fidelity[ref] = "exact" if tris else "none"
            if not tris:
                self.scene.diagnose(
                    "invalid-solid",
                    "error",
                    "geometry",
                    kind,
                    f"Cannot mesh {kind} solid {ref!r}: it has no volume, an "
                    "invalid shape or facets that are too small. Check dimensions and "
                    "vertices.",
                    identifier=ref,
                )
            elif problem := angle_problem(el):
                self.scene.diagnose(
                    "invalid-solid",
                    "warning",
                    "geometry",
                    kind,
                    f"{kind} solid {ref!r}: {problem}.",
                    identifier=ref,
                )
        elif kind in BOOLEAN_SOLIDS:
            tris, subkind = self._boolean_mesh(el, kind, ref, depth, ancestors | {ref})
            kind = f"{kind}/{subkind}"
        else:
            tris = []
            self.solid_fidelity[ref] = "none"
            self.scene.diagnose(
                "unsupported-solid-type",
                "error",
                "unsupported",
                kind,
                f"Unsupported solid type {kind}: {ref}",
                identifier=ref,
                backend=self.backend_name,
            )
        self.mesh_cache[ref] = (tris, kind)
        return self.mesh_cache[ref]

    def _boolean_operand(
        self,
        el: ET.Element,
        role: str,
        depth: int,
        ancestors: frozenset[str],
    ) -> tuple[list[Triangle], str, str]:
        """Mesh one Boolean operand in the Boolean's frame.

        Both operands' optional transforms use the rotation as given, not its
        inverse as a physvol does (G4GDMLReadSolids::BooleanRead). Returns
        the triangles, the operand's solid type and its reference; a dangling
        reference was already diagnosed by ``_check_boolean_references`` and
        yields no triangles.
        """
        operand = child(el, role)
        operand_ref = operand.attrib.get("ref", "") if operand is not None else ""
        if operand_ref not in self.solids:
            return [], "missing", operand_ref
        tris, subkind = self.solid_mesh(operand_ref, depth + 1, ancestors)
        prefix = "first" if role == "first" else ""
        matrix = matmul(
            translate(
                *parse_vec(
                    transform_element(el, f"{prefix}position", self.positions),
                    LEN_UNITS,
                )
            ),
            euler_xyz(
                *parse_vec(
                    transform_element(el, f"{prefix}rotation", self.rotations),
                    ANGLE_UNITS,
                )
            ),
        )
        return transform_mesh(tris, matrix), subkind, operand_ref

    def _boolean_mesh(
        self,
        el: ET.Element,
        kind: str,
        ref: str,
        depth: int,
        ancestors: frozenset[str],
    ) -> tuple[list[Triangle], str]:
        """Mesh a union, subtraction or intersection with csg.boolean.

        Falls back to the old approximation -- the first operand, plus the
        second's surface for a union -- only when an operand has no mesh or
        the Boolean mesher fails, and says so in a diagnostic.
        """
        first, subkind, first_ref = self._boolean_operand(el, "first", depth, ancestors)
        second, _, second_ref = self._boolean_operand(el, "second", depth, ancestors)
        operands_exact = all(
            self.solid_fidelity.get(r) == "exact" for r in (first_ref, second_ref)
        )
        reason = ""
        if not first or not second:
            empty = [r for r, t in ((first_ref, first), (second_ref, second)) if not t]
            reason = f"operand {' and '.join(repr(r) for r in empty)} has no mesh"
        else:
            try:
                result = csg.boolean(kind, first, second)
            except (csg.CSGError, ArithmeticError, RecursionError) as exc:
                reason = f"the Boolean mesher failed ({type(exc).__name__}: {exc})"
            else:
                self.solid_fidelity[ref] = (
                    "none"
                    if not result
                    else "exact"
                    if operands_exact
                    else "approximated"
                )
                if not result:
                    self.scene.diagnose(
                        "boolean-empty",
                        "warning",
                        "geometry",
                        kind,
                        f"{kind} solid {ref} is empty: its operands {first_ref!r} "
                        f"and {second_ref!r} do not overlap as the {kind} requires, "
                        "so volumes using it are not drawn.",
                        identifier=ref,
                        backend=self.backend_name,
                    )
                return result, subkind
        approximation = (
            "the union of whichever operand surfaces exist, unclipped"
            if kind == "union"
            else f"its first operand {first_ref!r} alone"
        )
        self.scene.diagnose(
            "boolean-approximated",
            "warning",
            "unsupported",
            kind,
            f"{kind} solid {ref} approximated by {approximation}: {reason}.",
            identifier=ref,
            backend=self.backend_name,
        )
        fallback = first + second if kind == "union" else first
        self.solid_fidelity[ref] = "approximated" if fallback else "none"
        return fallback, subkind

    def _check_boolean_references(self) -> None:
        """Report Boolean operands naming no solid, whether or not traversal
        (which a budget can stop early) ever reaches the Boolean."""
        for name, el in self.solids.items():
            kind = tag_name(el)
            if kind not in BOOLEAN_SOLIDS:
                continue
            for role in ("first", "second"):
                operand = child(el, role)
                operand_ref = (
                    operand.attrib.get("ref", "") if operand is not None else ""
                )
                if operand_ref in self.solids:
                    continue
                self.scene.diagnose(
                    "missing-solid-reference",
                    "error",
                    "reference",
                    kind,
                    f"{kind} solid {name!r}: {role} operand {operand_ref!r} is not "
                    "a defined solid; Geant4 cannot load this file. The "
                    f"{kind} is drawn without that operand.",
                    identifier=operand_ref,
                )

    @staticmethod
    def _unevaluated(el: ET.Element) -> str | None:
        """The first number in an element that Geant4 reads and that could not be
        evaluated, for a message."""
        for part in el.iter():
            keys = numeric_keys(part)
            tag = tag_name(part)
            for key, value in part.attrib.items():
                if (
                    key in keys
                    and plain_number(value) is None
                    and solid_checks.is_read(tag, key)
                ):
                    where = "" if part is el else f" on <{tag}>"
                    return f"{key}={quoted(value)}{where} could not be evaluated"
        return None

    @staticmethod
    def _broken_definition(
        solid: ET.Element, broken: dict[str, dict[str, str]]
    ) -> str | None:
        """Like _unevaluated, for the positions, rotations and scales that a solid
        names."""
        if not any(broken.values()):
            return None
        for part in solid.iter():
            tag = tag_name(part)
            names = [
                ("position", value)
                for key, value in part.attrib.items()
                if key.startswith("vertex")
            ]
            names += [
                (kind, part.get("ref", ""))
                for kind in broken
                if tag in {f"{kind}ref", f"first{kind}ref"}
            ]
            for kind, name in names:
                if name in broken[kind]:
                    return f"in the {kind} {name!r}, {broken[kind][name]}"
        return None

    def _check_dimensions(self, solids: ET.Element) -> None:
        """Report the solids Geant4 rejects. It creates every solid of a file,
        so this includes those of undrawn volumes, those nothing uses and further
        definitions of a name."""
        broken = {
            kind: {
                name: problem
                for name, el in store.items()
                if (problem := self._unevaluated(el))
            }
            for kind, store in (
                ("position", self.positions),
                ("rotation", self.rotations),
                ("scale", self.scales),
            )
        }
        for el in solids:
            if tag_name(el) in {"loop", "define"}:
                continue  # no solid; what is wrong in it has its own diagnostic
            reason = (
                self._unevaluated(el)
                or self._broken_definition(el, broken)
                or solid_checks.rejection(el, self.positions)
            )
            if reason is None:
                continue
            name = el.get("name", "")
            kind = tag_name(el)
            if self.solids.get(name) is el:
                self.rejected_solids[name] = reason
                effect = "is not drawn, and"
            else:
                effect = "has a definition that is not used, but"
            self.scene.diagnose(
                "invalid-solid",
                "error",
                "geometry",
                kind,
                f"{kind} solid {name!r} {effect} Geant4 cannot load this file: "
                f"{reason}.",
                identifier=name,
            )

    def add_volume(self, volume: VolumeDef, matrix: Mat4, path: str) -> None:
        tris, solid_type = self.solid_mesh(volume.solid)
        if not tris:
            return
        if not self._admit_object(
            path, len(tris) * 3, len(self.scene.objects), len(self.scene.positions) // 3
        ):
            return
        obj_id = len(self.scene.objects)
        rgba = color_for_material(volume.material)
        edge_masks = self.feature_edge_cache.get(volume.solid)
        if edge_masks is None:
            edge_masks = feature_edge_masks(tris)
            self.feature_edge_cache[volume.solid] = edge_masks
        self.scene.feature_edges.extend(edge_masks)
        first = len(self.scene.positions) // 3
        lo = [float("inf")] * 3
        hi = [float("-inf")] * 3
        for tri in tris:
            for point in tri:
                tp = transform_point(matrix, point)
                self.scene.positions.extend(tp)
                self.scene.colors.extend(rgba)
                self.scene.ids.append(obj_id)
                for i in range(3):
                    lo[i] = min(lo[i], tp[i])
                    hi[i] = max(hi[i], tp[i])
                    self.scene.bbox_min[i] = min(self.scene.bbox_min[i], tp[i])
                    self.scene.bbox_max[i] = max(self.scene.bbox_max[i], tp[i])
        count = len(self.scene.positions) // 3 - first
        record = object_record(obj_id, volume, path, solid_type, lo, hi)
        self.scene.objects.append(
            cast(ObjectDict, {**record, "firstVertex": first, "vertexCount": count})
        )
        self._on_object_added(path, volume, matrix, obj_id)

    def _admit_object(
        self, path: str, vertex_count: int, objects: int, vertices: int
    ) -> bool:
        """Hard-cap check made *before* an object is committed: it is admitted
        only if it fits both ``max_objects`` and ``max_vertices`` whole (an
        object is never truncated). The first rejection records what stopped
        the export and ends traversal; nothing after it, in traversal order,
        is exported even if a later, smaller object would have fit."""
        if self.budget_stop is not None:
            return False
        if objects >= self.max_objects:
            limit = "objects"
        elif vertices + vertex_count > self.max_vertices:
            limit = "vertices"
        else:
            return True
        self.budget_stop = {
            "limit": limit,
            "path": path,
            "vertexCount": vertex_count,
            "objects": objects,
            "vertices": vertices,
        }
        return False

    def _budget_exceeded(self) -> bool:
        """Whether a placement was rejected by the budget, so traversal
        should stop."""
        return self.budget_stop is not None

    def _record_budget_exceeded(self) -> None:
        """Report the stop once, however many traversal levels unwind."""
        stop = self.budget_stop
        if stop is None or self._budget_reported:
            return
        self._budget_reported = True
        if stop["limit"] == "objects":
            reason = f"the object limit ({self.max_objects:,}) was reached"
        else:
            reason = (
                f"placement needs {stop['vertexCount']:,} vertices but only "
                f"{self.max_vertices - cast(int, stop['vertices']):,} of the "
                f"{self.max_vertices:,}-vertex limit remain"
            )
        self.scene.diagnose(
            "limit-reached",
            "warning",
            "budget",
            "export",
            f"Stopped at the configured {stop['limit']} limit: exported "
            f"{stop['objects']:,} objects / {stop['vertices']:,} vertices; "
            f"stopped before placement {stop['path']} ({reason}). That "
            "placement and everything after it in traversal order were not "
            "exported; an object is never cut partway.",
            identifier=str(stop["path"]),
        )

    def _on_placement(
        self, path: str, parent_path: str, local_matrix: Mat4, is_assembly: bool
    ) -> None:
        """No-op hook for consumers that need each placement's own local
        transform and position in the tree (e.g. a hierarchical exporter);
        standalone/lazy/diff only need the cumulative world matrix already
        threaded through add_volume()."""

    def _on_object_added(
        self, path: str, volume: VolumeDef, matrix: Mat4, object_id: int
    ) -> None:
        """No-op hook called once for every placement that actually gets a
        mesh (``add_volume()`` returns early, without calling it, when a
        solid produces no triangles), with the composed world matrix and the
        object's id. Consumers needing per-object data beyond the scene's
        own record (the hierarchy, the lazy placements asset) implement it
        instead of overriding ``add_volume()``."""

    def _on_volume(self, path: str, volume: VolumeDef, render: bool) -> None:
        """No-op hook for consumers that need a volume's render decision
        independent of whether add_volume() is actually invoked (a hidden
        container still needs an empty pivot node in a hierarchical
        export)."""

    def place_physvols(
        self,
        physvols: list[ET.Element],
        matrix: Mat4,
        path: str,
        depth: int = 0,
        ancestors: frozenset[tuple[str, str]] = frozenset(),
        stretch: Mat4 | None = None,
    ) -> None:
        """Traverse the daughters placed by ``physvols`` in a mother at ``matrix``.

        ``stretch`` is None in a volume. Placed in a volume, a scaled assembly
        moves its daughters apart (G4AssemblyVolume::MakeImprint); placed in
        an assembly, it only uses the signs of its scale."""
        for pv in physvols:
            ref_el = child(pv, "volumeref")
            if ref_el is None:
                missing_file = child(pv, "file")
                name = pv.get("name", "file" if missing_file is not None else "physvol")
                self._on_placement(
                    f"{path}/{name}",
                    path,
                    placement_matrix(pv, self.positions, self.rotations, self.scales),
                    False,
                )
                if missing_file is None:
                    self.scene.diagnose(
                        "missing-volume-reference",
                        "error",
                        "reference",
                        "physvol",
                        f"Missing volumeref in {path}/{name}",
                        identifier=name,
                    )
                continue
            ref = ref_el.attrib.get("ref", "")
            pv_name = pv.attrib.get("name", ref)
            local_matrix = (
                self._local_matrices.get(id(pv)) if self.cache_local_matrices else None
            )
            if local_matrix is None:
                local_matrix = placement_matrix(
                    pv, self.positions, self.rotations, self.scales
                )
                if self.cache_local_matrices:
                    self._local_matrices[id(pv)] = local_matrix
            inner = UNSTRETCHED
            if stretch is not None:
                local_matrix, inner = stretched(stretch, local_matrix)
            child_matrix = matmul(matrix, local_matrix)
            child_path = f"{path}/{pv_name}"
            # Like Geant4, a reference names an assembly before a logical volume.
            # An assembly's physvols are placed relative to its own placement.
            assembly = self.assemblies.get(ref)
            self._on_placement(child_path, path, local_matrix, assembly is not None)
            if assembly is not None:
                key = ("assembly", ref)
                if key in ancestors:
                    raise ValueError(f"Cyclic GDML assembly reference: {ref}")
                if depth + 1 >= MAX_NESTING_DEPTH:
                    raise ValueError(
                        f"GDML volume nesting exceeds the supported depth of {MAX_NESTING_DEPTH}"
                    )
                if stretch is None:
                    inner = assembly_stretch(
                        parse_scale(transform_element(pv, "scale", self.scales))
                    )
                self.place_physvols(
                    children(assembly, "physvol"),
                    child_matrix,
                    child_path,
                    depth + 1,
                    ancestors | {key},
                    inner,
                )
            else:
                child_vol = self.volumes.get(ref)
                if child_vol is None:
                    self.scene.diagnose(
                        "missing-volume-reference",
                        "error",
                        "reference",
                        "physvol",
                        f"Missing volume reference: {ref}",
                        identifier=ref,
                    )
                    continue
                self.current_physvol = pv if stretch is None else None
                self.traverse(child_vol, child_matrix, child_path, depth + 1, ancestors)
            if self._budget_exceeded():
                self._record_budget_exceeded()
                return

    def traverse(
        self,
        volume: VolumeDef,
        matrix: Mat4,
        path: str,
        depth: int = 0,
        ancestors: frozenset[tuple[str, str]] = frozenset(),
    ) -> None:
        if self._budget_exceeded():
            self._record_budget_exceeded()
            return
        key = ("volume", volume.name)
        if key in ancestors:
            raise ValueError(f"Cyclic GDML volume reference: {volume.name}")
        if depth >= MAX_NESTING_DEPTH:
            raise ValueError(
                f"GDML volume nesting exceeds the supported depth of {MAX_NESTING_DEPTH}"
            )
        ancestors = ancestors | {key}
        daughters = self._daughters.get(volume.name)
        if daughters is None:
            daughters = self._daughters[volume.name] = (
                children(volume.element, "physvol"),
                {tag: children(volume.element, tag) for tag in UNSUPPORTED_DAUGHTERS},
            )
        phys, unsupported = daughters
        container = (
            bool(phys)
            or volume.material.startswith("Galactic")
            or any(unsupported[tag] for tag in CONTAINER_DAUGHTERS)
        )
        # The world always has its own option, although it is a container too.
        if volume.name == self.world:
            render = self.include_world
        else:
            render = self.include_containers or not container
        if not render and depth == 0 and not phys and not any(unsupported.values()):
            # A file for a single part: without its world it would be empty.
            render = self.world_only = True
        self._on_volume(path, volume, render)
        if render:
            already_stopped = self.budget_stop is not None
            self.add_volume(volume, matrix, path)
            if not already_stopped and self.budget_stop is not None:
                status = "truncated"
            else:
                status = {
                    "exact": "represented",
                    "approximated": "approximated",
                }.get(self.solid_fidelity.get(volume.solid, "none"), "notMeshed")
        else:
            status = "excluded"
        self.placement_counts[status] += 1
        self.place_physvols(phys, matrix, path, depth, ancestors)

    def _inventory(self) -> tuple[int, Counter[str]]:
        """Count whole subtrees, including unknown daughters beyond a budget stop."""
        if self._inventory_cache is not None:
            return self._inventory_cache
        memo: dict[tuple[str, str], tuple[int, Counter[str]]] = {}

        def count(kind: str, name: str, depth: int) -> tuple[int, Counter[str]]:
            key = (kind, name)
            if key in memo:
                return memo[key]
            if depth > MAX_NESTING_DEPTH:
                return 0, Counter({"depth": 1})
            memo[key] = (0, Counter({"cycle": 1}))
            if kind == "assembly":
                element = self.assemblies[name]
                total = 0
            else:
                element = self.volumes[name].element
                total = 1
            unknown: Counter[str] = Counter()
            for pv in element:
                tag = tag_name(pv)
                if tag in UNSUPPORTED_DAUGHTERS:
                    unknown[tag] += 1
                if tag != "physvol":
                    continue
                ref_el = child(pv, "volumeref")
                ref = ref_el.get("ref", "") if ref_el is not None else ""
                if ref in self.assemblies:
                    n, missing = count("assembly", ref, depth + 1)
                elif ref in self.volumes:
                    n, missing = count("volume", ref, depth + 1)
                else:
                    unknown["file" if child(pv, "file") is not None else "physvol"] += 1
                    continue
                total += n
                if missing:
                    unknown.update(missing)
            memo[key] = (total, unknown)
            return memo[key]

        self._inventory_cache = (
            count("volume", self.world, 0)
            if self.world in self.volumes
            else (0, Counter())
        )
        return self._inventory_cache

    def known_placements(self) -> int:
        return self._inventory()[0]

    def completeness(self) -> CompletenessDict:
        """Summarise how much of the geometry the export represents.

        Every placement traversal reached has one status; placements a
        budget stop kept traversal from reaching are added to "truncated"
        using ``known_placements``. Unexpanded constructs are listed by tag
        because their contents, and so the true total, are unknown.
        """
        counts = dict(self.placement_counts)
        known, unknown = self._inventory()
        reached = sum(counts.values())
        counts["truncated"] += max(0, known - reached)
        unexpanded = dict(sorted(unknown.items()))
        return {
            "placements": counts,
            "knownPlacements": max(known, reached),
            "knownPlacementsIsLowerBound": bool(unexpanded),
            "unexpandedConstructs": unexpanded,
            "worldOnly": self.world_only,
            "complete": not unexpanded
            and counts["approximated"] == 0
            and counts["notMeshed"] == 0
            and counts["truncated"] == 0,
        }

    def build(self) -> SceneDict:
        self.parse()
        self.traverse(self.world_volume(), identity(), self.world)
        if self.scene.bbox_min[0] == float("inf"):
            self.scene.bbox_min = [-1, -1, -1]
            self.scene.bbox_max = [1, 1, 1]
        return self.to_dict()

    def provenance(self, **extra_settings: object) -> dict[str, object]:
        """Versioned provenance shared by every export: tool and backend
        versions, the input file's name and sha256 (its absolute path only
        when not redacted), the resolved build settings and the units.
        Nothing here depends on the time or machine apart from `path`."""
        source: dict[str, object] = {
            "file": self.gdml.name,
            "sha256": hashlib.sha256(self.gdml.read_bytes()).hexdigest(),
        }
        if self.has_files:
            source["dependencies"] = [
                {
                    "file": path.name,
                    "sha256": digest,
                    **({} if self.redact_paths else {"path": str(path)}),
                }
                for path, digest in self.dependencies.items()
            ]
        if not self.redact_paths:
            source["path"] = str(self.gdml)
        return {
            "tool": {"name": "gdml-inspector", "version": __version__},
            "backend": {
                "name": self.backend_name,
                "version": backend_version(self.backend_name),
            },
            "input": source,
            "settings": {
                "quality": self.quality,
                "includeContainers": self.include_containers,
                "includeWorld": self.include_world,
                "maxObjects": self.max_objects,
                "maxVertices": self.max_vertices,
                **extra_settings,
            },
            "units": {"length": "mm", "angle": "rad"},
        }

    def source_label(self) -> str:
        """The `source` value to embed: the path as given, or just the
        filename when paths are redacted."""
        return self.gdml.name if self.redact_paths else str(self.gdml)

    def to_dict(self) -> SceneDict:
        materials: dict[str, int] = {}
        material_colors: dict[str, list[int]] = {}
        solid_types: dict[str, int] = {}
        bases: dict[str, int] = {}
        for obj in self.scene.objects:
            materials[str(obj["material"])] = materials.get(str(obj["material"]), 0) + 1
            material_colors[str(obj["material"])] = list(
                color_for_material(str(obj["material"]))
            )
            solid_types[str(obj["solidType"])] = (
                solid_types.get(str(obj["solidType"]), 0) + 1
            )
            bases[str(obj["semanticVolume"])] = (
                bases.get(str(obj["semanticVolume"]), 0) + 1
            )
        return {
            "meta": {
                "schemaVersion": SCHEMA_VERSION,
                "provenance": self.provenance(),
                "source": self.source_label(),
                "sourceFile": self.gdml.name,
                "backend": self.backend_name,
                "quality": self.quality,
                "world": self.world,
                "objects": len(self.scene.objects),
                "vertices": len(self.scene.positions) // 3,
                "triangles": len(self.scene.positions) // 9,
                "bbox": [*self.scene.bbox_min, *self.scene.bbox_max],
                "materials": materials,
                "materialColors": material_colors,
                "solidTypes": solid_types,
                "semanticVolumeCounts": dict(sorted(bases.items())),
                "warnings": format_warnings(self.scene.diagnostics),
                "diagnostics": diagnostics_list(self.scene.diagnostics),
                "diagnosticSummary": diagnostics_summary(self.scene.diagnostics),
                "completeness": self.completeness(),
            },
            "positions": self.scene.positions,
            "colors": self.scene.colors,
            "ids": self.scene.ids,
            "featureEdges": base64.b64encode(self.scene.feature_edges).decode("ascii"),
            "objects": self.scene.objects,
        }
