"""Normalize supported GDML daughter constructs before shared traversal."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from pathlib import Path

from . import geometry as g


def _required(el: ET.Element, tag: str) -> ET.Element:
    result = g.child(el, tag)
    if result is None:
        raise ValueError(f"missing <{tag}>")
    return result


def _number(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite dimension")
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
        extent = g.angle(attrs, "deltaphi", 360)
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
            volume.element.remove(el)
            for i, (pv, solid) in enumerate(copies):
                pv.set("name", f"{el.get('name', ref)}[{i}]")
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


def resolve_files(builder: g.GDMLSceneBuilder) -> None:
    """Read each dependency once in its own expression and reference scope."""
    root = builder.gdml.resolve()
    loaded: dict[Path, tuple[str, str]] = {}

    def visit(document: g.GDMLSceneBuilder, stack: tuple[Path, ...]) -> None:
        structure = _required(document.root, "structure")
        for parent in structure:
            for pv in g.children(parent, "physvol"):
                file = g.child(pv, "file")
                if file is None:
                    continue
                builder.has_files = True
                name = file.get("name", "")
                try:
                    path = (stack[-1].parent / name).resolve()
                    if (
                        not name
                        or Path(name).is_absolute()
                        or not path.is_relative_to(root.parent)
                    ):
                        raise ValueError(
                            "expected a relative file within the input directory"
                        )
                    if path in stack or len(stack) >= 64:
                        raise ValueError("cyclic or excessively nested file reference")
                    if path not in loaded:
                        if not path.is_file():
                            raise ValueError("missing file")
                        nested = g.GDMLSceneBuilder(
                            path, builder.quality, False, False, 0, 0
                        )
                        nested.scene = builder.scene
                        prefix = _merge_document(builder, nested, len(loaded) + 1)
                        loaded[path] = (prefix, nested.world)
                        builder.dependencies[path] = g.source_digest(path).split(":")[1]
                        visit(nested, (*stack, path))
                    prefix, world = loaded[path]
                    target = (
                        prefix + file.attrib["volname"]
                        if file.get("volname")
                        else world
                    )
                    if (
                        target not in builder.volumes
                        and target not in builder.assemblies
                    ):
                        raise ValueError(f"unknown volume {target}")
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
                        f"Cannot expand file {Path(name).name!r} in {owner!r} at {pv.get('name', 'physvol')!r}: {reason}",
                        identifier=f"{owner}/{pv.get('name', Path(name).name)}",
                    )
                    continue
                pv.remove(file)
                ET.SubElement(pv, "volumeref", ref=target)

    visit(builder, (root,))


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
                "world",
            }
            and "ref" in node.attrib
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
        # Tet and tessellated facet vertices name positions without a reference.
        for key in ("vertex1", "vertex2", "vertex3", "vertex4"):
            if key in node.attrib:
                node.set(key, prefix + node.attrib[key])
    solids = list(_required(nested.root, "solids"))
    for solid in solids:
        if g.tag_name(solid) == "loop":
            solids.extend(solid)  # its solids, once per nesting level
        elif "name" in solid.attrib:
            solid.set("name", prefix + solid.attrib["name"])
    nested._parse_local()
    builder.solids.update(nested.solids)
    builder.volumes.update(nested.volumes)
    builder.assemblies.update(nested.assemblies)
    builder.positions.update(nested.positions)
    builder.rotations.update(nested.rotations)
    builder.scales.update(nested.scales)
    return prefix
