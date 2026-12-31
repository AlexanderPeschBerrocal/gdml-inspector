"""Optional pyg4ometry tessellation and mesh compatibility adapters."""

from __future__ import annotations

import os
import re
import sys
import tempfile
import traceback
import xml.etree.ElementTree as ET
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO, cast

from . import loops, xmlfile
from .geometry import (
    BOOLEAN_SOLIDS,
    GDMLSceneBuilder,
    Setups,
    Triangle,
    Vec3,
    add_tri,
    children,
    has_volume,
    numeric_keys,
    quoted,
    shorten,
    tag_name,
)
from .units import LEN_UNITS, QUANTITY_UNITS


def maybe_call(obj: object, names: Sequence[str]) -> object | None:
    for name in names:
        if hasattr(obj, name):
            value = getattr(obj, name)
            if callable(value):
                try:
                    # pyg4ometry's return type varies by release; narrowed to
                    # object at this boundary rather than trusted as Any.
                    return cast(object, value())
                except TypeError:
                    continue
            return cast(object, value)
    return None


def numeric_triplet(value: object) -> Vec3 | None:
    seen: set[int] = set()
    return _numeric_triplet(value, seen)


def _numeric_triplet(value: object, seen: set[int]) -> Vec3 | None:
    if value is None:
        return None
    obj_id = id(value)
    if obj_id in seen:
        return None
    seen.add(obj_id)

    if hasattr(value, "eval"):
        try:
            value = value.eval()
        except TypeError:
            pass

    if hasattr(value, "pos"):
        point = _numeric_triplet(value.pos, seen)
        if point is not None:
            return point

    if all(hasattr(value, axis) for axis in ("x", "y", "z")):
        try:
            coords = []
            for axis in ("x", "y", "z"):
                attr = getattr(value, axis)
                coords.append(float(attr() if callable(attr) else attr))
            return (coords[0], coords[1], coords[2])
        except (TypeError, ValueError):
            pass

    if hasattr(value, "tolist"):
        try:
            value = value.tolist()
        except TypeError:
            pass

    if isinstance(value, (list, tuple)) and len(value) >= 3:
        try:
            return (float(value[0]), float(value[1]), float(value[2]))
        except (TypeError, ValueError):
            return None

    if not isinstance(value, (str, bytes)):
        try:
            # pyg4ometry return values are untyped at this boundary; narrowed
            # to object, so list() needs an explicit escape here.
            seq = list(value)  # type: ignore[call-overload]
        except TypeError:
            seq = []
        if len(seq) >= 3:
            try:
                return (float(seq[0]), float(seq[1]), float(seq[2]))
            except (TypeError, ValueError):
                pass
    return None


def triangulate_vertex_face_mesh(vertices: object, faces: object) -> list[Triangle]:
    # pyg4ometry's vertex/face containers are untyped at this boundary;
    # narrowed to object, so list() needs an explicit escape here.
    verts_raw = list(vertices)  # type: ignore[call-overload]
    verts: list[Vec3] = []
    for item in verts_raw:
        point = numeric_triplet(item)
        if point is not None:
            verts.append(point)
    if not verts:
        return []

    tris: list[Triangle] = []
    if hasattr(faces, "tolist"):
        faces = faces.tolist()
    if isinstance(faces, tuple):
        faces = list(faces)

    face_list: list[object]
    if isinstance(faces, list) and faces and all(isinstance(x, int) for x in faces):
        face_list = []
        i = 0
        while i < len(faces):
            n = int(faces[i])
            face_list.append(faces[i + 1 : i + 1 + n])
            i += n + 1
    else:
        # faces may still be an arbitrary untyped iterable here.
        face_list = list(faces)  # type: ignore[call-overload]

    for face in face_list:
        if hasattr(face, "tolist"):
            face = face.tolist()
        if not isinstance(face, (list, tuple)) or len(face) < 3:
            continue
        try:
            indices = [int(x) for x in face]
        except (TypeError, ValueError):
            continue
        for i in range(1, len(indices) - 1):
            a, b, c = indices[0], indices[i], indices[i + 1]
            if 0 <= a < len(verts) and 0 <= b < len(verts) and 0 <= c < len(verts):
                add_tri(tris, verts[a], verts[b], verts[c])
    return tris


def parse_off_mesh(path: Path) -> list[Triangle]:
    """Parse a simple OFF mesh written by pyg4ometry/pycgal."""

    def next_data_line(handle: TextIO) -> str:
        while True:
            line = handle.readline()
            if not line:
                return ""
            line = line.strip()
            if line and not line.startswith("#"):
                return line

    with path.open("r", encoding="utf-8", errors="replace") as handle:
        header = next_data_line(handle)
        if header == "OFF":
            counts_line = next_data_line(handle)
        elif header.startswith("OFF"):
            counts_line = header[3:].strip()
        else:
            raise ValueError(f"Not an OFF mesh: {header!r}")

        counts = counts_line.split()
        if len(counts) < 2:
            raise ValueError(f"Malformed OFF counts line: {counts_line!r}")
        n_vertices = int(counts[0])
        n_faces = int(counts[1])

        vertices: list[Vec3] = []
        for _ in range(n_vertices):
            parts = next_data_line(handle).split()
            if len(parts) < 3:
                raise ValueError("Malformed OFF vertex line")
            vertices.append((float(parts[0]), float(parts[1]), float(parts[2])))

        tris: list[Triangle] = []
        for _ in range(n_faces):
            parts = next_data_line(handle).split()
            if len(parts) < 4:
                continue
            n = int(parts[0])
            indices = [int(x) for x in parts[1 : 1 + n]]
            if len(indices) < 3:
                continue
            for i in range(1, len(indices) - 1):
                a, b, c = indices[0], indices[i], indices[i + 1]
                if (
                    0 <= a < len(vertices)
                    and 0 <= b < len(vertices)
                    and 0 <= c < len(vertices)
                ):
                    add_tri(tris, vertices[a], vertices[b], vertices[c])
    return tris


def extract_triangles_via_off(mesh: object) -> list[Triangle]:
    write_off = getattr(mesh, "writeOff", None)
    if not callable(write_off):
        return []
    fd, name = tempfile.mkstemp(suffix=".off")
    os.close(fd)
    path = Path(name)
    try:
        try:
            write_off(str(path))
        except TypeError:
            write_off(path)
        if not path.exists() or path.stat().st_size == 0:
            return []
        return parse_off_mesh(path)
    finally:
        try:
            path.unlink()
        except OSError:
            pass


def extract_triangles_from_pyg4ometry_mesh(mesh: object) -> list[Triangle]:
    """Best-effort adapter for pyg4ometry/pycsg mesh objects.

    pyg4ometry has changed mesh internals across releases. This adapter accepts
    the common forms: vertex/face arrays, polygon lists, and objects exposing a
    conversion method such as toVerticesAndPolygons().
    """

    for method in (
        "toVerticesAndPolygons",
        "toVerticesAndFaces",
        "toVerticesAndTriangles",
    ):
        converted = maybe_call(mesh, [method])
        if isinstance(converted, tuple) and len(converted) >= 2:
            tris = triangulate_vertex_face_mesh(converted[0], converted[1])
            if tris:
                return tris
        if isinstance(converted, dict):
            vertices = (
                converted.get("vertices")
                or converted.get("verts")
                or converted.get("points")
            )
            faces = (
                converted.get("polygons")
                or converted.get("faces")
                or converted.get("triangles")
            )
            if vertices is not None and faces is not None:
                tris = triangulate_vertex_face_mesh(vertices, faces)
                if tris:
                    return tris

    vertices = maybe_call(mesh, ["vertices", "verts", "vertexList", "points"])
    faces = maybe_call(mesh, ["faces", "facets", "triangles", "polygons"])
    if vertices is not None and faces is not None:
        tris = triangulate_vertex_face_mesh(vertices, faces)
        if tris:
            return tris

    polygons = maybe_call(mesh, ["polygons"])
    if polygons is None and isinstance(mesh, (list, tuple)):
        polygons = mesh
    polygon_tris: list[Triangle] = []
    if polygons is not None:
        # polygons/raw_vertices are untyped pyg4ometry containers at this
        # boundary; narrowed to object, so list() needs an explicit escape.
        for polygon in list(polygons):  # type: ignore[call-overload]
            raw_vertices = maybe_call(polygon, ["vertices", "verts", "points"])
            if raw_vertices is None and isinstance(polygon, (list, tuple)):
                raw_vertices = polygon
            if raw_vertices is None:
                continue
            verts = [
                p
                for p in (
                    numeric_triplet(v)
                    for v in list(raw_vertices)  # type: ignore[call-overload]
                )
                if p is not None
            ]
            for i in range(1, len(verts) - 1):
                add_tri(polygon_tris, verts[0], verts[i], verts[i + 1])
    if polygon_tris:
        return polygon_tris

    return extract_triangles_via_off(mesh)


def short_repr(value: object, limit: int = 240) -> str:
    text = repr(value)
    if len(text) > limit:
        return text[: limit - 3] + "..."
    return text


def public_attrs(value: object, limit: int = 80) -> list[str]:
    return [name for name in dir(value) if not name.startswith("_")][:limit]


def describe_object(label: str, value: object, depth: int = 0) -> list[str]:
    indent = "  " * depth
    lines = [
        f"{indent}{label}: type={type(value).__module__}.{type(value).__name__}",
        f"{indent}{label}: repr={short_repr(value)}",
        f"{indent}{label}: attrs={', '.join(public_attrs(value))}",
    ]
    return lines


_COPY_PREFIX = "gdml-inspector-"


# Comparisons, logic, **, hexadecimal numbers and two matrix indices. pyg4ometry's
# reader accepts them but calculates something else, or only prints a message:
# (3>2)*5 is 15, and M[2,1] is M[1,2] or another element.
_MISREAD = re.compile(r"[<>=!&|]|\*\*|\b0[xX]|\[[^\[\]]*,")
_PART = re.compile(
    r"(?P<value>(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|\w+)|[^\w\s]"
)


def _has_signed_power(text: str) -> bool:
    """Whether a sign stands in front of a power. -2^2 is -4 in Geant4, but 4 in
    pyg4ometry's reader, where the sign belongs to the 2."""
    if "^" not in text:
        return False
    # For each open parenthesis, whether the current value has a sign.
    signed = [False]
    after_value = False
    for part in _PART.finditer(text):
        symbol = part[0]
        if part["value"]:
            after_value = True
            continue
        if symbol in ")]":
            if len(signed) > 1:
                signed.pop()
            after_value = True
            continue
        if symbol in "([":
            signed.append(False)
        elif symbol == "^":
            if signed[-1]:
                return True
        else:
            signed[-1] = symbol in "+-" and not after_value
        after_value = False
    return False


def _refuse_misread_numbers(element: ET.Element, in_solid: bool) -> None:
    """In solids, this looks at everything that is not known to be a text, because
    pyg4ometry has solids with more numbers than ours, such as PhiTwist."""
    if in_solid:
        keys = element.attrib.keys() - loops._TEXT_KEYS
    else:
        keys = numeric_keys(element) | {"value", "values", "coldim"}
    texts = [element.attrib[key] for key in element.attrib if key in keys]
    if element.tag == "matrix":  # each value is an expression
        texts = [element.get("coldim", ""), *element.get("values", "").split()]
    if element.tag == "expression":
        texts.append(element.text or "")
    for text in texts:
        if _MISREAD.search(text) or _has_signed_power(text):
            raise ValueError(f"its reader does not calculate {quoted(text)} correctly")


def _merge_sections(root: ET.Element) -> None:
    """pyg4ometry's reader takes only the first section of each kind, so give it one
    with the contents of all, in document order. It evaluates everything in <define>
    first, and stops at a name that is defined again."""
    looped = False
    defines: list[ET.Element] = []
    for element in root.iter():
        looped = looped or element.tag == "loop"
        if element.tag == "define":
            if looped and defines:
                # Its values can depend on the last value of the loop variable.
                raise ValueError(
                    "a <define> after a <loop> requires the shared GDML reader"
                )
            defines.append(element)
    for section in children(root, "materials") + children(root, "solids"):
        for define in children(section, "define"):
            section.remove(define)
            root.append(define)
    if len(defines) != len(children(root, "define")):
        raise ValueError("a misplaced <define> requires the shared GDML reader")
    kinds = [children(root, tag) for tag in ("materials", "solids", "structure")]
    for sections in (defines, *kinds):
        for section in sections[1:]:
            sections[0].extend(section)
            root.remove(section)


@contextmanager
def _checked_copy(gdml: Path) -> Iterator[Path]:
    """A private temporary file for pyg4ometry's reader, written from our own tree.

    That reader opens every file named by something that looks like an entity
    declaration, also in a comment, and every <file>, all without a check. So it
    never gets the text of the GDML file: the copy has no DOCTYPE, comments or
    namespaces, everything else is escaped, and a tree with a <file> is refused.
    """
    document = xmlfile.Document(gdml, gdml.resolve().parent)
    if document.problems:
        raise ValueError(
            "; ".join(f"{name}: {why}" for name, why in document.problems.items())
        )
    in_solids = {
        element
        for solids in children(document.root, "solids")
        for element in solids.iter()
    }
    for element in document.root.iter():
        element.tag = tag_name(element)
        if element.tag == "file":
            raise ValueError("external files require the shared GDML reader")
        for key in [key for key in element.attrib if "}" in key]:
            del element.attrib[key]
        _refuse_misread_numbers(element, element in in_solids)
        # The reader takes the first node in some elements, and lines that start
        # with "&" for entities, so the copy has no line breaks or indentation.
        element.text = " ".join((element.text or "").split()) or None
        element.tail = None
    _merge_sections(document.root)
    # The reader takes the first setup and its first world, whatever their names are.
    used = Setups.read(document.root).used
    if used is not None:
        for setup in children(document.root, "setup"):
            document.root.remove(setup)
        setup = ET.SubElement(document.root, "setup", name=used[0], version="1.0")
        ET.SubElement(setup, "world", ref=used[1])
    # A folder that cannot be removed must not hide the result or the error.
    with tempfile.TemporaryDirectory(
        prefix=_COPY_PREFIX, ignore_cleanup_errors=True
    ) as folder:
        copy = Path(folder) / gdml.name  # the reader's errors can name it
        # ASCII, because the reader uses the encoding of the locale.
        copy.write_bytes(ET.tostring(document.root, encoding="us-ascii"))
        try:
            yield copy
        except Exception as exc:
            # The reader leaves the copy open if it fails. This closes it: Windows
            # and network file systems cannot remove the folder of an open file.
            traceback.clear_frames(exc.__traceback__)
            raise


def _read_registry(gdml: Path) -> object:
    from pyg4ometry import gdml as pyg4_gdml

    with _checked_copy(gdml) as copy:
        try:
            reader = pyg4_gdml.Reader(str(copy), reduceNISTMaterialsToPredefined=True)
        except TypeError:
            reader = pyg4_gdml.Reader(str(copy))
        return cast(object, reader.getRegistry())


def debug_pyg4ometry_mesh(gdml_path: Path, solid_name: str | None = None) -> int:
    try:
        import pyg4ometry.gdml  # noqa: F401
    except ModuleNotFoundError:
        print(
            "pyg4ometry is not installed in this Python environment.", file=sys.stderr
        )
        return 3

    try:
        registry = _read_registry(gdml_path)
    except (ValueError, ET.ParseError) as exc:
        print(f"pyg4ometry could not read {gdml_path}: {exc}", file=sys.stderr)
        return 4
    solids = getattr(registry, "solidDict", {})
    if not solids:
        print("No pyg4ometry solids found in registry.", file=sys.stderr)
        return 4

    if solid_name:
        solid = solids.get(solid_name)
        if solid is None:
            print(f"Solid not found: {solid_name}", file=sys.stderr)
            print("First available solids:")
            for name in list(solids)[:20]:
                print(f"  {name}")
            return 4
    else:
        solid_name, solid = next(iter(solids.items()))

    print(f"Inspecting solid: {solid_name}")
    for line in describe_object("solid", solid):
        print(line)
    mesh_func = getattr(solid, "mesh", None)
    if not callable(mesh_func):
        print("solid.mesh is not callable.")
        return 5

    mesh = mesh_func()
    for line in describe_object("mesh", mesh):
        print(line)
    converted = maybe_call(mesh, ["toVerticesAndPolygons"])
    if converted is not None:
        for line in describe_object("mesh.toVerticesAndPolygons()", converted):
            print(line)
        if isinstance(converted, tuple):
            print(f"toVerticesAndPolygons tuple length: {len(converted)}")
            for i, item in enumerate(converted[:2]):
                item_len: int | str
                try:
                    item_len = len(item)
                except TypeError:
                    item_len = "unknown"
                print(
                    f"  item {i}: type={type(item).__module__}.{type(item).__name__}, len={item_len}, repr={short_repr(item)}"
                )
    tris = extract_triangles_from_pyg4ometry_mesh(mesh)
    print(f"extract_triangles_from_pyg4ometry_mesh -> {len(tris)} triangles")
    if tris:
        print(f"first triangle: {tris[0]}")
        return 0

    try:
        off_tris = extract_triangles_via_off(mesh)
        print(f"extract_triangles_via_off -> {len(off_tris)} triangles")
        if off_tris:
            print(f"first OFF triangle: {off_tris[0]}")
            return 0
    except Exception as exc:
        print(f"extract_triangles_via_off failed: {exc}")

    polygons = maybe_call(mesh, ["polygons"])
    if polygons is not None:
        try:
            # polygons is an untyped pyg4ometry container narrowed to object.
            polygon_list = list(polygons)  # type: ignore[call-overload]
        except TypeError:
            polygon_list = []
        print(f"polygons: {len(polygon_list)}")
        if polygon_list:
            poly = polygon_list[0]
            for line in describe_object("polygon[0]", poly):
                print(line)
            raw_vertices = maybe_call(poly, ["vertices", "verts", "points"])
            print(f"polygon[0] vertices attr: {short_repr(raw_vertices)}")
            if raw_vertices is not None:
                try:
                    # Same as above: untyped pyg4ometry container.
                    verts = list(raw_vertices)  # type: ignore[call-overload]
                except TypeError:
                    verts = []
                print(f"polygon[0] vertex count: {len(verts)}")
                if verts:
                    vertex = verts[0]
                    for line in describe_object("vertex[0]", vertex):
                        print(line)
                    print(f"numeric_triplet(vertex[0]) -> {numeric_triplet(vertex)}")
                    if hasattr(vertex, "pos"):
                        pos = vertex.pos
                        for line in describe_object("vertex[0].pos", pos):
                            print(line)
                        print(
                            f"numeric_triplet(vertex[0].pos) -> {numeric_triplet(pos)}"
                        )

    vertices = maybe_call(mesh, ["vertices", "verts", "vertexList", "points"])
    faces = maybe_call(mesh, ["faces", "facets", "triangles", "polygons"])
    print(f"mesh vertices attr: {short_repr(vertices)}")
    print(f"mesh faces attr: {short_repr(faces)}")
    return 6


@contextmanager
def _mesh_resolution(segments: int) -> Iterator[None]:
    """Make solids created meanwhile use ``segments`` slices and stacks.

    pyg4ometry's GDML reader has no resolution argument: each solid copies a
    global default when it is created."""
    from pyg4ometry import config

    changed = [
        (solid, key, getattr(solid, key))
        for solid in vars(config.SolidDefaults).values()
        for key in ("nslice", "nstack")
        if hasattr(solid, key)
    ]
    for solid, key, _default in changed:
        setattr(solid, key, segments)
    try:
        yield
    finally:
        for solid, key, default in changed:
            setattr(solid, key, default)


def without_reason(message: str, name: str) -> str:
    """A fallback diagnostic for this file or solid without the error's text."""
    for start, end in (
        (f"pyg4ometry could not read {name}", "; using the Python solid mesher"),
        (f"pyg4ometry mesh failed for {name}", "; using the Python mesher"),
    ):
        if message.startswith(start) and end in message:
            return start + message[message.rindex(end) :]
    return message


# The folders of an absolute path.
_FOLDERS = re.compile(
    r"""(?<![\w.)\]/\\])(?:[A-Za-z]:)?(?:[\\/]+[^\\/\s'"<>|:]+)+[\\/]+"""
)


class Pyg4ometrySceneBuilder(GDMLSceneBuilder):
    """Scene builder that asks pyg4ometry to tessellate each GDML solid.

    The XML traversal remains local because it gives stable names/paths and lets
    the same WebGL frontend work without depending on pyg4ometry in the browser.
    """

    def parse(self) -> None:
        self.backend_name = "pyg4ometry"
        super().parse()
        try:
            import pyg4ometry.gdml  # noqa: F401
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                "pyg4ometry is not installed. Install it in this environment or use --backend python."
            ) from exc

        try:
            if self.has_files:
                # The native reader would independently open file references,
                # bypassing our path, scope and cycle checks.
                raise ValueError("external files require the shared GDML reader")
            with _mesh_resolution(self.segments):
                registry = _read_registry(self.gdml)
            solid_dict = getattr(registry, "solidDict", None)
            if solid_dict is None:
                raise RuntimeError(
                    "Could not find pyg4ometry registry.solidDict after reading GDML."
                )
        except Exception as exc:
            self.pyg4ometry_read_error = exc
            self.pyg4ometry_solids = {}
            dangling = sum(
                d.count
                for d in self.scene.diagnostics.values()
                if d.code == "missing-solid-reference"
            )
            hint = (
                f" The file has {dangling} dangling solid reference(s); see the "
                "missing-solid-reference diagnostics."
                if dangling
                else ""
            )
            self.scene.diagnose(
                "pyg4ometry-fallback",
                "warning",
                "backend",
                "GDML",
                f"pyg4ometry could not read {self.gdml.name} "
                f"({type(exc).__name__}: {self._reason(exc)}); using the Python solid mesher "
                f"for every solid.{hint}",
                identifier=self.gdml.name,
                backend="pyg4ometry",
            )
            return
        self.pyg4ometry_solids = solid_dict

    def _solid_and_parts(self, ref: str) -> Iterator[tuple[str, ET.Element]]:
        """A solid and all solids that it is made of."""
        pending, seen = [ref], set()
        while pending:
            name = pending.pop()
            el = self.solids.get(name)
            if el is None or name in seen:
                continue
            seen.add(name)
            yield name, el
            pending.append(el.get("solid", ""))  # reflectedSolid
            pending.extend(
                part.get("ref", "")
                for part in el.iter()
                # Booleans, scaledSolid and the nodes of a multiUnion
                if tag_name(part) in {"first", "second", "solidref", "solid"}
            )

    def _contains_rejected_solid(self, ref: str) -> bool:
        """Whether Geant4 rejects a solid, or one that it is made of."""
        return bool(self.rejected_solids) and any(
            name in self.rejected_solids for name, _ in self._solid_and_parts(ref)
        )

    def _missed_unit(self, ref: str) -> str:
        """What in this solid, or one that it is made of, has a unit that Geant4
        applies but pyg4ometry's reader ignores; empty if nothing."""
        for _, el in self._solid_and_parts(ref):
            kind = tag_name(el)
            if kind == "scaledSolid" and any(
                QUANTITY_UNITS.get(scale.get("unit"), 1.0) != 1
                for scale in children(el, "scale")
            ):
                return "scale"
            if kind == "tessellated" and any(
                LEN_UNITS.get(facet.get("lunit"), 1.0) != 1 for facet in el
            ):
                return "facet"
        return ""

    def _moves_first_operand(self, ref: str) -> bool:
        """Whether a Boolean, or one it is made of, transforms its first
        operand, which pyg4ometry's reader ignores."""
        pending, seen = [ref], set()
        while pending:
            name = pending.pop()
            el = self.solids.get(name)
            if el is None or name in seen or tag_name(el) not in BOOLEAN_SOLIDS:
                continue
            seen.add(name)
            for part in el:
                tag = tag_name(part)
                if tag.startswith(("firstposition", "firstrotation")):
                    return True
                if tag in {"first", "second"}:
                    pending.append(part.get("ref", ""))
        return False

    def _reason(self, exc: Exception) -> str:
        """The error's text without local folders, which exports must not hold."""
        if isinstance(exc, OSError) and exc.strerror:
            return exc.strerror
        text = str(exc)
        temporary = re.escape(os.path.join(tempfile.gettempdir(), _COPY_PREFIX))
        text = re.sub(rf"{temporary}\w+[\\/]", "", text)
        # First the known folders, whose names may contain spaces.
        for folder in (self.gdml.parent, self.gdml.resolve().parent):
            if folder.name:
                text = text.replace(f"{folder}{os.sep}", "")
        return shorten(_FOLDERS.sub("", text), 240)

    def _diagnose_fallback(self, ref: str, message: str) -> None:
        self.scene.diagnose(
            "pyg4ometry-fallback",
            "warning",
            "backend",
            "solid",
            message,
            identifier=ref,
            backend="pyg4ometry",
        )

    def solid_mesh(
        self, ref: str, depth: int = 0, ancestors: frozenset[str] = frozenset()
    ) -> tuple[list[Triangle], str]:
        if (
            ref in self.generated_solids
            or getattr(self, "pyg4ometry_read_error", None) is not None
        ):
            return super().solid_mesh(ref, depth, ancestors)
        key = f"pyg4ometry:{ref}"
        if key in self.mesh_cache:
            return self.mesh_cache[key]
        if self._contains_rejected_solid(ref):
            self.mesh_cache[key] = super().solid_mesh(ref, depth, ancestors)
            return self.mesh_cache[key]
        solid = getattr(self, "pyg4ometry_solids", {}).get(ref)
        reason = ""
        tris: list[Triangle] = []
        if solid is None:
            reason = f"pyg4ometry missing solid reference: {ref}"
        elif self._moves_first_operand(ref):
            reason = f"pyg4ometry ignores the first operand's transform in {ref}"
        elif part := self._missed_unit(ref):
            reason = f"pyg4ometry ignores the unit of a {part} in {ref}"
        elif not callable(getattr(solid, "mesh", None)):
            reason = f"pyg4ometry solid has no mesh() method: {ref}"
        else:
            try:
                tris = extract_triangles_from_pyg4ometry_mesh(solid.mesh())
            except Exception as exc:
                reason = f"pyg4ometry mesh failed for {ref}: {self._reason(exc)}"
            else:
                if not tris:
                    reason = f"pyg4ometry returned no extractable triangles for {ref}"
                elif not has_volume(tris, self.solids.get(ref)):
                    reason = f"pyg4ometry returned a mesh without volume for {ref}"
        if reason:
            # Fall back to the Python mesher (exact Booleans included) and
            # remember the result: every placement of the solid would
            # otherwise ask pyg4ometry again.
            self._diagnose_fallback(ref, f"{reason}; using the Python mesher.")
            self.mesh_cache[key] = super().solid_mesh(ref, depth, ancestors)
            return self.mesh_cache[key]
        self.solid_fidelity[ref] = "exact"
        self.mesh_cache[key] = (tris, f"pyg4ometry/{type(solid).__name__}")
        return self.mesh_cache[key]
