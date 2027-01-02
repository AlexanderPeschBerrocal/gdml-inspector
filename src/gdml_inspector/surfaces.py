"""Which optical surfaces Geant4 uses, and for which volumes and placements.

Geant4 keeps one table of each kind for the main file and all its external files. A
name finds the first optical surface, volume or placement that was read with it. The
first skin surface of a volume counts, and the first border surface of an ordered pair
of placements.

Follows G4GDMLReadSolids.cc, G4GDMLReadStructure.cc, G4LogicalSkinSurface.cc and
G4LogicalBorderSurface.cc of Geant4 11.4.0.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Callable, Collection, Iterable, Mapping
from typing import NamedTuple

from . import geometry as base

MODELS = ("glisur", "unified", "LUT", "DAVIS", "dichroic")
_COATINGS = (
    "lumirrorair",
    "lumirrorglue",
    "air",
    "teflonair",
    "tioair",
    "tyvekair",
    "vm2000air",
    "vm2000glue",
)
FINISHES = (
    "polished",
    "polishedfrontpainted",
    "polishedbackpainted",
    "ground",
    "groundfrontpainted",
    "groundbackpainted",
    *(f"{kind}{c}" for kind in ("polished", "etched", "ground") for c in _COATINGS),
    "Rough_LUT",
    "RoughTeflon_LUT",
    "RoughESR_LUT",
    "RoughESRGrease_LUT",
    "Polished_LUT",
    "PolishedTeflon_LUT",
    "PolishedESR_LUT",
    "PolishedESRGrease_LUT",
    "Detector_LUT",
)
TYPES = (
    "dielectric_metal",
    "dielectric_dielectric",
    "dielectric_LUT",
    "dielectric_LUTDAVIS",
    "dielectric_dichroic",
    "firsov",
    "x_ray",
)
ENUMERATIONS = {"model": MODELS, "finish": FINISHES, "type": TYPES}


def enumerator(text: str, names: tuple[str, ...]) -> str:
    """The name for a name or number. Geant4 takes any other text for the last one."""
    if text in names:
        return text
    numbers = [str(number) for number in range(len(names))]
    return names[numbers.index(text)] if text in numbers else names[-1]


class Use(NamedTuple):
    """A <skinsurface> or <bordersurface>."""

    surface: str  # the name of its optical surface
    prefix: str  # of the file that defines the optical surface
    element: ET.Element | None
    volume: str  # of a skin surface
    issues: tuple[str, ...]


class Reader:
    """Reads all files as Geant4 does, only to see what each surface finds."""

    def __init__(
        self,
        prefixes: Iterable[str],
        order: Iterable[tuple[str, ET.Element]],
        assemblies: Collection[str],
        names: Mapping[ET.Element, str],
        mirrors: Callable[[ET.Element], bool],
    ) -> None:
        """``names`` has the names that differ from the attributes, and ``mirrors``
        tells whether a <physvol> reflects its volume."""
        self.prefixes = sorted(prefixes, key=len, reverse=True)
        self.assemblies = assemblies
        self.names = names
        self.mirrors = mirrors
        self.optical: dict[str, tuple[str, ET.Element]] = {}
        self.volumes: dict[str, ET.Element] = {}
        self.placements: dict[str, ET.Element] = {}
        # By the identity of the volume, or of the two placements.
        self.skins: dict[int, Use] = {}
        self.borders: dict[tuple[int, int], Use] = {}
        # Surfaces whose volume or placement is not found, by kind.
        self.lost: dict[str, list[str]] = {}
        early: list[tuple[str, ET.Element]] = []
        for prefix, el in order:
            tag, name = base.tag_name(el), el.get("name", "")
            if tag == "materials":
                continue
            if tag == "opticalsurface":
                self.optical.setdefault(name.removeprefix(prefix), (prefix, el))
            elif tag == "volume":
                self.volumes.setdefault(name.removeprefix(prefix), el)
            elif tag in {"skinsurface", "bordersurface"}:
                if not self._read(prefix, el, ()):
                    early.append((prefix, el))
            else:
                self._place(tag, el)
        # Geant4 cannot load a file that uses a name before its definition.
        for prefix, el in early:
            issue = f"{self._label(el)} is used before all that it names is defined"
            if not self._read(prefix, el, (issue,), last=True):
                self.lost.setdefault(base.tag_name(el), []).append(self._label(el))

    def _place(self, tag: str, el: ET.Element) -> None:
        """Register a placement by the name that Geant4 gives it."""
        name = self.placement_name(tag, el)
        if name is not None:
            self.placements.setdefault(name, el)

    def placement_name(self, tag: str, el: ET.Element) -> str | None:
        """None for an assembly: Geant4 makes up names for what it places."""
        ref = base.child(el, "volumeref")
        target = ref.get("ref", "") if ref is not None else ""
        if target in self.assemblies:
            return None
        volume = target if ref is None else self._plain(self.names.get(ref, target))
        name = self.names.get(el, el.get("name", ""))
        if tag == "paramvol":
            return f"{volume}_param"
        if tag == "replicavol" or not name:
            mirrored = tag == "physvol" and self.mirrors(el)
            return f"{volume}_refl_PV" if mirrored else f"{volume}_PV"
        return name

    def _plain(self, name: str) -> str:
        prefix = next(p for p in (*self.prefixes, "") if name.startswith(p))
        return name.removeprefix(prefix)

    @staticmethod
    def _label(el: ET.Element) -> str:
        return f"{base.tag_name(el)} {base.quoted(el.get('name', ''))}"

    def _read(
        self, prefix: str, el: ET.Element, issues: tuple[str, ...], last: bool = False
    ) -> bool:
        """Whether everything that the surface names was found."""
        name = el.get("surfaceproperty", "")
        found = self.optical.get(name)
        if found is None and "surfaceproperty" in el.attrib:
            if not last:
                return False
            issues = (f"opticalsurface {name!r} is not defined",)
        file, optical = found or ("", None)
        if base.tag_name(el) == "skinsurface":
            refs = [r.get("ref", "") for r in base.children(el, "volumeref")][-1:]
            volume = refs[0].removeprefix(prefix) if refs else ""
            target = self.volumes.get(volume)
            if target is None:
                return not refs  # without a volume it has no effect
            use = Use(name, file, optical, volume, issues)
            self.skins.setdefault(id(target), use)
            return True
        refs = [r.get("ref", "") for r in base.children(el, "physvolref")][:2]
        ends = [self.placements.get(ref) for ref in refs]
        if len(ends) < 2:
            return True
        if ends[0] is None or ends[1] is None:
            return False
        use = Use(name, file, optical, "", issues)
        self.borders.setdefault((id(ends[0]), id(ends[1])), use)
        return True
