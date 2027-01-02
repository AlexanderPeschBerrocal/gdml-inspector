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
- Values carry a kind: ``length`` (mm), ``angle`` (rad), ``direction`` (a
  component of a normal), ``number`` (dimensionless, or a quantity in its own
  fixed unit), ``text`` or ``table`` (many numbers). Each kind has its own
  tolerance; directions use the one of angles.
- A material is described by density, state, Z/atom and its composition,
  recursing through elements and isotopes. Components are sorted by their
  own description, so declaration order and names do not matter. A property
  table is described by the numbers of the matrix that it names. References
  and expressions in an external file use that file's definitions.
- A placement has its copy number, and its volume's auxiliary entries as text. It also
  has the skin surface of its volume and the border surfaces between it and others.
  An optical surface is described by what Geant4 makes of it (``surfaces.py``).
- Whatever cannot be described -- a dangling or cyclic reference, a value that
  cannot be evaluated -- is recorded as an issue, so a comparison can say it is
  incomplete instead of reporting "no difference".
"""

from __future__ import annotations

import hashlib
import math
import re
import xml.etree.ElementTree as ET
from bisect import bisect_left
from collections import Counter
from collections.abc import Set
from dataclasses import dataclass, field
from functools import cached_property
from itertools import zip_longest
from pathlib import Path
from typing import cast

from . import geometry as base
from . import materials, surfaces

# A matrix: the number of columns and the values, row by row.
Table = tuple[int, tuple[float, ...]]
Value = tuple[str, float | str | Table]
# One <auxiliary>: type, value, unit and the sorted entries inside it.
Auxiliary = tuple[str, str, str, tuple["Auxiliary", ...]]
Changes = dict[str, dict[str, float | str | None]]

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
    "rx",
    "ry",
    "rz",
    "inst",
    "outst",
}
_DIMENSIONLESS_ATTRIBUTES = {
    "numsides",
    "n",
    "zOrder",
    "scalingFactor",
    "nseg",
    "sx",
    "sy",
    "sz",
}
# Of an elcone, dx and dy are ratios; of an eltube they are lengths.
_ELCONE_RATIOS = {"dx", "dy"}
# The normals of a cutTube's end faces.
_DIRECTION_ATTRIBUTES = {"lowX", "lowY", "lowZ", "highX", "highY", "highZ"}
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
_VERTEX_ATTRIBUTES = ("vertex1", "vertex2", "vertex3", "vertex4")
_FACETS = {"triangular", "quadrangular"}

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
_ENERGY_UNITS = (
    "electronvolt kiloelectronvolt megaelectronvolt gigaelectronvolt teraelectronvolt "
    "petaelectronvolt millielectronVolt eV meV keV MeV GeV TeV PeV joule J"
)


def _in_unit(unit: str, names: str) -> dict[str | None, float]:
    """The units that Geant4 accepts, as multiples of the one it uses by default."""
    factors = {name: base.QUANTITY_UNITS[name] for name in names.split()}
    return {name: factor / factors[unit] for name, factor in factors.items()} | {
        None: 1.0,
        "": 1.0,
    }


_MATERIAL_QUANTITIES = {
    "D": _DENSITY_UNITS,
    "atom": _MOLAR_MASS_UNITS,
    "T": _in_unit("K", "kelvin K"),
    "P": _in_unit("pascal", "pascal Pa bar atmosphere atm"),
    "MEE": _in_unit("eV", _ENERGY_UNITS),
}
# Units of normalized material quantities, by the element they come from.
_MATERIAL_UNITS = {
    "D": "g/cm3",
    "atom": "g/mole",
    "T": "K",
    "P": "pascal",
    "MEE": "eV",
}
# What Geant4 takes for a missing one (G4GDMLReadMaterials.cc). A missing MEE is
# calculated and a missing D is an error.
_MATERIAL_DEFAULTS = {"T": 293.15, "P": 101325.0}
# Material quantities given as the name of a <quantity>.
_QUANTITY_REFERENCES = {f"{tag}ref": tag for tag in ("D", "T", "P", "MEE")}

# What Geant4 takes for missing attributes of a solid (G4GDMLReadSolids.cc). Left out are
# those whose default in the GDML schema, which Geant4 uses if it validates the file, is
# another one, such as the cuts of an ellipsoid, and those that a solid cannot do without.
_ZERO_DEFAULTS = {
    "tube": "rmin startphi",
    "cutTube": "rmin startphi",
    "cone": "rmin1 rmin2 startphi",
    "sphere": "rmin startphi starttheta",
    "torus": "rmin startphi",
    "polycone": "startphi",
    "genericPolycone": "startphi",
    "polyhedra": "startphi",
    "genericPolyhedra": "startphi",
    "zplane": "rmin",
    "hype": "rmin inst outst",
    "para": "alpha theta phi",
    "trap": "theta phi alpha1 alpha2",
    "twistedtrap": "Theta Phi Alph",
    "twistedtubs": "endinnerrad endouterrad midinnerrad midouterrad negativeEndz "
    "positiveEndz zlen nseg totphi phi",
    "reflectedSolid": "rx ry rz dx dy dz",
}
_ONE_DEFAULTS = {"reflectedSolid": "sx sy sz"}
_TRANSFORM_DEFAULTS = {
    "union": "position rotation firstposition firstrotation",
    "subtraction": "position rotation firstposition firstrotation",
    "intersection": "position rotation firstposition firstrotation",
    "multiUnionNode": "position rotation",
}


@dataclass
class Description:
    """A flattened, name-independent description and what it lacks."""

    values: dict[str, Value] = field(default_factory=dict)
    issues: list[str] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return not self.issues

    def text(self) -> str:
        return repr(sorted(self.values.items()))

    # Both are used for every volume or mixture that has the solid or material, so they
    # must not be read before the description is complete.
    @cached_property
    def signature(self) -> str:
        """A stable text form, for sorting."""
        return self.text()

    @cached_property
    def digest(self) -> str:
        """For equality of content."""
        return hashlib.sha256(self.text().encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Surface:
    name: str  # of the optical surface
    volume: str  # of a skin surface
    description: Description


# In Placement.names: the name in the path and the one that Geant4 gives the placement.
_TWO_NAMES = re.compile("\1([^\2]*)\2([^\3]*)\3")


def _last_name(name: str) -> str:
    """The part of a semantic path that a placement's name ends with."""
    return base.semantic_name(name.rpartition("/")[2])


class Partners:
    """All placements of a <physvol> that a border surface names. In Geant4 it is one
    placement, but if its mother is placed several times, each copy has it."""

    def __init__(self, placements: list[Placement]) -> None:
        self.placements = placements
        self.use_names(frozenset())

    def use_names(self, written: Set[str]) -> None:
        """Set the paths for a comparison, see Placement.key."""
        self.paths = sorted(p.key(written) for p in self.placements)
        self._different = list(dict.fromkeys(self.paths))

    def closest(self, path: str) -> list[str]:
        """The different paths in the smallest part of the tree around ``path`` that
        has any."""
        paths = self._different
        branch = path
        while branch:
            start = bisect_left(paths, branch)
            if paths[start : start + 1] == [branch]:
                return [branch]
            # "0" is the character after "/".
            start = bisect_left(paths, f"{branch}/")
            end = bisect_left(paths, f"{branch}0")
            if start < end:
                return paths[start:end]
            branch = branch.rpartition("/")[0]
        return paths


@dataclass(frozen=True, slots=True)
class Border:
    """A border surface, for the placements of one of its two <physvol>s."""

    first: bool  # whether light that leaves these placements meets the surface
    partners: Partners
    surface: Surface
    to_itself: bool  # whether both are the same <physvol>


@dataclass(slots=True)
class Placement:
    path: str
    volume: str
    solid: str
    material: str
    # Key in SemanticModel.materials: the name, after the prefix of an external file.
    materialKey: str
    solidType: str
    # Row-major 3x4 world transform.
    matrix: tuple[float, ...]
    # Replica, division, parameterised and file daughters of this placement's
    # volume, described by their declared parameters only.
    unexpanded: Description
    # Digest of the solid's and material's descriptions: equal exactly when
    # their content is, whatever the definitions are called.
    content: str
    # The text if it is not an integer. Geant4 numbers the volumes of an assembly
    # itself, so they have 0 here.
    copynumber: int | str
    auxiliary: tuple[Auxiliary, ...]
    skin: Surface | None
    mother: Placement | None  # the closest one that is not an assembly
    # The path if Geant4 uses other names in it: each of them is a pair (_TWO_NAMES).
    names: str | None
    borders: tuple[Border, ...] = ()  # the same object for all copies

    def key(self, written: Set[str]) -> str:
        """The path by which the placement is matched. Geant4 calls an unnamed placement
        leaf_PV, here it is called like its volume leaf. Geant4's name counts if it is
        in ``written``, the names in the two files."""
        if self.names is None:
            return base.semantic_path(self.path)

        def choose(names: re.Match[str]) -> str:
            return names[2] if _last_name(names[2]) in written else names[1]

        return base.semantic_path(_TWO_NAMES.sub(choose, self.names))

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
    # Identifiers of the invalid-scale diagnostics with an uncertain effect in Geant4.
    uncertain_scales: set[str]
    userinfo: tuple[Auxiliary, ...]  # belongs to the file, not to a volume
    referenced: set[Path]  # the other files that the source names
    # Skin and border surfaces whose volume or placements were not found, by kind.
    lost_surfaces: dict[str, list[str]]
    physvol_names: set[str]  # without addresses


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
        self._per_volume: dict[
            str, tuple[str, str, str, Description, tuple[Auxiliary, ...]]
        ] = {}
        self.skins: dict[int, Surface] = {}  # by the identity of the volume
        # The placements of each <physvol> that a border surface names, and whether
        # Geant4 puts the volume there in a mirrored copy of its mother.
        self._border_ends: dict[int, list[Placement]] = {}
        self.physvol_names: set[str] = set()
        # The two names of a <physvol> (_TWO_NAMES), by its identity.
        self._two_names: dict[int, str] = {}
        # Of the <physvol>s that are being placed, and the last placement.
        self._mother: Placement | None = None
        self._names: str | None = None
        self._last: Placement | None = None
        # Shared by the placements, of which there can be millions.
        self._copynumbers: dict[str, int | str] = {}

    def add_volume(self, volume: base.VolumeDef, matrix: base.Mat4, path: str) -> None:
        cached = self._per_volume.get(volume.name)
        if cached is None:
            cached = self._per_volume[volume.name] = self._describe_volume(volume)
        material_key, solid_type, content, unexpanded, auxiliary = cached
        physvol = self.current_physvol
        text = "0" if physvol is None else physvol.get("copynumber", "0")
        copynumber = self._copynumbers.get(text)
        if copynumber is None:
            copynumber = self._copynumbers[text] = _copynumber(text)
        skin = self.skins.get(id(volume.element))
        if skin is not None and _mirrored(matrix):
            skin = None  # Geant4 makes another volume for it, without the surface
        self.placements.append(
            Placement(
                path=path,
                volume=volume.name,
                solid=volume.solid,
                material=volume.material,
                materialKey=material_key,
                solidType=solid_type,
                matrix=(*matrix[0], *matrix[1], *matrix[2]),
                unexpanded=unexpanded,
                content=content,
                copynumber=copynumber,
                auxiliary=auxiliary,
                skin=skin,
                mother=self._mother,
                names=self._names,
            )
        )
        self._last = self.placements[-1]
        ends = self._border_ends.get(id(physvol))
        if ends is not None and physvol is not None:
            if _mirrored(matrix) == self._mirrors(physvol):
                ends.append(self.placements[-1])  # else its mother is a mirrored copy

    def place_physvols(
        self,
        physvols: list[ET.Element],
        matrix: base.Mat4,
        path: str,
        depth: int = 0,
        ancestors: frozenset[tuple[str, str]] = frozenset(),
        stretch: base.Mat4 | None = None,
    ) -> None:
        """Place them one by one, to follow their mother and names."""
        outer = self._mother, self._names
        mother, names = outer
        if stretch is None:  # else they are in an assembly
            mother = self._last
        for physvol in physvols:
            # Geant4 makes up names for what an assembly places.
            name = self._two_names.get(id(physvol)) if stretch is None else None
            self._mother, self._names = mother, None
            if name is not None or names is not None:
                if name is None:
                    ref = base.child(physvol, "volumeref")
                    name = "" if ref is None else ref.get("ref", "")
                    name = physvol.get("name", name)
                self._names = f"{path if names is None else names}/{name}"
            super().place_physvols([physvol], matrix, path, depth, ancestors, stretch)
        self._mother, self._names = outer

    def _read_names(self, reader: surfaces.Reader) -> None:
        for volume in self.volumes.values():
            for physvol in base.children(volume.element, "physvol"):
                own = physvol.get("name")
                if own:
                    self.physvol_names.add(_last_name(own))
                    if physvol not in self.placement_names:
                        continue
                name = reader.placement_name("physvol", physvol)
                ref = base.child(physvol, "volumeref")
                if name is None or ref is None:
                    continue
                shown = own if own is not None else ref.get("ref", "")
                name = materials.plain_name(name)
                if name != base.semantic_name(shown):
                    self._two_names[id(physvol)] = f"\1{shown}\2{name}\3"

    def _mirrors(self, physvol: ET.Element) -> bool:
        try:
            scale = base.transform_element(physvol, "scale", self.scales)
        except ValueError:
            return False  # an error if the mother is placed
        return base.scale_handedness(base.parse_scale(scale)) < 0

    def _describe_volume(
        self, volume: base.VolumeDef
    ) -> tuple[str, str, str, Description, tuple[Auxiliary, ...]]:
        solid = self.describer.solid(volume.solid)
        self.solid_descriptions[volume.solid] = solid
        definition = self.describer.volume_material(volume)
        if definition is None or definition.scope is None:
            material_key, material = volume.material, None
            self.external_materials.add(volume.material)
        else:
            material_key = f"{definition.scope.prefix}{definition.name}"
            material = self.material_descriptions.get(material_key)
            if material is None:
                material = self.describer.material(volume)
                self.material_descriptions[material_key] = material
        material_text = (
            material.digest
            if material is not None
            else base.semantic_name(volume.material)
        )
        content = hashlib.sha256(
            f"{solid.digest}\0{material_text}".encode()
        ).hexdigest()
        solid_type = str(solid.values.get("type", ("text", "missing"))[1])
        unexpanded = _unexpanded(volume, self.describer.scope_of(volume.name))
        auxiliary = read_auxiliary(volume.element)
        return material_key, solid_type, content, unexpanded, auxiliary

    def walk(self) -> None:
        self.parse()
        self.describer = _Describer(self)
        reader = surfaces.Reader(
            self.scopes,
            self.reading_order,
            self.assemblies,
            self.placement_names,
            self._mirrors,
        )
        self.lost_surfaces = reader.lost
        self._read_names(reader)
        self.skins = {
            volume: self.describer.surface(use) for volume, use in reader.skins.items()
        }
        pairs = [
            (
                [id(pv) for pv in self.expanded.get(first, ())] or [first],
                [id(pv) for pv in self.expanded.get(second, ())] or [second],
                self.describer.surface(use),
            )
            for (first, second), use in reader.borders.items()
        ]
        for first, second, _ in pairs:
            for end in *first, *second:
                self._border_ends[end] = []
        self.traverse(self.world_volume(), base.identity(), self.world)
        self._add_borders(pairs)

    def _add_borders(self, pairs: list[tuple[list[int], list[int], Surface]]) -> None:
        borders: dict[int, list[Border]] = {}
        partners: dict[int, Partners] = {}  # by the identity of the first <physvol>
        for first, second, surface in pairs:
            for ends in first, second:
                if ends[0] not in partners:
                    partners[ends[0]] = Partners(
                        [p for end in ends for p in self._border_ends[end]]
                    )
            if not partners[first[0]].paths or not partners[second[0]].paths:
                continue  # one of the two is not in the geometry
            itself = first[0] == second[0]
            for is_first, ends, others in (True, first, second), (False, second, first):
                border = Border(is_first, partners[others[0]], surface, itself)
                for end in ends:
                    borders.setdefault(end, []).append(border)
        for end, own in borders.items():
            shared = tuple(own)
            for placement in self._border_ends[end]:
                placement.borders = shared


def _mirrored(m: base.Mat4) -> bool:
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    ) < 0


# Never numbers, although some values are also names of units in expressions:
# formula "K" is potassium, not one kelvin.
_TEXT_ATTRIBUTES = frozenset(
    {"formula", "state", "ref", "unit", "lunit", "aunit", "axis", "volname"}
)


def _copynumber(text: str) -> int | str:
    try:
        value = float(text)
    except ValueError:
        return text
    return int(value) if value.is_integer() else text


def read_auxiliary(
    parent: ET.Element, in_userinfo: bool = False
) -> tuple[Auxiliary, ...]:
    """The auxiliary entries in an element, sorted. Geant4 passes their text on as it
    is, so only an application knows whether "1" and "1.0" mean the same."""
    entries: list[Auxiliary] = []
    for el in base.children(parent, "auxiliary"):
        kind, value = el.get("auxtype", ""), el.get("auxvalue", "")
        if in_userinfo and kind == "volume":
            # Geant4 writes the volumes of a region with an address.
            value = base.semantic_name(value)
        entries.append(
            (kind, value, el.get("auxunit", ""), read_auxiliary(el, in_userinfo))
        )
    return tuple(sorted(entries))


class _Describer:
    def __init__(self, walker: _StructureWalker) -> None:
        self.walker = walker
        main = base.FileScope(
            walker.constants, walker.matrices, base.children(walker.root, "materials")
        )
        self.scopes = {
            prefix: materials.Scope(prefix, names)
            for prefix, names in {"": main, **walker.scopes}.items()
        }
        self.order = materials.ReadingOrder(self.scopes, walker.reading_order)
        self.scope = self.scopes[""]  # of the solid that is being described
        self.solid_cache: dict[str, Description] = {}
        self.definition_cache: dict[int, Description] = {}

    def scope_of(self, name: str) -> materials.Scope:
        """The file that defines a solid or volume, from the prefix of its name."""
        prefix, separator, _ = name.partition("::")
        return self.scopes.get(prefix + separator) or self.scopes[""]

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
        outer, self.scope = self.scope, self.scope_of(ref)
        self._attributes(el, prefix, out, lunit, aunit)
        if base.tag_name(el) == "reflectedSolid":  # names its solid in an attribute
            part = el.attrib.get("solid", "")
            self._solid_into(part, f"{prefix}solid.", out, ancestors | {ref})
        # Geant4 reads the lengths of its parts in its lunit, never in a "unit".
        part_unit = base.LEN_UNITS.get(el.get("lunit"), 1.0)
        self._children(el, prefix, out, part_unit, aunit, ancestors | {ref})
        self.scope = outer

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
        tag = base.tag_name(el)
        self._vertices(el, prefix, out, tag in _FACETS)
        defaults = {key: "0" for key in _ZERO_DEFAULTS.get(tag, "").split()}
        defaults |= {key: "1" for key in _ONE_DEFAULTS.get(tag, "").split()}
        for key, text in (defaults | el.attrib).items():
            if (
                key in {"name", "solid"}
                or key in _UNIT_ATTRIBUTES
                or key in _VERTEX_ATTRIBUTES
            ):
                continue
            if key == "type":
                if tag in _FACETS:
                    continue  # part of the vertices
                out.values[f"{prefix}{key}"] = ("text", text)
                continue
            value = self.scope.number(text)
            if value is None:
                out.values[f"{prefix}{key}"] = ("text", text)
                out.issues.append(f"{prefix}{key}={base.quoted(text)} is not a number")
            elif key in _DIRECTION_ATTRIBUTES:
                out.values[f"{prefix}{key}"] = ("direction", value)
            elif key in _DIMENSIONLESS_ATTRIBUTES or (
                tag == "elcone" and key in _ELCONE_RATIOS
            ):
                out.values[f"{prefix}{key}"] = ("number", value)
            elif key in _ANGLE_ATTRIBUTES:
                out.values[f"{prefix}{key}"] = ("angle", value * aunit)
            else:
                out.values[f"{prefix}{key}"] = ("length", value * lunit)
        if tag == "cutTube":
            self._normalize(prefix, "low", out)
            self._normalize(prefix, "high", out)

    @staticmethod
    def _normalize(prefix: str, end: str, out: Description) -> None:
        """Only the direction of a normal matters; Geant4 normalizes it too."""
        keys = [f"{prefix}{end}{axis}" for axis in "XYZ"]
        values = [out.values.get(key, ("direction", 0.0))[1] for key in keys]
        numbers = [value for value in values if isinstance(value, (int, float))]
        size = math.hypot(*numbers)
        if size and len(numbers) == len(keys):
            for key, number in zip(keys, numbers, strict=True):
                if key in out.values:
                    out.values[key] = ("direction", number / size)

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
            # Geant4 reads the units of a nested element from the solid. See
            # _vertices for facets.
            self._attributes(child_el, child_prefix, out, lunit, aunit)
            self._children(child_el, child_prefix, out, lunit, aunit, ancestors)
        for key in _TRANSFORM_DEFAULTS.get(base.tag_name(el), "").split():
            # One that is not defined has a text, and an issue.
            if (
                f"{prefix}{key}.x" not in out.values
                and f"{prefix}{key}" not in out.values
            ):
                self._vector(ET.Element(key), _TRANSFORMS[key], f"{prefix}{key}", out)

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

    def _vector(
        self,
        el: ET.Element,
        kind: str,
        key: str,
        out: Description,
        factor: float = 1.0,
    ) -> None:
        unit_text = el.attrib.get("unit")
        if kind == "position":
            scale, value_kind = base.LEN_UNITS.get(unit_text, 1.0), "length"
        elif kind == "rotation":
            scale, value_kind = base.ANGLE_UNITS.get(unit_text, 1.0), "angle"
        else:
            scale = base.QUANTITY_UNITS.get(unit_text, 1.0)
            value_kind = "number"
        scale *= factor
        default = 1.0 if kind == "scale" else 0.0
        for axis in ("x", "y", "z"):
            text = el.attrib.get(axis)
            value = default if text is None else self.scope.number(text)
            if value is None:
                out.values[f"{key}.{axis}"] = ("text", text or "")
            else:
                out.values[f"{key}.{axis}"] = (value_kind, value * scale)

    def _vertices(
        self, el: ET.Element, prefix: str, out: Description, facet: bool
    ) -> None:
        """The vertices of a tet or a facet as Geant4 and the mesher place them
        (``geometry._facet_vertices``): the named position, in its own unit,
        times this element's ``lunit``. The later vertices of a RELATIVE facet
        are offsets from the first."""
        factor = base.LEN_UNITS.get(el.attrib.get("lunit"), 1.0)
        relative = facet and el.attrib.get("type") == "RELATIVE"
        for attribute in _VERTEX_ATTRIBUTES:
            name = el.attrib.get(attribute)
            if name is None:
                continue
            key = f"{prefix}{attribute}"
            target = self.walker.positions.get(name)
            if target is None:
                out.issues.append(f"position {name!r} is not defined")
                out.values[key] = ("text", "missing")
                continue
            self._vector(target, "position", key, out, factor)
            if not relative or attribute == "vertex1":
                continue
            for axis in ("x", "y", "z"):
                origin = out.values.get(f"{prefix}vertex1.{axis}", ("text", ""))[1]
                offset = out.values[f"{key}.{axis}"][1]
                if isinstance(origin, float) and isinstance(offset, float):
                    out.values[f"{key}.{axis}"] = ("length", origin + offset)

    # --- optical surfaces ------------------------------------------------

    def surface(self, use: surfaces.Use) -> Surface:
        described = self._optical(use)
        if use.issues:
            issues = [*use.issues, *described.issues]
            described = Description(described.values, issues)
        return Surface(base.semantic_name(use.surface), use.volume, described)

    def _optical(self, use: surfaces.Use) -> Description:
        el, scope = use.element, self.scopes[use.prefix]
        if el is None:  # Geant4 also accepts a surface without properties
            kind = "missing" if use.issues else "none"
            return Description({"opticalsurface": ("text", kind)})
        cached = self.definition_cache.get(id(el))
        if cached is not None:
            return cached
        out = self.definition_cache[id(el)] = Description()
        # What is left out stays left out: its default depends on whether Geant4
        # validates the file.
        for key, names in surfaces.ENUMERATIONS.items():
            if key in el.attrib:
                out.values[key] = ("text", surfaces.enumerator(el.attrib[key], names))
        text = el.get("value")
        if text is not None:
            value = scope.number(text) if text else 0.0
            out.values["value"] = ("text", text) if value is None else ("number", value)
            if value is None:
                out.issues.append(
                    f"value={base.quoted(text)} of opticalsurface {use.surface!r} "
                    "is not a number"
                )
        for child_el in base.children(el, "property"):
            name = materials.plain_name(child_el.get("name", ""))
            columns, _ = scope.names.matrices.get(child_el.get("ref", ""), (0, []))
            if columns == 1:
                key = f"constantProperty[{name}]"
            else:
                key = f"property[{name}]"
            self._property(child_el, key, scope, out)
            table = _table(out.values[key])
            if table is not None:
                out.values[key] = _as_read(table)
        return out

    # --- materials -------------------------------------------------------

    def volume_material(self, volume: base.VolumeDef) -> materials.Definition | None:
        """The definition of a volume's material in its own file, or else the one that
        Geant4 finds. None if this is a material of its database, which is only a name
        here, or if there is none."""
        own = self.scope_of(volume.name).stores["material"].get(volume.material)
        found = self.order.found(volume.element)
        return own or (found if found and found.scope else None)

    def material(self, volume: base.VolumeDef) -> Description:
        own = self.scope_of(volume.name).stores["material"].get(volume.material)
        found = self.order.found(volume.element)
        return self._material("material", volume.material, own, found, frozenset())

    def _material(
        self,
        kind: str,
        ref: str,
        own: materials.Definition | None,
        found: materials.Definition | None,
        ancestors: frozenset[int],
    ) -> Description:
        """Describe what ``ref`` names, from the definition in the same file and the one
        that Geant4 finds, which can be from another file or its database."""
        if found is not None and (own is None or found.element is own.element):
            return self._definition(found, ref, ancestors)
        if own is None:
            out = _external(ref)
            out.issues.append(f"{kind} {ref!r} is not defined in the file")
            return out
        described = self._definition(own, ref, ancestors)
        out = Description(dict(described.values), list(described.issues))
        if found is None:
            out.issues.append(f"{own.kind} {ref!r} is used before it is defined")
            return out
        z, n, mass = (
            out.values.get(key, (kind, None))[1] for key in ("Z", "N", "atom")
        )
        composed = "fraction[0].type" in out.values
        if found.scope is None and not composed:
            if materials.same_as_database(found, z, n, mass):
                return out
        # If the first definition says something else, it is compared as well.
        other = self._definition(found, ref, ancestors)
        if compare_values(out.values, other.values, _SAME_DEFINITION):
            for key, value in other.values.items():
                out.values[f"firstDefinition.{key}"] = value
            out.issues.extend(other.issues)
        return out

    def _definition(
        self,
        definition: materials.Definition,
        ref: str,
        ancestors: frozenset[int],
    ) -> Description:
        if definition.scope is None:
            return _external(ref)
        cached = self.definition_cache.get(id(definition.element))
        if cached is not None:
            return cached
        out = Description()
        self._material_into(definition, out, ancestors)
        if out.complete:  # else it can be a part of a cycle, which ends elsewhere
            self.definition_cache[id(definition.element)] = out
        return out

    def _material_into(
        self,
        definition: materials.Definition,
        out: Description,
        ancestors: frozenset[int],
    ) -> None:
        kind, ref, scope, el = definition
        assert scope is not None and el is not None
        if id(el) in ancestors:
            out.values["type"] = ("text", "cyclic")
            out.issues.append(f"{kind} {ref!r} refers to itself")
            return
        ancestors = ancestors | {id(el)}
        out.values["type"] = ("text", kind)
        for key, text in el.attrib.items():
            if key == "name":
                continue
            value = None if key in _TEXT_ATTRIBUTES else scope.number(text)
            out.values[key] = ("text", text) if value is None else ("number", value)
            if value is None and key not in _TEXT_ATTRIBUTES:
                out.issues.append(
                    f"{key}={base.quoted(text)} of {kind} {ref!r} is not a number"
                )
        components: list[tuple[str, str, float | None, Description]] = []
        properties: dict[str, ET.Element] = {}
        for child_el in el:
            tag = base.tag_name(child_el)
            if tag in {"fraction", "composite"}:
                child_ref = child_el.attrib.get("ref", "")
                kinds = materials.component_kinds(kind, tag)
                own = (scope.stores[child_kind].get(child_ref) for child_kind in kinds)
                component = self._material(
                    kinds[-1],
                    child_ref,
                    next((definition for definition in own if definition), None),
                    self.order.found(child_el),
                    ancestors,
                )
                amount = scope.number(child_el.attrib.get("n", ""))
                if amount is None:
                    out.issues.append(
                        f"{tag} n={base.quoted(child_el.get('n'))} of {kind} {ref!r} "
                        "is not a number"
                    )
                components.append((tag, component.signature, amount, component))
                continue
            if tag == "property":
                name = base.semantic_name(child_el.get("name", ""))
                properties[name] = child_el  # Geant4 keeps the last one
                continue
            if tag in _QUANTITY_REFERENCES:
                self._quantity(child_el, tag, scope, out)
                continue
            units = _MATERIAL_QUANTITIES.get(tag)
            value = scope.number(child_el.attrib.get("value", ""))
            if value is None:
                text = child_el.attrib.get("value", "")
                out.values[tag] = ("text", text)
                out.issues.append(
                    f"{tag}={base.quoted(text)} of {kind} {ref!r} is not a number"
                )
            elif units is not None:
                unit_text = child_el.attrib.get("unit")
                if unit_text not in units:
                    out.values[f"{tag}.unit"] = ("text", unit_text or "")
                    out.issues.append(_unknown_unit(tag, kind, ref, unit_text))
                out.values[tag] = (
                    "number",
                    value * units.get(unit_text, 1.0),
                )
            else:
                out.values[tag] = ("number", value)
                unit_text = child_el.attrib.get("unit")
                if unit_text:
                    out.values[f"{tag}.unit"] = ("text", unit_text)
        if kind == "material":
            for tag, default in _MATERIAL_DEFAULTS.items():
                out.values.setdefault(tag, ("number", default))
        for name, child_el in properties.items():
            key = f"property[{name}]"
            self._property(child_el, key, scope, out)
            table = _table(out.values[key])
            if table is not None:
                columns, entries = table
                out.values[key] = ("table", (columns, _sorted_rows(columns, entries)))
        # The amount decides between components that are equal otherwise.
        components.sort(key=lambda c: (c[0], c[1], c[2] is None, c[2] or 0.0))
        for index, (tag, _, amount, component) in enumerate(components):
            component_prefix = f"{tag}[{index}]."
            if amount is not None:
                out.values[f"{component_prefix}n"] = ("number", amount)
            for component_key, component_value in component.values.items():
                out.values[f"{component_prefix}{component_key}"] = component_value
            out.issues.extend(component.issues)

    @staticmethod
    def _quantity(
        el: ET.Element, tag: str, scope: materials.Scope, out: Description
    ) -> None:
        name = el.attrib.get("ref", "")
        value = scope.names.constants.get(name)
        if value is None:
            out.values[tag] = ("text", "missing")
            out.issues.append(f"quantity {name!r} is not defined")
        else:  # the same as <D>, for example
            quantity = _QUANTITY_REFERENCES[tag]
            unit = base.QUANTITY_UNITS[_MATERIAL_UNITS[quantity]]
            out.values[quantity] = ("number", value / unit)

    @staticmethod
    def _property(
        el: ET.Element, key: str, scope: materials.Scope, out: Description
    ) -> None:
        name = el.attrib.get("ref", "")
        matrix = scope.names.matrices.get(name)
        if matrix is None:
            out.values[key] = ("text", "missing")
            out.issues.append(f"matrix {name!r} is not defined")
            return
        columns, entries = matrix
        out.values[key] = ("table", (columns, tuple(entries)))


def _sorted_rows(columns: int, entries: tuple[float, ...]) -> tuple[float, ...]:
    """A property table in the order in which Geant4 keeps it, that of the first column.
    Of rows with the same first value, the last one comes first
    (G4PhysicsFreeVector::InsertValues). A single column is not sorted."""
    if columns == 1:
        return entries
    rows = [entries[i : i + columns] for i in range(0, len(entries), columns)]
    rows.reverse()
    rows.sort(key=lambda row: row[0])
    return tuple(number for row in rows for number in row)


def _as_read(table: Table) -> Value:
    """What Geant4 keeps of a matrix: the first value, or two columns in the order of
    the first one."""
    columns, entries = table
    if columns == 1:
        return "number", entries[0]
    entries = _sorted_rows(columns, entries)
    first_two = (entries[i : i + 2] for i in range(0, len(entries), columns))
    return "table", (2, tuple(number for row in first_two for number in row))


def _unknown_unit(tag: str, kind: str, ref: str, unit: str | None) -> str:
    return f"{tag} of {kind} {ref!r} has the unknown unit {base.quoted(unit)}"


def _external(ref: str) -> Description:
    values: dict[str, Value] = {
        "type": ("text", "external"),
        "name": ("text", base.semantic_name(ref)),
    }
    return Description(values)


# Tolerances for definitions that say the same in other units.
_SAME_DEFINITION = {"length": 0.0, "angle": 0.0, "relative": 1e-12}


def _unexpanded(volume: base.VolumeDef, scope: materials.Scope) -> Description:
    out = Description()
    counts: dict[str, int] = {}
    for el in volume.element:
        tag = base.tag_name(el)
        if tag not in base.UNSUPPORTED_DAUGHTERS:
            continue
        index = counts.get(tag, 0)
        counts[tag] = index + 1
        prefix = f"{tag}[{index}]."
        _raw_into(el, prefix, out, scope)
        out.issues.append(f"{tag} daughters are not expanded")
    return out


def _raw_into(
    el: ET.Element, prefix: str, out: Description, scope: materials.Scope
) -> None:
    """Attributes as declared, numbers evaluated but units left as text."""
    for key, text in el.attrib.items():
        if key == "name":
            continue
        value = None if key in _TEXT_ATTRIBUTES else scope.number(text)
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
        _raw_into(child_el, f"{prefix}{tag}[{index}].", out, scope)


def build_model(path: Path) -> SemanticModel:
    walker = _StructureWalker(path)
    walker.walk()
    return SemanticModel(
        source=path,
        placements=walker.placements,
        solids=walker.solid_descriptions,
        materials=walker.material_descriptions,
        external_materials=walker.external_materials,
        userinfo=tuple(
            sorted(
                entry
                for section in base.children(walker.root, "userinfo")
                for entry in read_auxiliary(section, True)
            )
        ),
        diagnostics=base.diagnostics_list(walker.scene.diagnostics),
        uncertain_scales=walker.uncertain_scales,
        referenced=walker.referenced,
        lost_surfaces=walker.lost_surfaces,
        physvol_names=walker.physvol_names,
    )


# A table can have thousands of values, and its change is in the report for every
# placement of the material.
MAX_TABLE_CHANGES = 3


def _compare_tables(
    a: Table | None, b: Table | None, relative: float
) -> tuple[int, list[dict[str, object]]]:
    """How many values differ, and the first of them. A value that only one table has
    differs."""

    def shape(table: Table | None) -> tuple[int, int]:
        return _table_shape(table) if table else (0, 0)

    def cell(table: Table | None, row: int, column: int) -> float | None:
        if table is None or column >= table[0]:
            return None
        index = row * table[0] + column
        return table[1][index] if index < len(table[1]) else None

    count = 0
    first: list[dict[str, object]] = []
    (rows_a, columns_a), (rows_b, columns_b) = shape(a), shape(b)
    for row in range(max(rows_a, rows_b)):
        for column in range(max(columns_a, columns_b)):
            x, y = cell(a, row, column), cell(b, row, column)
            if x == y or (
                x is not None
                and y is not None
                and math.isclose(x, y, rel_tol=relative, abs_tol=0.0)
            ):
                continue
            count += 1
            if len(first) < MAX_TABLE_CHANGES:
                place = {"row": row + 1, "column": column + 1}
                first.append({**place, "from": x, "to": y})
    return count, first


def _table(value: Value | None) -> Table | None:
    return value[1] if value is not None and isinstance(value[1], tuple) else None


def _table_shape(table: Table) -> tuple[int, int]:
    columns, values = table
    return math.ceil(len(values) / columns), columns


def _reported(value: Value | None) -> object:
    if value is None:
        return None
    # Of a table, only the number of rows and columns.
    return list(_table_shape(value[1])) if isinstance(value[1], tuple) else value[1]


def compare_values(
    a: dict[str, Value],
    b: dict[str, Value],
    tolerances: dict[str, float],
) -> dict[str, dict[str, object]]:
    """The keys whose values differ beyond their kind's tolerance. Lengths
    and angles use absolute tolerances, directions that of angles; numbers use a
    relative one. Each change carries the unit of its values (mm, rad, g/cm3,
    g/mole or "")."""
    changes: dict[str, dict[str, object]] = {}
    for key in sorted(set(a) | set(b)):
        va, vb = a.get(key), b.get(key)
        if va == vb:
            continue
        table_a, table_b = _table(va), _table(vb)
        table_change: dict[str, object] = {}
        if table_a or table_b:
            count, first = _compare_tables(table_a, table_b, tolerances["relative"])
            if not count and table_a and table_b:
                continue
            table_change = {"changedValues": count, "firstChanges": first}
        elif va is not None and vb is not None and va[0] == vb[0] != "text":
            x, y = float(cast(float, va[1])), float(cast(float, vb[1]))
            if va[0] == "number":
                if math.isclose(x, y, rel_tol=tolerances["relative"], abs_tol=0.0):
                    continue
            elif abs(x - y) <= tolerances["angle" if va[0] == "direction" else va[0]]:
                continue
        kind = (va or vb or ("text", ""))[0]
        changes[key] = {
            "from": _reported(va),
            "to": _reported(vb),
            "unit": _unit(key, kind),
            **table_change,
        }
    return changes


def compare_auxiliary(
    a: tuple[Auxiliary, ...], b: tuple[Auxiliary, ...], prefix: str = ""
) -> Changes:
    """The entries that only one side has, by type; those of the same type are paired
    in sorted order. Keys are paths of types, such as ``Region.gamcut.unit``."""
    if a == b:
        return {}
    in_a, in_b = Counter(a), Counter(b)
    only_a, only_b = sorted((in_a - in_b).elements()), sorted((in_b - in_a).elements())
    changes: Changes = {}
    for kind in sorted({entry[0] for entry in only_a + only_b}):
        pairs = list(
            zip_longest(
                (entry for entry in only_a if entry[0] == kind),
                (entry for entry in only_b if entry[0] == kind),
            )
        )
        for index, (old, new) in enumerate(pairs):
            key = f"{prefix}{kind}" + (f"[{index}]" if len(pairs) > 1 else "")
            value_a, value_b = old and old[1], new and new[1]
            unit_a, unit_b = (old and old[2]) or None, (new and new[2]) or None
            if value_a != value_b:
                changes[key] = {"from": value_a, "to": value_b, "unit": ""}
            if unit_a != unit_b:
                changes[f"{key}.unit"] = {"from": unit_a, "to": unit_b, "unit": ""}
            changes |= compare_auxiliary(
                old[3] if old else (), new[3] if new else (), f"{key}."
            )
    return changes


def _unit(key: str, kind: str) -> str:
    """The unit a compared value is expressed in, for display."""
    if kind == "length":
        return "mm"
    if kind == "angle":
        return "rad"
    if kind == "number":
        return _MATERIAL_UNITS.get(key.rsplit(".", 1)[-1], "")
    return ""
