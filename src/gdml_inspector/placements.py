"""Normalize supported GDML daughter constructs before shared traversal."""

from __future__ import annotations

import math
import os
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from pathlib import Path

from . import geometry as g
from . import loops, xmlfile


def _required(el: ET.Element, tag: str) -> ET.Element:
    result = g.child(el, tag)
    if result is None:
        raise ValueError(f"missing <{tag}>")
    return result


def _number(text: str) -> float:
    value = g.plain_number(text)
    if value is None:
        raise ValueError(f"{g.quoted(text)} is not a number")
    return value


def _count(text: str) -> int:
    value = _number(text)
    if not value.is_integer() or not 1 <= value <= 100_000:
        raise ValueError("expected an integer copy count between 1 and 100000")
    return int(value)


def _slices(
    el: ET.Element, mother: ET.Element, shape: ET.Element
) -> list[tuple[ET.Element, ET.Element]]:
    """Return local transforms paired with the solid of each copy."""
    division = g.tag_name(el) == "divisionvol"
    if division:
        axis = {
            "kXAxis": "x",
            "kYAxis": "y",
            "kZAxis": "z",
            "kPhi": "phi",
            "kRho": "rho",
        }[el.attrib["axis"]]
        unit = (g.ANGLE_UNITS if axis == "phi" else g.LEN_UNITS)[el.get("unit")]
        width = _number(el.get("width", "0")) * unit
        offset = _number(el.get("offset", "0")) * unit
    else:
        along = _required(el, "replicate_along_axis")
        direction = _required(along, "direction")
        axes = [
            key
            for key in ("x", "y", "z", "rho", "phi")
            if _number(direction.get(key, "0"))
        ]
        if len(axes) != 1:
            raise ValueError("expected one replica axis")
        axis = axes[0]
        units = g.ANGLE_UNITS if axis == "phi" else g.LEN_UNITS
        w = _required(along, "width")
        off = g.child(along, "offset")
        width = _number(w.attrib["value"]) * units[w.get("unit")]
        offset = (
            0.0
            if off is None
            else _number(off.attrib["value"]) * units[off.get("unit")]
        )

    kind = g.tag_name(mother)
    if not (
        (kind == "box" and axis in ("x", "y", "z"))
        or (kind == "tube" and axis in ("rho", "phi", "z"))
    ):
        raise ValueError(f"unsupported {kind} along {axis}")
    if g.tag_name(shape) != kind:
        raise ValueError(f"expected a {kind} daughter")
    attrs = mother.attrib
    if axis == "phi":
        extent = min(g.angle(attrs, "deltaphi", 360), g.FULL_TURN)
        start = g.angle(attrs, "startphi") if division else 0.0
    elif axis == "rho":
        start = g.length(attrs, "rmin")
        extent = g.length(attrs, "rmax") - start
        if not division:
            start = 0.0
    else:
        extent = g.length(attrs, axis)
        start = -extent / 2
        if not division and offset:
            raise ValueError("nonzero Cartesian replica offset")
    number = el.get("number", "0")
    if division and _number(number) <= 0 and width > 0:
        n = _count(str(math.floor((extent - offset) / width + 1e-10)))
    else:
        n = _count(number)
    if division and width <= 0:
        width = (extent - offset) / n
    if width <= 0 or extent <= 0:
        raise ValueError("expected positive width and mother extent")
    if division:
        if offset < 0 or offset + n * width > extent + 1e-8:
            raise ValueError("division exceeds mother")
    elif not math.isclose(n * width, extent, rel_tol=1e-8, abs_tol=1e-8):
        raise ValueError("replicas must fill the mother")
    result = []
    template = g.solid_params(mother if division else shape)
    for i in range(n):
        pv = ET.Element("physvol")
        low = start + offset + i * width
        center = low + width / 2
        if division or axis in ("phi", "rho"):
            dims = {k: str(v) for k, v in template.items()}
            if axis == "phi":
                dims.update(startphi=str(-width / 2), deltaphi=str(width))
            elif axis == "rho":
                dims.update(rmin=str(low), rmax=str(low + width))
            else:
                dims[axis] = str(width)
            solid = ET.Element(kind, dims)
        else:
            solid = shape
        if axis == "phi":
            ET.SubElement(pv, "rotation", z=str(-center), unit="rad")
        elif axis != "rho":
            ET.SubElement(pv, "position", {axis: str(center), "unit": "mm"})
        result.append((pv, solid))
    return result


def _parameters(
    el: ET.Element, shape: ET.Element
) -> list[tuple[ET.Element, ET.Element]]:
    entries = g.children(_required(el, "parameterised_position_size"), "parameters")
    if len(entries) != _count(el.attrib["ncopies"]) or g.tag_name(shape) != "box":
        raise ValueError("expected ncopies box parameters")
    result = []
    for i, entry in enumerate(entries, 1):
        if _count(entry.get("number", str(i))) != i:
            raise ValueError("expected consecutive parameters starting at 1")
        dims = _required(entry, "box_dimensions")
        if dims.get("lunit") not in g.LEN_UNITS or any(
            _number(dims.attrib[k]) <= 0 for k in "xyz"
        ):
            raise ValueError("invalid box dimensions or unit")
        pv = ET.Element("physvol")
        for item in entry:
            if item is dims:
                continue
            if g.tag_name(item) not in {
                "position",
                "positionref",
                "rotation",
                "rotationref",
            }:
                raise ValueError(f"unsupported parameter {g.tag_name(item)}")
            pv.append(item)
        result.append((pv, ET.Element("box", dims.attrib)))
    return result


def expand(builder: g.GDMLSceneBuilder) -> None:
    """Replace only fully understood declarations. Keep failures for reporting."""
    # A resized daughter cannot reuse slices computed against its original
    # shape. Check the original declarations independently of their order.
    subdivided = {
        v.name
        for v in builder.volumes.values()
        if any(g.tag_name(d) in {"divisionvol", "replicavol"} for d in v.element)
    }
    for volume in list(builder.volumes.values()):
        for index, el in enumerate(list(volume.element)):
            tag = g.tag_name(el)
            if tag not in g.UNSUPPORTED_DAUGHTERS or tag == "loop":
                continue  # a <loop> still here was already diagnosed
            try:
                if tag == "file":
                    raise ValueError("use a file inside a physvol")
                ref = _required(el, "volumeref").attrib["ref"]
                daughter = builder.volumes[ref]
                shape = builder.solids[daughter.solid]
                needed = [daughter.solid]
                if tag != "paramvol":  # the others divide the mother's solid
                    needed.append(volume.solid)
                for name in needed:
                    if name in builder.rejected_solids:
                        raise ValueError(f"solid {name!r} is invalid")
                if tag == "paramvol":
                    copies = _parameters(el, shape)
                else:
                    copies = _slices(el, builder.solids[volume.solid], shape)
                if ref in subdivided and any(solid is not shape for _, solid in copies):
                    raise ValueError("nested division of a resized daughter")
            except (KeyError, ValueError, OverflowError) as exc:
                # Report even if an earlier placement exhausts the mesh budget.
                reason = (
                    f"missing or unsupported key {exc}"
                    if isinstance(exc, KeyError)
                    else str(exc)
                )
                reason = g.shorten(reason, 160)
                builder.scene.diagnose(
                    "unsupported-daughter",
                    "warning",
                    "unsupported",
                    tag,
                    f"Unsupported GDML daughter construct {tag!r} in volume "
                    f"{volume.name!r}; not expanded ({reason})",
                    identifier=volume.name,
                )
                continue
            variants: dict[tuple[tuple[str, str], ...], str] = {}
            builder.expanded[id(el)] = [pv for pv, _ in copies]
            volume.element.remove(el)
            for i, (pv, solid) in enumerate(copies):
                pv.set("name", f"{el.get('name', ref)}[{i}]")
                pv.set("copynumber", str(i))
                target = ref
                if solid is not shape:
                    key = tuple(sorted(solid.attrib.items()))
                    if key not in variants:
                        target = f"{ref}@{volume.name}.{index}.{i}"
                        while (
                            target in builder.volumes
                            or target in builder.solids
                            or target in builder.assemblies
                        ):
                            target += "_"
                        solid.set("name", target)
                        builder.solids[target] = solid
                        builder.generated_solids.add(target)
                        builder.volumes[target] = g.VolumeDef(
                            target, daughter.material, target, daughter.element, 0
                        )
                        variants[key] = target
                    target = variants[key]
                ET.SubElement(pv, "volumeref", ref=target)
                volume.element.append(pv)


def _solid_references(solid: ET.Element) -> Iterator[tuple[ET.Element, str]]:
    """The elements and attributes with which a solid names the solids it is made of."""
    kind = g.tag_name(solid)
    if kind in g.BOOLEAN_SOLIDS or kind == "scaledSolid":
        for part in solid:
            if g.tag_name(part) in {"first", "second", "solidref"}:
                yield part, "ref"
    elif kind == "multiUnion":
        for node in g.children(solid, "multiUnionNode"):
            for part in g.children(node, "solid"):
                yield part, "ref"
    elif kind == "reflectedSolid":
        yield solid, "solid"


def _same_shape(a: ET.Element, b: ET.Element) -> bool:
    """Whether two solids without parts of their own differ only in name."""
    return (
        g.tag_name(a) == g.tag_name(b)
        and not len(a)
        and not len(b)
        and {**a.attrib, "name": ""} == {**b.attrib, "name": ""}
    )


class _SharedNames:
    """Solid and volume names across files, as Geant4 resolves them.

    Geant4 keeps all solids and volumes in global stores and uses the first
    one of a name, in reading order: a file's solids, then its volumes, reading
    external files where they are placed. Assemblies and definitions stay
    separate per file. Definitions keep their file's prefix here, and references
    are redirected to the first definition, with a warning."""

    def __init__(self, builder: g.GDMLSceneBuilder) -> None:
        self.builder = builder
        # Plain name -> (prefixed name, file) of the first definition.
        self.solids: dict[str, tuple[str, str]] = {}
        self.volumes: dict[str, tuple[str, str]] = {}
        self.open: list[str] = []  # volumes whose daughters are being read
        self.reported: set[tuple[str, str]] = set()

    def read_solids(
        self, document: g.GDMLSceneBuilder, prefix: str, section: ET.Element
    ) -> None:
        for solid in section:
            name = solid.get("name", "")
            if document.solids.get(name) is not solid:
                continue
            for part, key in _solid_references(solid):
                self.redirect_solid(document, prefix, part, key)
            self.solids.setdefault(
                name.removeprefix(prefix), (name, document.gdml.name)
            )

    def read_volume(
        self, document: g.GDMLSceneBuilder, prefix: str, element: ET.Element
    ) -> None:
        """Open a <volume> and resolve its solid and daughters."""
        name = element.get("name", "")
        volume = document.volumes.get(name)
        if volume is not None and volume.element is element:
            solidref = g.child(element, "solidref")
            self.redirect_solid(document, prefix, solidref)
            if solidref is not None:
                volume.solid = solidref.get("ref", "")
        self.volumes.setdefault(name.removeprefix(prefix), (name, document.gdml.name))
        self.open.append(name)

    def redirect_solid(
        self,
        document: g.GDMLSceneBuilder,
        prefix: str,
        ref: ET.Element | None,
        key: str = "ref",
    ) -> None:
        if ref is None or key not in ref.attrib:
            return
        own = ref.attrib[key]
        first, file = self.solids.get(own.removeprefix(prefix), (own, ""))
        if first != own:
            if own in document.solids and not _same_shape(
                document.solids[own], self.builder.solids[first]
            ):
                self._report("solid", document, prefix, own, file)
            ref.set(key, first)

    def volume(self, document: g.GDMLSceneBuilder, prefix: str, own: str) -> str:
        """The volume or assembly a reference in ``document`` places."""
        if own in document.assemblies:
            return own
        first, file = self.volumes.get(own.removeprefix(prefix), (own, ""))
        if first == own:
            return own
        if first in self.open and own in document.volumes:
            plain = own.removeprefix(prefix)
            self.builder.scene.diagnose(
                "external-file",
                "error",
                "reference",
                "volume",
                f"{document.gdml.name} places its volume {plain!r} inside the volume "
                f"{plain!r} of {file}. Geant4 takes them for the same volume and "
                "cannot load the file; showing them as two.",
                identifier=own,
            )
            return own
        if own in document.volumes:
            self._report("volume", document, prefix, own, file)
        return first

    def _report(
        self,
        kind: str,
        document: g.GDMLSceneBuilder,
        prefix: str,
        own: str,
        file: str,
    ) -> None:
        if (kind, own) in self.reported:
            return
        self.reported.add((kind, own))
        self.builder.scene.diagnose(
            "duplicate-definition",
            "warning",
            "reference",
            kind,
            f"Duplicate GDML {kind} definition: {own.removeprefix(prefix)} in "
            f"{document.gdml.name} (using the first, from {file})",
            identifier=own,
        )


_SURFACES = {"skinsurface", "bordersurface"}
_PLACEMENTS = {"physvol", "replicavol", "divisionvol", "paramvol"}


def _read_optical_surfaces(
    builder: g.GDMLSceneBuilder, prefix: str, solids: ET.Element
) -> None:
    builder.reading_order.extend(
        (prefix, surface) for surface in g.children(solids, "opticalsurface")
    )


def resolve_files(builder: g.GDMLSceneBuilder) -> None:
    """Read each dependency once in its own expression scope."""
    materials: set[str] = set()  # those read so far
    if not any(g.tag_name(el) == "file" for el in builder.root.iter()):
        own = g.material_names(*g.children(builder.root, "materials"))
        for section in builder.root:
            tag = g.tag_name(section)
            if tag == "materials":
                builder.reading_order.append(("", section))
                materials |= g.material_names(section)
            elif tag == "solids":
                _read_optical_surfaces(builder, "", section)
            elif tag == "structure":
                for el in section:
                    if g.tag_name(el) in _SURFACES:
                        builder.reading_order.append(("", el))
                    elif g.tag_name(el) == "volume":
                        builder.reading_order.append(("", el))
                        builder.check_material(el, materials, own)
                        builder.reading_order.extend(
                            ("", pv) for pv in el if g.tag_name(pv) in _PLACEMENTS
                        )
                builder.check_scales(section)
        return
    root = builder.gdml.resolve()
    loaded: dict[Path, tuple[str, g.GDMLSceneBuilder]] = {}
    names = _SharedNames(builder)
    # Files whose setups were reported, and why the others have no world.
    reported: set[Path] = set()
    no_world: dict[Path, str] = {}

    def visit(
        document: g.GDMLSceneBuilder, prefix: str, stack: tuple[Path, ...]
    ) -> None:
        own = g.material_names(*g.children(document.root, "materials"))
        for section in document.root:
            tag = g.tag_name(section)
            if tag == "materials":
                builder.reading_order.append((prefix, section))
                # Geant4 shares materials between files, in reading order.
                materials.update(g.material_names(section))
            elif tag == "solids":
                _read_optical_surfaces(builder, prefix, section)
                names.read_solids(document, prefix, section)
            elif tag == "structure":
                read_structure(document, prefix, stack, section, own)

    def read_structure(
        document: g.GDMLSceneBuilder,
        prefix: str,
        stack: tuple[Path, ...],
        structure: ET.Element,
        own: set[str],
    ) -> None:
        for parent in structure:
            is_volume = g.tag_name(parent) == "volume"
            if is_volume:
                builder.reading_order.append((prefix, parent))
                names.read_volume(document, prefix, parent)
                builder.check_material(parent, materials, own)
            elif g.tag_name(parent) in _SURFACES:
                builder.reading_order.append((prefix, parent))
            for pv in parent:
                ref = g.child(pv, "volumeref")
                if ref is not None and "ref" in ref.attrib:
                    ref.set("ref", names.volume(document, prefix, ref.attrib["ref"]))
                file = g.child(pv, "file") if g.tag_name(pv) == "physvol" else None
                if file is None:
                    if is_volume and g.tag_name(pv) in _PLACEMENTS:
                        builder.reading_order.append((prefix, pv))
                    continue
                builder.has_files = True
                name = file.get("name", "")
                shown = xmlfile.file_name(name)
                try:
                    path = (stack[-1].parent / name).resolve()
                    if name and not os.path.isdir(path):
                        builder.referenced.add(path)
                    if (
                        not name
                        or Path(name).is_absolute()
                        or not path.is_relative_to(root.parent)
                    ):
                        raise ValueError(
                            "expected a relative file within the input directory"
                        )
                    shown = _path_below(root.parent, path, shown)
                    if path in stack or len(stack) >= 64:
                        raise ValueError("cyclic or excessively nested file reference")
                    if path not in loaded:
                        if not path.is_file():
                            raise ValueError("missing file")
                        nested = g.GDMLSceneBuilder(
                            path,
                            builder.quality,
                            False,
                            False,
                            0,
                            0,
                            input_directory=root.parent,
                            referenced=builder.referenced,
                        )
                        nested.scene = builder.scene
                        nested.placement_names = builder.placement_names
                        file_prefix = _merge_document(builder, nested, len(loaded) + 1)
                        loaded[path] = (file_prefix, nested)
                        builder.dependencies[path] = g.source_digest(path).split(":")[1]
                        builder.dependencies.update(nested.dependencies)
                        visit(nested, file_prefix, (*stack, path))
                    file_prefix, nested = loaded[path]
                    target = names.volume(
                        nested,
                        file_prefix,
                        file_prefix + file.attrib["volname"]
                        if file.get("volname")
                        else nested.world,
                    )
                    if (
                        target not in builder.volumes
                        and target not in builder.assemblies
                    ):
                        if file.get("volname"):
                            raise ValueError(f"unknown volume {target}")
                        if path not in no_world:
                            no_world[path] = nested.setups.missing_text(
                                nested.world, file_prefix
                            )
                        raise ValueError(no_world[path])
                    if not file.get("volname") and path not in reported:
                        reported.add(path)
                        # The main file can be a link with the name of another file.
                        same = shown == builder.gdml.name
                        label = f"{shown} (external file)" if same else shown
                        builder.diagnose_setups(label, nested, file_prefix)
                except (
                    ValueError,
                    RuntimeError,
                    OSError,
                    ET.ParseError,
                    StopIteration,
                ) as exc:
                    reason = (
                        str(exc)
                        if isinstance(exc, (ValueError, ET.ParseError))
                        else type(exc).__name__
                    )
                    owner = parent.get("name", "")
                    builder.scene.diagnose(
                        "external-file",
                        "error",
                        "reference",
                        "file",
                        f"Cannot expand file {shown!r} in {owner!r} at {pv.get('name', 'physvol')!r}: {reason}",
                        identifier=f"{owner}/{pv.get('name', shown)}",
                    )
                    continue
                pv.remove(file)
                loops.record_names(document, ET.SubElement(pv, "volumeref", ref=target))
                if is_volume:
                    builder.reading_order.append((prefix, pv))
            if is_volume:
                names.open.pop()
        builder.check_scales(structure)

    visit(builder, "", (root,))
    builder.world = names.volume(builder, "", builder.world)


def _path_below(directory: Path, path: Path, name: str) -> str:
    """A file for messages: files in different folders can have the same name. Only
    folders that exist in the input directory are shown. The reference to a missing
    file can be an absolute path of another system, which must not be shown."""
    if path.is_file():
        return path.relative_to(directory).as_posix()
    if path.parent.is_relative_to(directory) and path.parent.is_dir():
        return (path.parent.relative_to(directory) / name).as_posix()
    return name


def _merge_document(
    builder: g.GDMLSceneBuilder, nested: g.GDMLSceneBuilder, index: int
) -> str:
    """Namespace a dependency before registering its definitions."""
    prefix = f"file{index}::"
    while any(
        key.startswith(prefix)
        for store in (
            builder.volumes,
            builder.assemblies,
            builder.solids,
            builder.positions,
            builder.rotations,
            builder.scales,
        )
        for key in store
    ):
        prefix = "_" + prefix
    for node in nested.root.iter():
        tag = g.tag_name(node)
        if (
            tag
            in {
                "solidref",
                "volumeref",
                "positionref",
                "rotationref",
                "scaleref",
                "firstpositionref",
                "firstrotationref",
                "first",
                "second",
                "solid",
                "world",
            }
            and "ref" in node.attrib
            and (tag != "world" or node.attrib["ref"])  # an empty one names no volume
        ):
            node.set("ref", prefix + node.attrib["ref"])
        if (
            tag
            in {
                "volume",
                "assembly",
                "position",
                "rotation",
                "scale",
            }
            and "name" in node.attrib
        ):
            node.set("name", prefix + node.attrib["name"])
        if tag == "reflectedSolid" and "solid" in node.attrib:
            node.set("solid", prefix + node.attrib["solid"])
        # Tet and tessellated facet vertices name positions without a reference.
        for key in ("vertex1", "vertex2", "vertex3", "vertex4"):
            if key in node.attrib:
                node.set(key, prefix + node.attrib[key])
    solids = [el for section in g.children(nested.root, "solids") for el in section]
    for solid in solids:
        if g.tag_name(solid) == "loop":
            solids.extend(solid)  # its solids, once per nesting level
        elif "name" in solid.attrib:
            solid.set("name", prefix + solid.attrib["name"])
    nested._parse_local()
    builder.scopes[prefix] = g.FileScope(
        nested.constants, nested.matrices, g.children(nested.root, "materials")
    )
    builder.solids.update(nested.solids)
    builder.rejected_solids.update(nested.rejected_solids)
    builder.volumes.update(nested.volumes)
    builder.assemblies.update(nested.assemblies)
    builder.positions.update(nested.positions)
    builder.rotations.update(nested.rotations)
    builder.scales.update(nested.scales)
    return prefix
