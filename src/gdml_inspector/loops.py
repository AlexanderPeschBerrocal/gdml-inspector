"""Expand GDML ``<loop>`` elements the way Geant4's reader does.

A loop repeats its children for each value of a ``<variable>``. Geant4 accepts
loops in ``<solids>``, ``<structure>`` and ``<volume>`` only. While one runs,
``name[i]`` in a name or reference becomes ``name_{i-1}``, and afterwards the
variable keeps its last value, so expressions are evaluated in document order.
"""

from __future__ import annotations

import copy
import re
import xml.etree.ElementTree as ET
from collections import Counter

from . import geometry as g

LOOP_PARENTS = {"solids", "structure", "volume"}
# Copies of loop bodies made for one document, nested loops included.
MAX_LOOP_COPIES = 1_000_000
_VERTEX_KEYS = ("vertex1", "vertex2", "vertex3", "vertex4")
_NAME_KEYS = ("name", "ref", "solid", "surfaceproperty", *_VERTEX_KEYS)
# Sections with values that only a comparison reads, and their attributes that are
# texts, not expressions.
_COMPARED_SECTIONS = {"materials", "solids"}
_TEXT_KEYS = {*_NAME_KEYS, "lunit", "aunit", "unit", "type", "model", "finish"}
_TEXT_KEYS |= {"formula", "state"}
_BRACKETS = re.compile(r"\[([^\[\]]*)\]")


def resolve(builder: g.GDMLSceneBuilder) -> None:
    """Evaluate every expression attribute, expanding loops on the way."""
    if not any(g.tag_name(el) == "loop" for el in builder.root.iter()):
        for el in builder.root.iter():
            record_names(builder, el)
            builder._resolve_expression_attributes(el)
        return
    _Expander(builder).walk(builder.root)


def record_names(builder: g.GDMLSceneBuilder, el: ET.Element) -> None:
    """Remember the names with brackets outside loops. Geant4 solves these only in the
    names of placements, with the values that the variables have here."""
    for key in ("name", "ref"):
        if "[" in (text := el.get(key, "")):
            try:
                builder.placement_names[el] = _solve_brackets(builder, text)
            except ValueError:
                pass  # Geant4 cannot load the file


def _solve_brackets(builder: g.GDMLSceneBuilder, text: str) -> str:
    def solve(match: re.Match[str]) -> str:
        # Geant4 takes an empty index for 0, but not one of spaces.
        indices = [(index or "0").strip() for index in match[1].split(",")]
        return "".join(f"_{_integer(builder, index) - 1}" for index in indices)

    return _BRACKETS.sub(solve, text)


def _integer(builder: g.GDMLSceneBuilder, text: str) -> int:
    value = g.evaluate_expression(text, builder.constants, builder.matrices)
    if value is None or not value.is_integer():
        raise ValueError(f"{g.quoted(text)} is not an integer")
    return int(value)


class _Expander:
    def __init__(self, builder: g.GDMLSceneBuilder) -> None:
        self.builder = builder
        self.copies = 0
        self.running = 0  # nested loops around the current element
        self.compared = False  # whether it is in one of _COMPARED_SECTIONS

    def walk(self, el: ET.Element) -> None:
        if g.tag_name(el) in _COMPARED_SECTIONS:
            self.compared = True
            self._walk(el)
            self.compared = False
        else:
            self._walk(el)

    def _walk(self, el: ET.Element) -> None:
        if self.running:
            self._solve_names(el)
        else:
            record_names(self.builder, el)
        if self.compared:
            self._solve_numbers(el)
        self.builder._resolve_expression_attributes(el)
        if all(g.tag_name(daughter) != "loop" for daughter in el):
            for daughter in el:
                self.walk(daughter)
            return
        expanded: list[ET.Element] = []
        generated: list[ET.Element] = []
        for daughter in el:
            if g.tag_name(daughter) != "loop":
                self.walk(daughter)
                expanded.append(daughter)
                continue
            copies = self._expand(daughter, el)
            if copies is None:
                expanded.append(daughter)
            else:
                expanded.extend(copies)
                generated.extend(copies)
        el[:] = expanded
        parent = g.tag_name(el)
        if parent == "solids":
            # pyg4ometry's own reader does not expand loops.
            self.builder.generated_solids.update(
                solid.attrib["name"] for solid in generated if "name" in solid.attrib
            )
        elif parent == "volume":
            _number_repeated_names(expanded, generated, self.builder.placement_names)

    def _expand(self, loop: ET.Element, parent: ET.Element) -> list[ET.Element] | None:
        """The loop's copies, or None (with a diagnostic) if it cannot run."""
        constants = dict(self.builder.constants)
        copies = self.copies
        self.running += 1
        try:
            tag = g.tag_name(parent)
            if tag not in LOOP_PARENTS:
                raise ValueError(f"GDML does not allow a loop in <{tag}>")
            return self._run(loop)
        except ValueError as exc:
            # Expand a nest completely or not at all.
            self.builder.constants.clear()
            self.builder.constants.update(constants)
            self.copies = copies
            owner = parent.get("name") or g.tag_name(parent)
            self.builder.scene.diagnose(
                "unsupported-loop",
                "error",
                "unsupported",
                "loop",
                f"GDML <loop for={g.quoted(loop.get('for', ''))}> in {owner!r} not "
                f"expanded, its contents are missing: {exc}",
                identifier=owner,
            )
            return None
        finally:
            self.running -= 1

    def _run(self, loop: ET.Element) -> list[ET.Element]:
        builder = self.builder
        variable = loop.get("for", "")
        if variable not in builder.variables:
            raise ValueError(f"{g.quoted(variable)} is not a <variable>")
        first = _integer(builder, loop.get("from") or "0")
        last = _integer(builder, loop.get("to") or "0")
        step = _integer(builder, loop.get("step") or "0")
        value = first if loop.get("from") else _integer(builder, variable)
        if (first < last and step <= 0) or (first > last and step >= 0):
            raise ValueError(f"from {first} to {last} in steps of {step} never ends")
        if value <= last and step <= 0:
            raise ValueError(f"from {value} to {last} in steps of {step} never ends")
        result: list[ET.Element] = []
        if value > last:
            builder.scene.diagnose(
                "empty-loop",
                "warning",
                "geometry",
                "loop",
                f"GDML <loop for={variable!r}> from {value} to {last} never runs; "
                "like Geant4, loops only count upwards.",
                identifier=variable,
            )
        while value <= last:
            self.copies += 1
            if self.copies > MAX_LOOP_COPIES:
                raise ValueError(f"more than {MAX_LOOP_COPIES:,} copies")
            builder.constants[variable] = float(value)
            for template in loop:
                if g.tag_name(template) == "loop":
                    result.extend(self._run(template))
                    continue
                element = copy.deepcopy(template)
                self.walk(element)
                result.append(element)
            value += step
        return result

    def _solve_names(self, el: ET.Element) -> None:
        for key in _NAME_KEYS:
            if "[" in el.get(key, ""):
                el.set(key, _solve_brackets(self.builder, el.attrib[key]))

    def _solve_numbers(self, el: ET.Element) -> None:
        """Evaluate the attributes that only a comparison reads, such as PhiTwist or
        a density, while the variables have the values that Geant4 uses here: those of
        this copy, or those from before a later loop."""
        for key, text in el.attrib.items():
            if key in _TEXT_KEYS:
                continue
            try:
                float(text)
            except ValueError:
                value = g.evaluate_expression(
                    text, self.builder.constants, self.builder.matrices
                )
                if value is not None:
                    el.set(key, repr(value))


def _number_repeated_names(
    daughters: list[ET.Element],
    generated: list[ET.Element],
    originals: dict[ET.Element, str],
) -> None:
    """Number loop placements whose name is not unique in their mother, like
    replica copies: placement paths identify them in every output. ``originals`` keeps
    the names that Geant4 uses."""

    def name(pv: ET.Element) -> str:
        ref = g.child(pv, "volumeref")
        return pv.get("name", ref.get("ref", "") if ref is not None else "physvol")

    names = Counter(name(pv) for pv in daughters if g.tag_name(pv) == "physvol")
    used = set(names)
    following: Counter[str] = Counter()
    for pv in generated:
        if g.tag_name(pv) != "physvol" or names[base := name(pv)] < 2:
            continue
        while (numbered := f"{base}[{following[base]}]") in used:
            following[base] += 1
        used.add(numbered)
        originals[pv] = pv.get("name", "")
        pv.set("name", numbered)
