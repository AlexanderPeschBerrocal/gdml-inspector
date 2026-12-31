"""Which definition of a material, element or isotope Geant4 uses.

Geant4 keeps one table of each kind for the main file and all its external files, and
looks a name up when it reads the reference: the first definition of that name wins,
wherever it comes from, and what is read later does not count. If there is none, it
creates the material or element of that name from its own database, which then is the
first one. Database elements also appear without being named: for a material that is
declared with Z alone, and for those in a database material. An <element> without
fractions gets isotopes such as Si28. Names lose the address that Geant4 appends to
them.

Follows G4GDMLReadMaterials.cc, G4Element.cc and G4NistElementBuilder.cc of Geant4 11.4.0.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterable
from typing import NamedTuple

from . import geometry as base
from . import nist


class Scope:
    """The definitions of one file."""

    def __init__(self, prefix: str, names: base.FileScope) -> None:
        self.prefix = prefix
        self.names = names
        self.elements = [el for section in names.materials for el in section]
        self.stores: dict[str, dict[str, Definition]] = {
            "isotope": {},
            "element": {},
            "material": {},
        }
        for el in self.elements:
            kind, name = base.tag_name(el), el.get("name")
            if kind in self.stores and name is not None:
                definition = Definition(kind, name, self, el)
                self.stores[kind].setdefault(name, definition)

    def number(self, text: str) -> float | None:
        if not text:
            return None  # 0 in Geant4, but here also what stands for a missing value
        value = base.plain_number(text)
        if value is None:
            value = base.evaluate_expression(
                text, self.names.constants, self.names.matrices
            )
        return value


class Definition(NamedTuple):
    kind: str
    name: str
    # None for what Geant4 creates by itself. The element is None too, except for the
    # isotopes of an <element> whose formula is not the usual symbol.
    scope: Scope | None
    element: ET.Element | None


def plain_name(name: str) -> str:
    """The name without address, as G4GDMLRead::StripName cuts it."""
    return name.partition("0x")[0]


def component_kinds(kind: str, tag: str) -> tuple[str, ...]:
    """What a <fraction> or <composite> of a material or element can name."""
    if kind == "element":
        return ("isotope",)
    return ("element", "material") if tag == "fraction" else ("element",)


class ReadingOrder:
    """Reads all files as Geant4 does, only to see what each reference finds."""

    def __init__(
        self,
        scopes: dict[str, Scope],
        order: Iterable[tuple[str, ET.Element]],
    ) -> None:
        self._tables: dict[str, dict[str, Definition]] = {
            "isotope": {},
            "element": {},
            "material": {},
        }
        self._symbols: dict[str, Definition] = {}
        self._found: dict[int, Definition | None] = {}
        for prefix, el in order:
            if base.tag_name(el) == "materials":
                self._read_materials(scopes[prefix], el)
            elif (ref := base.child(el, "materialref")) is not None:
                self._found[id(el)] = self._material(ref.get("ref", ""))

    def found(self, el: ET.Element) -> Definition | None:
        """What Geant4 uses for a <volume>, or for a <fraction> or <composite>. None if
        it finds nothing at that point, and cannot load the file."""
        return self._found.get(id(el))

    def _read_materials(self, scope: Scope, section: ET.Element) -> None:
        for el in section:
            kind, name = base.tag_name(el), el.get("name", "")
            if kind not in self._tables:
                continue
            parts = [
                part
                for part in el
                if base.tag_name(part) == "fraction"
                or (kind == "material" and base.tag_name(part) == "composite")
            ]
            # The usual symbol, for what is declared with Z alone.
            symbol = None
            if kind != "isotope" and not parts:
                z = scope.number(el.get("Z", "0"))
                if z is not None and 1 <= round(z) <= len(nist.SYMBOLS):
                    symbol = nist.SYMBOLS[round(z) - 1]
            if kind == "material" and symbol:
                self._create_element(symbol)
            definition = Definition(kind, name, scope, el)
            self._add(definition)
            if kind == "element":
                formula = el.get("formula") or symbol or ""
                self._symbols.setdefault(formula, definition)
                if symbol:
                    self._create_isotopes(formula, symbol, el)
            if kind != "isotope":
                for part in parts:
                    self._found[id(part)] = self._component(kind, part)

    def _add(self, definition: Definition) -> None:
        table = self._tables[definition.kind]
        table.setdefault(plain_name(definition.name), definition)

    def _component(self, kind: str, part: ET.Element) -> Definition | None:
        ref = part.get("ref", "")
        if kind == "element":
            return self._tables["isotope"].get(plain_name(ref))
        # Geant4 asks for the material first, which can create it, but prefers the
        # element.
        fraction = base.tag_name(part) == "fraction"
        material = self._material(ref) if fraction else None
        return self._element(ref) or material

    def _material(self, ref: str) -> Definition | None:
        name = plain_name(ref)
        # A name that is not in the list may be from another version of Geant4.
        if name not in self._tables["material"] and name.startswith("G4_"):
            self._add(Definition("material", name, None, None))
            for symbol in nist.MATERIALS.get(name, ()):
                self._create_element(symbol)
        return self._tables["material"].get(name)

    def _element(self, ref: str) -> Definition | None:
        name = plain_name(ref)
        definition = self._tables["element"].get(name) or self._symbols.get(name)
        if definition is None and name in nist.ISOTOPES:
            definition = self._create_element(name)
        return definition

    def _create_element(self, symbol: str) -> Definition:
        """Has no effect if Geant4 has created this one before."""
        definition = Definition("element", symbol, None, None)
        self._create_isotopes(symbol, symbol, None)
        self._add(definition)
        self._symbols.setdefault(symbol, definition)
        return definition

    def _create_isotopes(
        self, formula: str, symbol: str, el: ET.Element | None
    ) -> None:
        for name in nist.ISOTOPES[symbol]:
            unusual = None if formula == symbol else el
            name = formula + name.removeprefix(symbol)
            self._add(Definition("isotope", name, None, unusual))


def same_as_database(entry: Definition, z: object, n: object, mass: object) -> bool:
    """Whether an element without isotopes of its own, or an isotope, is the one that
    Geant4 has under this name. Files round the masses, so 1 % is allowed."""
    if entry.element is not None or not isinstance(mass, (int, float)):
        return False
    if entry.kind == "element":
        expected = nist.MOLAR_MASSES[entry.name]
        same = z == nist.SYMBOLS.index(entry.name) + 1
    elif entry.kind == "isotope":
        symbol = entry.name.rstrip("0123456789")
        expected = float(entry.name.removeprefix(symbol))
        same = z == nist.SYMBOLS.index(symbol) + 1 and n == expected
    else:
        return False
    return same and abs(mass - expected) <= 0.01 * expected
