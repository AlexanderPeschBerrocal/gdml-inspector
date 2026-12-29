"""A semantic model of a GDML file for comparison, built without meshing.

``--diff`` used to compare the objects a viewer export drew, so a solid that
failed to mesh vanished from the comparison and only Boolean solids' own
(empty) attributes were compared. This module instead walks the placement
tree like an export does but records every placement, and describes each
referenced solid and material by content (issue #88):

- A solid is flattened to ``{key: (kind, value)}``. Keys follow the element
  tree: ``rmax``, ``zplane[1].rmin``, ``second.solid.x``,
  ``second.position.z``. Named references -- Boolean operands, define
  positions and rotations, tessellated vertices -- are inlined, so renaming a
  definition or moving it in the file changes nothing.
- Values carry a kind: ``length`` (mm), ``angle`` (rad), ``number``
  (dimensionless, or a quantity in its own fixed unit) or ``text``. Each kind
  has its own tolerance.
- A material is described by density, state, Z/atom and its composition,
  recursing through elements and isotopes. Components are sorted by their
  own description, so declaration order and names do not matter.
- Whatever cannot be described -- a dangling or cyclic reference, a material
  defined outside the file -- is recorded as an issue, so a comparison can
  say it is incomplete instead of reporting "no difference".
"""

from __future__ import annotations

import hashlib
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from . import geometry as base

Value = tuple[str, float | str]

# Solid attributes holding angles; every other numeric solid attribute is a
# length unless it is listed as dimensionless. The names are spelled as in Geant4's
# reader (G4GDMLReadSolids.cc), which decides what a unit applies to.
_ANGLE_ATTRIBUTES = {
    "startphi",
    "deltaphi",
    "starttheta",
    "deltatheta",
    "theta",
    "phi",
    "alpha",
    "alpha1",
    "alpha2",
    "PhiTwist",
    "Theta",
    "Phi",
    "Alph",
    "twistedangle",
    "totphi",
    "inst",
    "outst",
}
_DIMENSIONLESS_ATTRIBUTES = {"numsides", "n", "zOrder", "scalingFactor", "nseg"}
# Attributes that mean something else in one type of solid.
_SPECIAL_ATTRIBUTES = {
    "cutTube": dict.fromkeys(
        ("lowX", "lowY", "lowZ", "highX", "highY", "highZ"), "number"
    ),
    "elcone": {"dx": "number", "dy": "number"},
    "reflectedSolid": dict.fromkeys(("sx", "sy", "sz"), "number")
    | dict.fromkeys(("rx", "ry", "rz"), "angle"),
}
_UNIT_ATTRIBUTES = {"lunit", "aunit", "unit"}
# Child elements that name another solid, and the transform each Boolean or
# multi-union child may carry, inline or by reference.
_SOLID_REFERENCES = {"first", "second", "solid", "solidref"}
_TRANSFORMS = {
    "position": "position",
    "rotation": "rotation",
    "firstposition": "position",
    "firstrotation": "rotation",
    "scale": "scale",
}
_VERTEX_ATTRIBUTES = {"vertex1", "vertex2", "vertex3", "vertex4"}

# Material quantities and the unit each is normalized to.
_DENSITY_UNITS = {
    None: 1.0,
    "": 1.0,
    "g/cm3": 1.0,
    "g/cm^3": 1.0,
    "mg/cm3": 1e-3,
    "kg/m3": 1e-3,
    "kg/m^3": 1e-3,
    "g/m3": 1e-6,
}
_MOLAR_MASS_UNITS = {None: 1.0, "": 1.0, "g/mole": 1.0, "g/mol": 1.0, "kg/mole": 1e3}
_MATERIAL_QUANTITIES = {"D": _DENSITY_UNITS, "atom": _MOLAR_MASS_UNITS}


@dataclass
class Description:
    """A flattened, name-independent description and what it lacks."""

    values: dict[str, Value] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.issues

    def signature(self) -> str:
        """A stable text form, for sorting and for equality of content."""
        return repr(sorted(self.values.items()))


@dataclass(slots=True)
class Placement:
    path: str
    volume: str
    solid: str
    material: str
    solidType: str
    # Row-major 3x4 world transform.
    matrix: tuple[float, ...]
    # Replica, division, parameterised and file daughters of this placement's
    # volume, described by their declared parameters only.
    unexpanded: Description
    # Digest of the solid's and material's descriptions: equal exactly when
    # their content is, whatever the definitions are called.
    content: str

    def __getitem__(self, key: str) -> object:
        # Lets diff.match_objects treat placements like its other records.
        return getattr(self, key)


@dataclass
class SemanticModel:
    source: Path
    placements: list[Placement]
    solids: dict[str, Description]
    materials: dict[str, Description]
    external_materials: set[str]
    diagnostics: list[base.DiagnosticDict]
    referenced: set[Path]  # the other files that the source names


class _StructureWalker(base.GDMLSceneBuilder):
    """Traverses the placement tree like an export but records every
    placement instead of meshing it, so nothing depends on tessellation,
    backends or budgets."""

    cache_local_matrices = True

    def __init__(self, gdml: Path) -> None:
        super().__init__(
            gdml,
            quality="fast",
            include_containers=True,
            include_world=True,
            max_objects=1 << 62,
            max_vertices=1 << 62,
        )
        self.placements: list[Placement] = []
        self.solid_descriptions: dict[str, Description] = {}
        self.material_descriptions: dict[str, Description] = {}
        self.external_materials: set[str] = set()
        self._per_volume: dict[str, tuple[str, str, Description]] = {}

    def add_volume(self, volume: base.VolumeDef, matrix: base.Mat4, path: str) -> None:
        cached = self._per_volume.get(volume.name)
        if cached is None:
            cached = self._per_volume[volume.name] = self._describe_volume(volume)
        solid_type, content, unexpanded = cached
        self.placements.append(
            Placement(
                path=path,
                volume=volume.name,
                solid=volume.solid,
                material=volume.material,
                solidType=solid_type,
                matrix=(*matrix[0], *matrix[1], *matrix[2]),
                unexpanded=unexpanded,
                content=content,
            )
        )

    def _describe_volume(self, volume: base.VolumeDef) -> tuple[str, str, Description]:
        solid = self.describer.solid(volume.solid)
        self.solid_descriptions[volume.solid] = solid
        material = self.material_descriptions.get(volume.material)
        if material is None and volume.material not in self.external_materials:
            material = self.describer.material(volume.material)
            if material is None:
                self.external_materials.add(volume.material)
            else:
                self.material_descriptions[volume.material] = material
        material_text = (
            material.signature()
            if material is not None
            else base.semantic_name(volume.material)
        )
        content = hashlib.sha256(
            (solid.signature() + "\0" + material_text).encode()
        ).hexdigest()
        solid_type = str(solid.values.get("type", ("text", "missing"))[1])
        return solid_type, content, _unexpanded(volume, self.describer)

    def walk(self) -> None:
        self.parse()
        self.describer = _Describer(self)
        world = self.volumes.get(self.world)
        if world is None:
            raise ValueError(f"World volume {self.world!r} was not found.")
        self.traverse(world, base.identity(), self.world)


# Never numbers, although some values are also names of units in expressions:
# formula "K" is potassium, not one kelvin.
_TEXT_ATTRIBUTES = frozenset(
    {"formula", "state", "ref", "unit", "lunit", "aunit", "axis", "volname"}
)


def _number(text: str, constants: dict[str, float]) -> float | None:
    try:
        return float(text)
    except ValueError:
        return base.evaluate_expression(text, constants)


class _Describer:
    def __init__(self, walker: _StructureWalker) -> None:
        self.walker = walker
        self.constants = walker.constants
        materials = base.child(walker.root, "materials")
        self.isotopes: dict[str, ET.Element] = {}
        self.elements: dict[str, ET.Element] = {}
        self.materials: dict[str, ET.Element] = {}
        if materials is not None:
            for el in materials:
                store = {
                    "isotope": self.isotopes,
                    "element": self.elements,
                    "material": self.materials,
                }.get(base.tag_name(el))
                name = el.attrib.get("name")
                if store is not None and name is not None:
                    store.setdefault(name, el)  # Geant4 uses the first
        self.solid_cache: dict[str, Description] = {}

    # --- solids ----------------------------------------------------------

    def solid(self, ref: str) -> Description:
        cached = self.solid_cache.get(ref)
        if cached is None:
            cached = Description()
            self._solid_into(ref, "", cached, frozenset())
            self.solid_cache[ref] = cached
        return cached

    def _solid_into(
        self, ref: str, prefix: str, out: Description, ancestors: frozenset[str]
    ) -> None:
        el = self.walker.solids.get(ref)
        if el is None:
            out.values[f"{prefix}type"] = ("text", "missing")
            out.issues.append(f"solid {ref!r} is not defined")
            return
        if ref in ancestors or len(ancestors) >= base.MAX_NESTING_DEPTH:
            out.values[f"{prefix}type"] = ("text", "cyclic")
            out.issues.append(f"solid {ref!r} refers to itself")
            return
        out.values[f"{prefix}type"] = ("text", base.tag_name(el))
        lunit, aunit = self._units(el.attrib, 1.0, 1.0)
        self._attributes(el, prefix, out, lunit, aunit)
        if base.tag_name(el) == "reflectedSolid":  # names its solid in an attribute
            part = el.attrib.get("solid", "")
            self._solid_into(part, f"{prefix}solid.", out, ancestors | {ref})
        self._children(el, prefix, out, lunit, aunit, ancestors | {ref})

    @staticmethod
    def _units(
        attrs: dict[str, str], lunit: float, aunit: float
    ) -> tuple[float, float]:
        length_unit = attrs.get("lunit") or attrs.get("unit")
        angle_unit = attrs.get("aunit") or attrs.get("unit")
        return (
            base.LEN_UNITS.get(length_unit, lunit) if length_unit else lunit,
            base.ANGLE_UNITS.get(angle_unit, aunit) if angle_unit else aunit,
        )

    def _attributes(
        self, el: ET.Element, prefix: str, out: Description, lunit: float, aunit: float
    ) -> None:
        special = _SPECIAL_ATTRIBUTES.get(base.tag_name(el), {})
        for key, text in el.attrib.items():
            if key in {"name", "solid"} or key in _UNIT_ATTRIBUTES:
                continue
            if key in _VERTEX_ATTRIBUTES:
                self._position_ref(text, f"{prefix}{key}", out)
                continue
            if key == "type":
                out.values[f"{prefix}{key}"] = ("text", text)
                continue
            value = _number(text, self.constants)
            if value is None:
                out.values[f"{prefix}{key}"] = ("text", text)
                out.issues.append(f"{prefix}{key}={base.quoted(text)} is not a number")
            elif key in _DIMENSIONLESS_ATTRIBUTES or special.get(key) == "number":
                out.values[f"{prefix}{key}"] = ("number", value)
            elif key in _ANGLE_ATTRIBUTES or special.get(key) == "angle":
                out.values[f"{prefix}{key}"] = ("angle", value * aunit)
            else:
                out.values[f"{prefix}{key}"] = ("length", value * lunit)

    def _children(
        self,
        el: ET.Element,
        prefix: str,
        out: Description,
        lunit: float,
        aunit: float,
        ancestors: frozenset[str],
    ) -> None:
        counts: dict[str, int] = {}
        for child_el in el:
            tag = base.tag_name(child_el)
            if tag in _SOLID_REFERENCES:
                # A Boolean's operands keep their role; a multi-union node's
                # or scaled solid's operand is its "solid".
                self._solid_into(
                    child_el.attrib.get("ref", ""),
                    f"{prefix}{'solid' if tag == 'solidref' else tag}.",
                    out,
                    ancestors,
                )
                continue
            transform = _TRANSFORMS.get(tag.removesuffix("ref"))
            if transform is not None:
                self._transform(child_el, tag, transform, prefix, out)
                continue
            index = counts.get(tag, 0)
            counts[tag] = index + 1
            child_prefix = f"{prefix}{tag}[{index}]."
            child_lunit, child_aunit = self._units(child_el.attrib, lunit, aunit)
            self._attributes(child_el, child_prefix, out, child_lunit, child_aunit)
            self._children(
                child_el, child_prefix, out, child_lunit, child_aunit, ancestors
            )

    def _transform(
        self, el: ET.Element, tag: str, kind: str, prefix: str, out: Description
    ) -> None:
        key = tag.removesuffix("ref")
        if tag.endswith("ref"):
            store = {
                "position": self.walker.positions,
                "rotation": self.walker.rotations,
                "scale": self.walker.scales,
            }[kind]
            name = el.attrib.get("ref", "")
            target = store.get(name)
            if target is None:
                out.issues.append(f"{kind} {name!r} is not defined")
                out.values[f"{prefix}{key}"] = ("text", "missing")
                return
            el = target
        self._vector(el, kind, f"{prefix}{key}", out)

    def _vector(self, el: ET.Element, kind: str, key: str, out: Description) -> None:
        unit_text = el.attrib.get("unit")
        if kind == "position":
            scale, value_kind = base.LEN_UNITS.get(unit_text, 1.0), "length"
        elif kind == "rotation":
            scale, value_kind = base.ANGLE_UNITS.get(unit_text, 1.0), "angle"
        else:
            scale, value_kind = 1.0, "number"
        default = 1.0 if kind == "scale" else 0.0
        for axis in ("x", "y", "z"):
            text = el.attrib.get(axis)
            value = default if text is None else _number(text, self.constants)
            if value is None:
                out.values[f"{key}.{axis}"] = ("text", text or "")
            else:
                out.values[f"{key}.{axis}"] = (value_kind, value * scale)

    def _position_ref(self, name: str, key: str, out: Description) -> None:
        target = self.walker.positions.get(name)
        if target is None:
            out.issues.append(f"position {name!r} is not defined")
            out.values[key] = ("text", "missing")
            return
        self._vector(target, "position", key, out)

    # --- materials -------------------------------------------------------

    def material(self, ref: str) -> Description | None:
        """The material's description, or None if it is not defined in the
        file (a Geant4 NIST material such as G4_Si is only a name)."""
        if ref not in self.materials:
            return None
        out = Description()
        self._material_into(ref, "material", "", out, frozenset())
        return out

    def _material_into(
        self,
        ref: str,
        kind: str,
        prefix: str,
        out: Description,
        ancestors: frozenset[str],
    ) -> None:
        store = {
            "material": self.materials,
            "element": self.elements,
            "isotope": self.isotopes,
        }[kind]
        el = store.get(ref)
        if el is None:
            out.values[f"{prefix}type"] = ("text", "external")
            out.values[f"{prefix}name"] = ("text", base.semantic_name(ref))
            out.issues.append(f"{kind} {ref!r} is not defined in the file")
            return
        key = f"{kind}:{ref}"
        if key in ancestors:
            out.values[f"{prefix}type"] = ("text", "cyclic")
            out.issues.append(f"{kind} {ref!r} refers to itself")
            return
        ancestors = ancestors | {key}
        out.values[f"{prefix}type"] = ("text", kind)
        for key, text in el.attrib.items():
            if key == "name":
                continue
            value = None if key in _TEXT_ATTRIBUTES else _number(text, self.constants)
            out.values[f"{prefix}{key}"] = (
                ("text", text) if value is None else ("number", value)
            )
            if value is None and key not in _TEXT_ATTRIBUTES:
                out.issues.append(
                    f"{key}={base.quoted(text)} of {kind} {ref!r} is not a number"
                )
        components: list[tuple[str, str, float | None, Description]] = []
        for child_el in el:
            tag = base.tag_name(child_el)
            if tag in {"fraction", "composite"}:
                component = Description()
                child_ref = child_el.attrib.get("ref", "")
                # Like G4GDMLReadMaterials, a fraction names an element before
                # a material; inside an element it names an isotope.
                if kind == "element":
                    child_kind = "isotope"
                elif child_ref in self.elements:
                    child_kind = "element"
                else:
                    child_kind = "material"
                self._material_into(child_ref, child_kind, "", component, ancestors)
                amount = _number(child_el.attrib.get("n", ""), self.constants)
                if amount is None:
                    out.issues.append(
                        f"{tag} n={base.quoted(child_el.get('n'))} of {kind} {ref!r} "
                        "is not a number"
                    )
                components.append((tag, component.signature(), amount, component))
                continue
            units = _MATERIAL_QUANTITIES.get(tag)
            value = _number(child_el.attrib.get("value", ""), self.constants)
            if value is None:
                text = child_el.attrib.get("value", "")
                out.values[f"{prefix}{tag}"] = ("text", text)
                out.issues.append(
                    f"{tag}={base.quoted(text)} of {kind} {ref!r} is not a number"
                )
            elif units is not None:
                unit_text = child_el.attrib.get("unit")
                if unit_text not in units:
                    out.values[f"{prefix}{tag}.unit"] = ("text", unit_text or "")
                    out.issues.append(
                        f"{tag} of {kind} {ref!r} has the unknown unit "
                        f"{base.quoted(unit_text)}"
                    )
                out.values[f"{prefix}{tag}"] = (
                    "number",
                    value * units.get(unit_text, 1.0),
                )
            else:
                out.values[f"{prefix}{tag}"] = ("number", value)
                if child_el.attrib.get("unit"):
                    out.values[f"{prefix}{tag}.unit"] = (
                        "text",
                        child_el.attrib["unit"],
                    )
        components.sort(key=lambda c: (c[0], c[1]))
        for index, (tag, _, amount, component) in enumerate(components):
            component_prefix = f"{prefix}{tag}[{index}]."
            if amount is not None:
                out.values[f"{component_prefix}n"] = ("number", amount)
            for component_key, component_value in component.values.items():
                out.values[f"{component_prefix}{component_key}"] = component_value
            out.issues.extend(component.issues)


def _unexpanded(volume: base.VolumeDef, describer: _Describer) -> Description:
    out = Description()
    counts: dict[str, int] = {}
    for el in volume.element:
        tag = base.tag_name(el)
        if tag not in base.UNSUPPORTED_DAUGHTERS:
            continue
        index = counts.get(tag, 0)
        counts[tag] = index + 1
        prefix = f"{tag}[{index}]."
        _raw_into(el, prefix, out, describer.constants)
        out.issues.append(f"{tag} daughters are not expanded")
    return out


def _raw_into(
    el: ET.Element, prefix: str, out: Description, constants: dict[str, float]
) -> None:
    """Attributes as declared, numbers evaluated but units left as text."""
    for key, text in el.attrib.items():
        if key == "name":
            continue
        value = None if key in _TEXT_ATTRIBUTES else _number(text, constants)
        if key == "ref":
            text = base.semantic_name(text)
        out.values[f"{prefix}{key}"] = (
            ("text", text) if value is None else ("number", value)
        )
    counts: dict[str, int] = {}
    for child_el in el:
        tag = base.tag_name(child_el)
        index = counts.get(tag, 0)
        counts[tag] = index + 1
        _raw_into(child_el, f"{prefix}{tag}[{index}].", out, constants)


def build_model(path: Path) -> SemanticModel:
    walker = _StructureWalker(path)
    walker.walk()
    return SemanticModel(
        source=path,
        placements=walker.placements,
        solids=walker.solid_descriptions,
        materials=walker.material_descriptions,
        external_materials=walker.external_materials,
        diagnostics=base.diagnostics_list(walker.scene.diagnostics),
        referenced=walker.referenced,
    )


def compare_values(
    a: dict[str, Value],
    b: dict[str, Value],
    tolerances: dict[str, float],
) -> dict[str, dict[str, float | str | None]]:
    """The keys whose values differ beyond their kind's tolerance. Lengths
    and angles use absolute tolerances; numbers a relative one. Each change carries
    the unit of its values (mm, rad, g/cm3, g/mole or "")."""
    changes: dict[str, dict[str, float | str | None]] = {}
    for key in sorted(set(a) | set(b)):
        va, vb = a.get(key), b.get(key)
        if va == vb:
            continue
        if va is not None and vb is not None and va[0] == vb[0] != "text":
            x, y = float(va[1]), float(vb[1])
            if va[0] == "number":
                if math.isclose(x, y, rel_tol=tolerances["relative"], abs_tol=0.0):
                    continue
            elif abs(x - y) <= tolerances[va[0]]:
                continue
        kind = (va or vb or ("text", ""))[0]
        changes[key] = {
            "from": None if va is None else va[1],
            "to": None if vb is None else vb[1],
            "unit": _unit(key, kind),
        }
    return changes


# Units of normalized material quantities, by the element they come from.
_MATERIAL_UNITS = {"D": "g/cm3", "atom": "g/mole"}


def _unit(key: str, kind: str) -> str:
    """The unit a compared value is expressed in, for display."""
    if kind == "length":
        return "mm"
    if kind == "angle":
        return "rad"
    if kind == "number":
        return _MATERIAL_UNITS.get(key.rsplit(".", 1)[-1], "")
    return ""
