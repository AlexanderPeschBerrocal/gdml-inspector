"""Compare two GDML files and report semantic differences.

The backend half of issue #9, made independent of meshing by #88: both files
are parsed into a semantic model (``semantic.py``) holding every placement,
whatever its solid, plus name-independent descriptions of solids (nested
sections, Boolean operands and their transforms) and materials (density and
composition). Placements are matched by address-suffix-insensitive path and
each pair is classified as unchanged, changed or uncomparable; repeated
placements that cannot be told apart are reported as ambiguous. ``compare.py``
shows the result in the browser, side by side or as an overlay.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Hashable, Iterator, Sequence
from functools import cached_property
from itertools import zip_longest
from pathlib import Path
from typing import Protocol, TypedDict, TypeVar, cast

from . import __version__
from . import geometry as base
from ._options import HelpFormatter, tolerance
from ._outputs import check_outputs
from .semantic import (
    Border,
    Description,
    Partners,
    Placement,
    SemanticModel,
    Surface,
    Table,
    build_model,
    compare_auxiliary,
    compare_values,
)

DEFAULT_TOLERANCE = 1e-6
DEFAULT_RELATIVE_TOLERANCE = 1e-9

# Diagnostics that do not make a comparison incomplete. Any other one does, because it
# means that something was guessed or left out, in one file or in both alike.
HARMLESS_DIAGNOSTICS = {
    "duplicate-definition": "the definition that Geant4 uses is compared",
    "empty-loop": "Geant4 does not run the loop either",
    "ignored-unit": "the unit that Geant4 uses is compared",
    "invalid-solid": "all parameters are compared, whether Geant4 accepts them or not",
    # Reported with the placements concerned, so not for unused definitions.
    "missing-solid-reference": "the placements of the solid are uncomparable",
    "several-worlds": "the world that Geant4 uses by default is compared",
    "unsupported-daughter": "the placements of the mother are uncomparable",
}


class AmbiguousDict(TypedDict):
    semanticPath: str
    pathsA: list[str]
    pathsB: list[str]


class _HasPath(Protocol):
    def __getitem__(self, key: str, /) -> object: ...


_P = TypeVar("_P", bound=_HasPath)


def _vec_sub(a: Sequence[float], b: Sequence[float]) -> list[float]:
    return [x - y for x, y in zip(a, b, strict=True)]


def _vec_len(v: Sequence[float]) -> float:
    return math.sqrt(sum(c * c for c in v))


def decompose_matrix(
    matrix12: list[float],
) -> tuple[list[float], list[float], list[float]]:
    """Split a stored row-major 3x4 matrix into (translation, scale,
    normalized linear part flattened column-major).

    Each linear column's length is that axis's scale magnitude; normalizing
    columns by their own length isolates everything else -- rotation *and*
    reflection -- as "orientation", since a reflection has unit column
    length and so does not show up as a scale change (a magnitude change and
    a handedness flip are different, independently meaningful edits). This
    deliberately does not attempt to attribute a handedness change to one
    specific axis's signed scale: doing so from the composed matrix alone is
    ambiguous in general (an ordinary 180-degree rotation also flips a
    column's sign along its own axis, with no reflection involved), so
    guessing would misclassify a common rotation as a scale change. Exact
    (to floating-point precision) for anything this codebase's own
    scale_matrix()/rot_x/y/z() can produce, since placement_matrix() always
    composes a diagonal scale with an orthonormal rotation; an approximation,
    not a true polar decomposition, for a general affine matrix with shear.
    """
    translation = [matrix12[3], matrix12[7], matrix12[11]]
    columns = [
        [matrix12[0], matrix12[4], matrix12[8]],
        [matrix12[1], matrix12[5], matrix12[9]],
        [matrix12[2], matrix12[6], matrix12[10]],
    ]
    scale = [_vec_len(c) for c in columns]
    normalized: list[float] = []
    for column, length in zip(columns, scale, strict=True):
        if length > 1e-12:
            normalized.extend(v / length for v in column)
        else:
            normalized.extend((0.0, 0.0, 0.0))
    return translation, scale, normalized


def _semantic_path(obj: _HasPath) -> str:
    return base.semantic_path(str(obj["path"]))


def _group(objects: list[_P], key: Callable[[_P], str]) -> dict[str, list[_P]]:
    groups: dict[str, list[_P]] = {}
    for obj in objects:
        groups.setdefault(key(obj), []).append(obj)
    return groups


def match_objects(
    objects_a: list[_P],
    objects_b: list[_P],
    fingerprints: Sequence[Callable[[_P], Hashable]] = (),
    key: Callable[[_P], str] = _semantic_path,
    content: Callable[[_P], Hashable] | None = None,
) -> tuple[list[tuple[_P, _P]], list[_P], list[_P], list[AmbiguousDict]]:
    """Match objects by ``key``, their path without addresses.

    Returns (matched, added, removed, ambiguous). If a path has one object on each
    side, they are paired. Otherwise the objects of a path pair in several steps. Each
    step has a value for every object, and pairs two objects if they are the only ones
    left on their sides with that value:

    1. The raw path. If one of the objects has an address, the exact ``content`` must
       agree too: Geant4 makes up new addresses for every file, so the same one can
       belong to another copy.
    2. Each of ``fingerprints`` in turn. The report first uses volume, content and
       world transform, which pairs copies with new addresses. Then it leaves out the
       content, which pairs copies whose solid or material changed in place.
    3. The raw path alone, which pairs copies that moved in a file with the same
       addresses.
    4. Being the only one left.

    If names of the path have an index that looks like an address, such as px0x0 and
    px0x1, and both sides have the same ones, all steps first pair only objects with the
    same index. ROOT numbers copies in this way, so if one is added or removed, others
    can have a new index.

    Anything else is reported as ambiguous rather than guessed, per #9's acceptance
    criteria: unnamed placements of one volume all have the same raw path, for example.

    Without ``content``, step 1 uses the raw path alone.
    """

    def name(obj: _P) -> Hashable:
        return str(obj["path"])

    def steps(a_list: list[_P], b_list: list[_P]) -> Iterator[Callable[[_P], Hashable]]:
        own: list[Callable[[_P], Hashable]] = [name, *fingerprints]
        if content is not None and any(map(_has_address, (*a_list, *b_list))):
            own = [lambda obj: (name(obj), content(obj)), *own[1:], name]
        if _same_index(a_list, b_list):
            yield from _with_index(own)
        yield from own

    groups_a, groups_b = _group(objects_a, key), _group(objects_b, key)
    matched: list[tuple[_P, _P]] = []
    added: list[_P] = []
    removed: list[_P] = []
    ambiguous: list[AmbiguousDict] = []
    for path in sorted(set(groups_a) | set(groups_b)):
        a_list = groups_a.get(path, [])
        b_list = groups_b.get(path, [])
        if not a_list:
            added.extend(b_list)
            continue
        if not b_list:
            removed.extend(a_list)
            continue
        if len(a_list) > 1 or len(b_list) > 1:
            for step in steps(a_list, b_list):
                a_list, b_list = _pair_by_fingerprint(a_list, b_list, step, matched)
                if len(a_list) <= 1 and len(b_list) <= 1:
                    break
        if len(a_list) == 1 and len(b_list) == 1:
            matched.append((a_list[0], b_list[0]))
        elif a_list or b_list:
            ambiguous.append(
                {
                    "semanticPath": path,
                    "pathsA": [str(obj["path"]) for obj in a_list],
                    "pathsB": [str(obj["path"]) for obj in b_list],
                }
            )
    return matched, added, removed, ambiguous


# Addresses are longer: the lowest pages of the memory are never used.
_INDEX = re.compile(r"0x[0-9a-fA-F]{1,4}(?=(?:\[\d+\])?(?:/|$))")


def _has_address(obj: _HasPath) -> bool:
    path = str(obj["path"])
    return path != base.semantic_path(path)


def _index(obj: _HasPath) -> tuple[str, ...]:
    return tuple(_INDEX.findall(str(obj["path"])))


def _same_index(objects_a: Sequence[_P], objects_b: Sequence[_P]) -> bool:
    """Both sides have the same indices, and at least one."""
    if len(objects_a) != len(objects_b) or not any(map(_index, objects_a)):
        return False
    return sorted(map(_index, objects_a)) == sorted(map(_index, objects_b))


def _with_index(
    steps: Sequence[Callable[[_P], Hashable]],
) -> list[Callable[[_P], Hashable]]:
    """The steps for objects with the same indices, and being the only one of these.
    Those without an index are not paired."""

    def both(step: Callable[[_P], Hashable]) -> Callable[[_P], Hashable]:
        return lambda obj: (_index(obj), step(obj)) if _index(obj) else id(obj)

    return [*map(both, steps), lambda obj: _index(obj) or id(obj)]


def _pair_by_fingerprint(
    a_list: list[_P],
    b_list: list[_P],
    fingerprint: Callable[[_P], Hashable],
    matched: list[tuple[_P, _P]],
) -> tuple[list[_P], list[_P]]:
    by_a: dict[Hashable, list[_P]] = {}
    for obj in a_list:
        by_a.setdefault(fingerprint(obj), []).append(obj)
    by_b: dict[Hashable, list[_P]] = {}
    for obj in b_list:
        by_b.setdefault(fingerprint(obj), []).append(obj)
    paired_a: set[int] = set()
    paired_b: set[int] = set()
    for key, group_a in by_a.items():
        group_b = by_b.get(key, [])
        if len(group_a) == 1 and len(group_b) == 1:
            matched.append((group_a[0], group_b[0]))
            paired_a.add(id(group_a[0]))
            paired_b.add(id(group_b[0]))
    return (
        [o for o in a_list if id(o) not in paired_a],
        [o for o in b_list if id(o) not in paired_b],
    )


def _exact_content(obj: Placement) -> Hashable:
    return obj.content, obj.matrix


def _position_fingerprint(obj: Placement) -> Hashable:
    """Volume name and world transform (rounded well below any tolerance a
    detector comparison would use)."""
    # A copy that is a slice of its mother has a volume of its own, leaf@mother.0.0.
    volume = base.semantic_name(obj.volume.partition("@")[0])
    return volume, tuple(round(v, 6) for v in obj.matrix)


def _placement_fingerprint(obj: Placement) -> Hashable:
    """Also the solid's and material's content, so that identical placements
    agree exactly."""
    return _position_fingerprint(obj), obj.content


Borders = tuple[Border, ...]


class _Twins:
    """Checks that matched placements are connected to matched placements. Copies that
    differ only in their address are matched by position and content, so it would not be
    noticed if they exchange their daughters or the partners of their border surfaces."""

    def __init__(self, matched: list[tuple[Placement, Placement]]) -> None:
        self.matched = matched
        needed = {id(a.mother) for a, _ in matched}
        borders = {id(a.borders): a.borders for a, _ in matched if a.borders}
        for partners in {b.partners: None for own in borders.values() for b in own}:
            needed.update(map(id, partners.placements))
        # Only placements that are a mother or a partner, by identity: there can be
        # millions of others.
        self.twins = {id(a): id(b) for a, b in matched if id(a) in needed}
        self.known = set(self.twins.values())
        self._links: dict[tuple[int, bool], dict[tuple[bool, int], str]] = {}
        self._surfaces: dict[str, Surface] = {}  # by their digest

    def same_mothers(self) -> bool:
        return all(
            self.twins.get(id(a.mother), id(b.mother)) == id(b.mother)
            for a, b in self.matched
        )

    def other_partners(self, comparator: _Comparator) -> Placement | None:
        """A placement whose border surfaces lead to other placements in B, if this is
        no change of their paths."""
        seen = set()
        for a, b in self.matched:
            pair = id(a.borders), id(b.borders)
            if pair in seen or not (a.borders or b.borders):
                continue
            seen.add(pair)
            links_a, links_b = (
                self._linked(a.borders, True),
                self._linked(b.borders, False),
            )
            if links_a == links_b or comparator.any_change(a.borders, b.borders):
                continue
            if links_a.keys() != links_b.keys() or any(
                comparator.surface(self._surfaces[x], self._surfaces[links_b[link]])
                for link, x in links_a.items()
                if x != links_b[link]
            ):
                return a
        return None

    def _linked(self, borders: Borders, in_a: bool) -> dict[tuple[bool, int], str]:
        """The digest of each border surface, by its direction and the matched placement
        at the other side, as in B."""
        key = id(borders), in_a
        if key not in self._links:
            links = self._links[key] = {}
            for border in borders:
                digest = border.surface.description.digest
                self._surfaces[digest] = border.surface
                for p in map(id, border.partners.placements):
                    if p in (self.twins if in_a else self.known):
                        links[border.first, self.twins[p] if in_a else p] = digest
        return self._links[key]


# The <physvol>s that have a placement at one path, in A and in B, by the identity of
# their Partners. The surfaces between a placement and all paths of a kind are the same.
_Kind = tuple[tuple[int, ...], tuple[int, ...]]
# For each kind, as an index, the first path and the number of paths.
_Groups = dict[int, tuple[str, int]]
_Changes = list[tuple[dict[str, object], int]]  # and how often each occurs


def _by_digest(surfaces: list[Surface]) -> dict[str, list[Surface]]:
    groups: dict[str, list[Surface]] = {}
    for surface in surfaces:
        groups.setdefault(surface.description.digest, []).append(surface)
    return groups


def _ordered(groups: dict[str, list[Surface]]) -> list[Surface]:
    surfaces = [surface for group in groups.values() for surface in group]
    return sorted(surfaces, key=lambda surface: surface.description.signature)


def _drop_equal(a: list[Surface], b: list[Surface]) -> None:
    same = min(len(a), len(b))
    del a[:same], b[:same]


def _sums(groups: dict[str, list[Surface]]) -> list[tuple[float, str]]:
    """A sum of the absolute numbers of each surface, in ascending order. The weights
    make it differ if the numbers of a table are only exchanged."""
    result = []
    for digest, group in groups.items():
        numbers: list[float] = []
        for _, (kind, value) in sorted(group[0].description.values.items()):
            if kind == "number":
                numbers.append(cast(float, value))
            elif kind == "table":
                numbers.extend(cast(Table, value)[1])
        total = sum(weight * abs(x) for weight, x in enumerate(numbers, 1))
        result.append((total, digest))
    return sorted(result)


class _Comparator:
    """Compares matched placements, caching per pair of solid and material
    references since many placements share them."""

    def __init__(
        self,
        model_a: SemanticModel,
        model_b: SemanticModel,
        tolerances: dict[str, float],
    ) -> None:
        self.a, self.b = model_a, model_b
        self.names = model_a.physvol_names | model_b.physvol_names
        for model in model_a, model_b:
            borders = {id(obj.borders): obj.borders for obj in model.placements}
            for partners in {b.partners: None for own in borders.values() for b in own}:
                partners.use_names(self.names)
        self.tolerances = tolerances
        # Whether to list one change of a placement if none is to a closest partner, and
        # the number of placements for which this was not done.
        self.all_copies = False
        self.unlisted = 0
        self._all_groups: dict[Partners, _Groups] = {}
        # By the identity of the borders, which copies share.
        self._connections: dict[int, dict[tuple[bool, int], list[Surface]]] = {}
        self._kind_changes: dict[tuple[int, int, bool, int], _Changes] = {}
        self._any_changes: dict[tuple[int, int], tuple[bool, str, _Changes] | None] = {}
        self._in_both: dict[Partners, bool] = {}
        self._solids: dict[tuple[str, str], tuple[dict[str, object], list[str]]] = {}
        self._materials: dict[tuple[str, str], tuple[dict[str, object], list[str]]] = {}
        self._surfaces: dict[tuple[str, str], dict[str, dict[str, object]]] = {}

    def solid(self, ref_a: str, ref_b: str) -> tuple[dict[str, object], list[str]]:
        key = (ref_a, ref_b)
        if key not in self._solids:
            self._solids[key] = self._compare_solids(
                self.a.solids[ref_a], self.b.solids[ref_b]
            )
        return self._solids[key]

    def _compare_solids(
        self, desc_a: Description, desc_b: Description
    ) -> tuple[dict[str, object], list[str]]:
        changes: dict[str, object] = {}
        issues = [f"A: {i}" for i in desc_a.issues] + [f"B: {i}" for i in desc_b.issues]
        type_a, type_b = desc_a.values["type"][1], desc_b.values["type"][1]
        if type_a != type_b:
            changes["solidType"] = {"from": type_a, "to": type_b}
            return changes, issues
        dims: dict[str, object] = {}
        structure: dict[str, object] = {}
        for key, change in compare_values(
            desc_a.values, desc_b.values, self.tolerances
        ).items():
            va, vb = desc_a.values.get(key), desc_b.values.get(key)
            numeric = all(v is not None and v[0] != "text" for v in (va, vb))
            (dims if numeric else structure)[key] = change
        if dims:
            changes["dimensions"] = dims
        if structure:
            changes["solidStructure"] = structure
        return changes, issues

    def material(
        self, obj_a: Placement, obj_b: Placement
    ) -> tuple[dict[str, object], list[str]]:
        key = (obj_a.materialKey, obj_b.materialKey)
        if key not in self._materials:
            self._materials[key] = self._compare_materials(obj_a, obj_b)
        return self._materials[key]

    def _compare_materials(
        self, obj_a: Placement, obj_b: Placement
    ) -> tuple[dict[str, object], list[str]]:
        name_a = base.semantic_name(obj_a.material)
        name_b = base.semantic_name(obj_b.material)
        desc_a = self.a.materials.get(obj_a.materialKey)
        desc_b = self.b.materials.get(obj_b.materialKey)
        renamed = {"from": name_a, "to": name_b}
        if desc_a is None or desc_b is None:
            # A material not defined in the file, such as a Geant4 NIST
            # material, is known only by its name.
            if name_a != name_b:
                return {"material": renamed}, []
            if desc_a is None and desc_b is None:
                return {}, []
            side = "A" if desc_a is None else "B"
            return {}, [
                f"material {name_a!r} is defined in only one file (not in {side}); "
                "its content was not compared"
            ]
        issues = [f"A: {i}" for i in desc_a.issues] + [f"B: {i}" for i in desc_b.issues]
        properties = compare_values(desc_a.values, desc_b.values, self.tolerances)
        if properties:
            return {"material": {**renamed, "properties": properties}}, issues
        return {}, issues

    def surface(self, a: Surface | None, b: Surface | None) -> dict[str, object] | None:
        """What differs between two surfaces, of which one can be absent."""
        desc_a = a.description if a else Description()
        desc_b = b.description if b else Description()
        key = desc_a.digest, desc_b.digest
        if key not in self._surfaces:
            self._surfaces[key] = compare_values(
                desc_a.values, desc_b.values, self.tolerances
            )
        properties = self._surfaces[key]
        if not properties and (a is None) == (b is None):
            return None
        return {
            "from": a.name if a else None,
            "to": b.name if b else None,
            "properties": properties,
        }

    def skin(self, a: Surface | None, b: Surface | None) -> dict[str, object] | None:
        change = self.surface(a, b)
        if change is None:
            return None
        volume = a.volume if a else b.volume if b else ""
        return {"volume": base.semantic_name(volume), **change}

    @cached_property
    def _shared_paths(self) -> set[str]:
        paths_a, paths_b = (
            {obj.key(self.names) for obj in model.placements}
            for model in (self.a, self.b)
        )
        return paths_a & paths_b

    @cached_property
    def _kinds(self) -> tuple[dict[str, int], list[tuple[Counter[int], Counter[int]]]]:
        """The kind of each place, as an index in the list of all kinds."""
        owners: dict[str, tuple[list[int], list[int]]] = {}
        for side, model in enumerate((self.a, self.b)):
            borders = {id(obj.borders): obj.borders for obj in model.placements}
            for partners in {b.partners: None for own in borders.values() for b in own}:
                for place, _ in self._places(partners, partners.paths):
                    owners.setdefault(place, ([], []))[side].append(id(partners))
        numbers: dict[_Kind, int] = {}
        kinds = {
            place: numbers.setdefault((tuple(a), tuple(b)), len(numbers))
            for place, (a, b) in owners.items()
        }
        # Thousands of <physvol>s can have the same path apart from their address.
        return kinds, [(Counter(a), Counter(b)) for a, b in numbers]

    def _places(self, partners: Partners, paths: list[str]) -> list[tuple[str, str]]:
        """Those of the paths that both files have, as a place and the path to show. If
        all copies were added, removed or renamed, the place is only the name."""
        if partners not in self._in_both:
            shared = not self._shared_paths.isdisjoint(partners.paths)
            self._in_both[partners] = shared
        if not self._in_both[partners]:
            return [("/" + partners.paths[0].rpartition("/")[2], paths[0])]
        return [(path, path) for path in paths if path in self._shared_paths]

    def _groups(self, partners: Partners, paths: list[str]) -> _Groups:
        groups: _Groups = {}
        for place, path in dict.fromkeys(self._places(partners, paths)):
            kind = self._kinds[0][place]
            first, count = groups.get(kind, (path, 0))
            groups[kind] = first, count + 1
        return groups

    def _connected(self, borders: Borders) -> dict[tuple[bool, int], list[Surface]]:
        """The surfaces of a placement by Border.first and the identity of Partners."""
        connected = self._connections.get(id(borders))
        if connected is None:
            connected = self._connections[id(borders)] = {}
            for border in borders:
                key = border.first, id(border.partners)
                connected.setdefault(key, []).append(border.surface)
        return connected

    def _changes_to(self, a: Borders, b: Borders, first: bool, kind: int) -> _Changes:
        """What changed between a placement and the paths of a kind."""
        key = id(a), id(b), first, kind
        if key not in self._kind_changes:
            old, new = (
                self._surfaces_to(own, first, ids)
                for own, ids in zip((a, b), self._kinds[1][kind], strict=True)
            )
            self._kind_changes[key] = self._surface_changes(old, new)
        return self._kind_changes[key]

    def _surfaces_to(
        self, borders: Borders, first: bool, ids: Counter[int]
    ) -> list[Surface]:
        connected = self._connected(borders)
        # Either can be long, but seldom both.
        if len(ids) <= len(connected):
            keys = [(first, i) for i in ids if (first, i) in connected]
        else:
            keys = [key for key in connected if key[0] == first and key[1] in ids]
        return [x for key in keys for x in connected[key] * ids[key[1]]]

    def any_change(self, a: Borders, b: Borders) -> tuple[bool, str, _Changes] | None:
        """One change between a placement and any copy of its partners."""
        key = id(a), id(b)
        if key not in self._any_changes:
            self._any_changes[key] = next(self._all_changes(a, b), None)
        return self._any_changes[key]

    def _all_changes(
        self, a: Borders, b: Borders
    ) -> Iterator[tuple[bool, str, _Changes]]:
        seen = set()
        for border in *a, *b:
            groups = self._all_groups.get(border.partners)
            if groups is None:
                groups = self._groups(border.partners, border.partners.paths)
                self._all_groups[border.partners] = groups
            for kind, (path, _) in groups.items():
                if (border.first, kind) not in seen:
                    seen.add((border.first, kind))
                    changes = self._changes_to(a, b, border.first, kind)
                    if changes:
                        yield border.first, path, changes

    def borders(self, obj_a: Placement, obj_b: Placement) -> list[dict[str, object]]:
        """The border surfaces that changed. Each connects all copies of one <physvol>
        with all copies of the other, but only the closest partners are listed."""
        a, b = obj_a.borders, obj_b.borders
        example = self.any_change(a, b)
        if example is None:
            return []
        own = obj_a.key(self.names)
        found: list[tuple[bool, str, int, _Changes]] = []
        if self.all_copies:
            first, path, changes = example
            found.append((first, path, 1, changes))
        else:
            closest: dict[tuple[bool, int], tuple[int, str]] = {}
            to_others = set()
            for border in *a, *b:
                groups = self._groups(border.partners, border.partners.closest(own))
                for kind, (path, count) in groups.items():
                    key = border.first, kind
                    closest[key] = max(closest.get(key, (0, "")), (count, path))
                    if not border.to_itself:
                        to_others.add(key)
            for (first, kind), (count, path) in closest.items():
                changes = self._changes_to(a, b, first, kind)
                # A surface of a placement with itself is listed for one direction.
                if (
                    first
                    or path != own
                    or (first, kind) in to_others
                    or changes != self._changes_to(a, b, True, kind)
                ):
                    found.append((first, path, count, changes))
        entries = []
        for first, path, copies, changes in sorted(found, key=lambda f: f[:2]):
            paths = (own, path) if first else (path, own)
            for change, count in changes:
                entry = {"first": paths[0], "second": paths[1], **change}
                if count * copies > 1:
                    entry["count"] = count * copies
                entries.append(entry)
        self.unlisted += not entries
        return entries

    def _surface_changes(self, a: list[Surface], b: list[Surface]) -> _Changes:
        """The changes between two lists without order, and how often each occurs.
        Several placements can have the same path apart from their address."""
        by_a, by_b = _by_digest(a), _by_digest(b)
        for key in by_a.keys() & by_b.keys():
            _drop_equal(by_a[key], by_b[key])
        if not any(by_a.values()) and not any(by_b.values()):
            return []
        by_a = {key: group for key, group in by_a.items() if group}
        by_b = {key: group for key, group in by_b.items() if group}
        # Only surfaces with nearly the same sum of numbers can be equal.
        relative = self.tolerances["relative"]
        margin = (1 + relative) / (1 - relative) + 1e-9 if relative < 1 else math.inf
        sums = _sums(by_b)
        for total, key_a in _sums(by_a):
            group_a = by_a[key_a]
            for value, key_b in sums[bisect_left(sums, (total / margin, "")) :]:
                if value > total * margin or not group_a:
                    break
                group_b = by_b[key_b]
                if group_b and not self.surface(group_a[0], group_b[0]):
                    _drop_equal(group_a, group_b)
        changes: dict[tuple[str, str], dict[str, object]] = {}
        counts: Counter[tuple[str, str]] = Counter()
        for old, new in zip_longest(_ordered(by_a), _ordered(by_b)):
            pair = (
                old.description.digest if old else "",
                new.description.digest if new else "",
            )
            if pair not in changes:
                change = self.surface(old, new)
                if change is None:
                    continue
                changes[pair] = change
            counts[pair] += 1
        return [(changes[pair], count) for pair, count in counts.items()]

    def pair(
        self, obj_a: Placement, obj_b: Placement
    ) -> tuple[dict[str, object], list[str]]:
        changes: dict[str, object] = {}
        issues: list[str] = []
        for part, part_issues in (
            self.material(obj_a, obj_b),
            self.solid(obj_a.solid, obj_b.solid),
        ):
            changes.update(part)
            issues.extend(part_issues)

        unexpanded_a, unexpanded_b = obj_a.unexpanded, obj_b.unexpanded
        if unexpanded_a.values or unexpanded_b.values:
            unexpanded = compare_values(
                unexpanded_a.values, unexpanded_b.values, self.tolerances
            )
            if unexpanded:
                changes["unexpandedDaughters"] = unexpanded
            issues.extend(sorted(set(unexpanded_a.issues) | set(unexpanded_b.issues)))

        if obj_a.copynumber != obj_b.copynumber:
            changes["copynumber"] = {"from": obj_a.copynumber, "to": obj_b.copynumber}
        for label, number in ("A", obj_a.copynumber), ("B", obj_b.copynumber):
            if isinstance(number, str):
                issues.append(
                    f"{label}: copynumber={base.quoted(number)} is not an integer"
                )
        if obj_a.auxiliary != obj_b.auxiliary:
            changes["auxiliary"] = compare_auxiliary(obj_a.auxiliary, obj_b.auxiliary)

        if obj_a.skin is not obj_b.skin:
            skin = self.skin(obj_a.skin, obj_b.skin)
            if skin is not None:
                changes["skinSurface"] = skin
        if obj_a.borders or obj_b.borders:
            borders = self.borders(obj_a, obj_b)
            if borders:
                changes["borderSurfaces"] = borders
        for label, obj in ("A", obj_a), ("B", obj_b):
            own = [obj.skin] if obj.skin else []
            texts = (
                issue
                for surface in (*own, *(border.surface for border in obj.borders))
                for issue in surface.description.issues
            )
            issues.extend(f"{label}: {text}" for text in dict.fromkeys(texts))

        if obj_a.matrix == obj_b.matrix:
            return changes, issues
        tol = self.tolerances
        translation_a, scale_a, orientation_a = decompose_matrix(list(obj_a.matrix))
        translation_b, scale_b, orientation_b = decompose_matrix(list(obj_b.matrix))
        translation_delta = _vec_len(_vec_sub(translation_a, translation_b))
        if translation_delta > tol["length"]:
            changes["translation"] = {
                "from": translation_a,
                "to": translation_b,
                "delta": translation_delta,
            }
        if any(
            not math.isclose(x, y, rel_tol=tol["relative"], abs_tol=tol["relative"])
            for x, y in zip(scale_a, scale_b, strict=True)
        ):
            changes["scale"] = {"from": scale_a, "to": scale_b}
        if any(
            abs(x - y) > tol["angle"]
            for x, y in zip(orientation_a, orientation_b, strict=True)
        ):
            changes["orientation"] = {"changed": True}
        return changes, issues


def _summary_item(obj: Placement) -> dict[str, object]:
    return {
        "path": obj.path,
        "material": obj.material,
        "solidType": obj.solidType,
    }


def _scale_texts(label: str, scales: list[base.DiagnosticDict]) -> list[str]:
    """One text for all of them: a file can have thousands."""
    if not scales:
        return []
    count = sum(diagnostic["count"] for diagnostic in scales)
    text = scales[0]["message"]
    if count > 1:
        text = (
            f"{count} placements have a scale other than 1 and -1, for example: {text}"
        )
    return [f"Source {label}: {text}"]


def build_report(
    model_a: SemanticModel,
    model_b: SemanticModel,
    tolerance: float = DEFAULT_TOLERANCE,
    angle_tolerance: float | None = None,
    relative_tolerance: float = DEFAULT_RELATIVE_TOLERANCE,
) -> dict[str, object]:
    tolerances = {
        "length": tolerance,
        "angle": tolerance if angle_tolerance is None else angle_tolerance,
        "relative": relative_tolerance,
    }
    objects_a, objects_b = model_a.placements, model_b.placements
    comparator = _Comparator(model_a, model_b, tolerances)

    def key(obj: Placement) -> str:
        return obj.key(comparator.names)

    fingerprints = _placement_fingerprint, _position_fingerprint
    for content in _exact_content, None:
        matched, added, removed, ambiguous = match_objects(
            objects_a, objects_b, fingerprints, key, content
        )
        twins = _Twins(matched)
        relinked = twins.other_partners(comparator)
        if relinked is None and twins.same_mothers():
            break  # else equal addresses in both files can show what changed

    for all_copies in False, True:
        comparator.all_copies = all_copies
        changed: list[dict[str, object]] = []
        uncomparable: list[dict[str, object]] = []
        unchanged = 0
        for obj_a, obj_b in matched:
            changes, issues = comparator.pair(obj_a, obj_b)
            identity = {
                "pathA": obj_a.path,
                "pathB": obj_b.path,
                "semanticPath": key(obj_a),
            }
            if changes:
                entry = {**identity, **changes}
                if issues:
                    entry["incomplete"] = issues
                changed.append(entry)
            elif issues:
                uncomparable.append({**identity, "reasons": issues})
            else:
                unchanged += 1
        if changed or added or removed or not comparator.unlisted:
            break  # else the only changes are between different copies of a volume

    reasons: list[str] = []
    if ambiguous:
        reasons.append(f"{len(ambiguous)} ambiguous group(s) were not paired")
    partial = len(uncomparable) + sum("incomplete" in entry for entry in changed)
    if partial:
        reasons.append(
            f"{partial} placement(s) could not be fully compared, see their entries"
        )
    limitations: list[str] = []
    if relinked:
        text = (
            f"The border surfaces of {key(relinked)} lead to other copies in B whose "
            "paths are equal apart from the addresses, which is not listed as a change. "
            "Give these placements different names to compare them."
        )
        reasons.append(text)
        limitations.append(text)
    if comparator.unlisted and not comparator.all_copies:
        limitations.append(
            f"The border surfaces of {comparator.unlisted} placement(s) changed only "
            "between different copies of a volume. These changes are not listed."
        )
    userinfo = compare_auxiliary(model_a.userinfo, model_b.userinfo)
    if userinfo:
        # Regions and cuts, for example: a real difference, but not one of a placement.
        text = (
            "The auxiliary entries in <userinfo> differ, which is not counted as a "
            f"change of any placement: {base.shorten(', '.join(userinfo), 200)}"
        )
        reasons.append(text)
        limitations.append(text)
    coverage: dict[str, object] = {"matched": len(matched)}
    for label, model, objects in (("A", model_a, objects_a), ("B", model_b, objects_b)):
        incomplete = sorted(ref for ref, d in model.solids.items() if not d.complete)
        incomplete_materials = sorted(
            ref for ref, d in model.materials.items() if not d.complete
        )
        unexpanded: dict[str, int] = {}
        for obj in objects:
            for issue in obj.unexpanded.issues:
                tag = issue.split(" ", 1)[0]
                unexpanded[tag] = unexpanded.get(tag, 0) + 1
        coverage[label] = {
            "placements": len(objects),
            "solids": len(model.solids),
            "incompleteSolids": incomplete,
            "materials": len(model.materials),
            "incompleteMaterials": incomplete_materials,
            "externalMaterials": sorted(
                base.semantic_name(m) for m in model.external_materials
            ),
            "unexpandedConstructs": unexpanded,
            # Placements whose volume has a skin surface, or that are the first side
            # of a border surface.
            "skinSurfaces": sum(obj.skin is not None for obj in objects),
            "borderSurfaces": sum(b.first for obj in objects for b in obj.borders),
        }
        for kind, lost in sorted(model.lost_surfaces.items()):
            named = "a volume" if kind == "skinsurface" else "a placement"
            text = (
                f"Source {label}: {len(lost)} {kind} element(s) name {named} that was "
                f"not found and were not compared, for example {lost[0]}. Check the "
                "names; the placements of an assembly cannot be compared here, and "
                "Geant4 cannot load the file if the name does not exist."
            )
            reasons.append(text)
            limitations.append(text)
        if incomplete:
            limitations.append(
                f"Source {label}: {len(incomplete)} solid(s) could not be fully "
                f"described (e.g. {incomplete[0]!r}); see uncomparable entries."
            )
        if incomplete_materials:
            limitations.append(
                f"Source {label}: {len(incomplete_materials)} material(s) could "
                f"not be fully described (e.g. {incomplete_materials[0]!r}); see "
                "uncomparable entries."
            )
        if model.external_materials:
            limitations.append(
                f"Source {label}: {len(model.external_materials)} material(s) are not "
                "defined in the file and were compared by name only."
            )
        for tag, count in sorted(unexpanded.items()):
            limitations.append(
                f"Source {label}: {count} {tag} construct(s) are not expanded; "
                "only their declared parameters were compared."
            )
        scales = [d for d in model.diagnostics if d["code"] == "invalid-scale"]
        uncertain = [d for d in scales if d["identifier"] in model.uncertain_scales]
        # Geant4 never resizes a volume, so a positive scale of one has no effect.
        harmless = [d for d in scales if d not in uncertain]
        reasons.extend(_scale_texts(label, uncertain))
        limitations.extend(_scale_texts(label, uncertain))
        limitations.extend(_scale_texts(label, harmless))
        for diagnostic in model.diagnostics:
            if diagnostic["code"] == "invalid-scale":
                continue
            message = f"Source {label}: {diagnostic['message']}"
            affects = diagnostic["code"] not in HARMLESS_DIAGNOSTICS
            if affects:
                reasons.append(message)
            # The other worlds are left out, like all volumes that are not placed.
            several = diagnostic["code"] == "several-worlds"
            if (
                affects
                or several
                or (
                    diagnostic["severity"] == "error"
                    and diagnostic["category"] in {"reference", "numeric"}
                )
            ):
                limitations.append(message)

    return {
        "schema": 2,
        "sourceA": str(model_a.source),
        "sourceB": str(model_b.source),
        "digestA": base.source_digest(model_a.source),
        "digestB": base.source_digest(model_b.source),
        "backendA": "structure",
        "backendB": "structure",
        "tolerance": tolerance,
        "tolerances": tolerances,
        "units": {
            "length": "mm",
            "angle": "rad",
            "density": "g/cm3",
            "molarMass": "g/mole",
        },
        "complete": not reasons,
        "incompleteReasons": reasons,
        "summary": {
            "added": len(added),
            "removed": len(removed),
            "changed": len(changed),
            "ambiguous": len(ambiguous),
            "uncomparable": len(uncomparable),
            "unchanged": unchanged,
        },
        "added": [_summary_item(o) for o in added],
        "removed": [_summary_item(o) for o in removed],
        "changed": changed,
        "uncomparable": uncomparable,
        "ambiguous": ambiguous,
        "coverage": coverage,
        "limitations": limitations,
    }


def _print_bucket(
    label: str, items: list[object], line: Callable[[object], object]
) -> None:
    if not items:
        return
    print(f"{label}:")
    for item in items[:8]:
        print(f"  - {line(item)}")
    if len(items) > 8:
        print(f"  - ... {len(items) - 8} more")


def _aspect(key: str, change: object) -> str:
    """The name of a change; of a surface, also what it belongs to."""
    if key == "skinSurface":
        return f"{key} of volume {cast(dict, change)['volume']}"
    if key == "borderSurfaces":
        pairs = [f"{b['first']} -> {b['second']}" for b in cast(list[dict], change)]
        pairs = list(dict.fromkeys(pairs))
        more = f" and {len(pairs) - 2} more" if len(pairs) > 2 else ""
        return f"{key} {', '.join(pairs[:2])}{more}"
    return key


def print_summary(report: dict[str, object]) -> None:
    # The report stays a plain JSON-shaped dict; casts bridge that boundary
    # for this purely cosmetic printing.
    print(f"Comparing {report['sourceA']} vs {report['sourceB']}")
    print(f"  A: {report['digestA']}")
    print(f"  B: {report['digestB']}")
    s = cast(dict, report["summary"])
    print(
        f"Added: {s['added']}  Removed: {s['removed']}  Changed: {s['changed']}  "
        f"Ambiguous: {s['ambiguous']}  Uncomparable: {s['uncomparable']}  "
        f"Unchanged: {s['unchanged']}"
    )
    _print_bucket("Added", cast(list, report["added"]), lambda o: cast(dict, o)["path"])
    _print_bucket(
        "Removed", cast(list, report["removed"]), lambda o: cast(dict, o)["path"]
    )
    _print_bucket(
        "Changed",
        cast(list, report["changed"]),
        lambda o: (
            f"{base.shown_path(cast(dict, o)['pathA'])}: "
            + ", ".join(
                _aspect(k, cast(dict, o)[k])
                for k in cast(dict, o)
                if k not in {"pathA", "pathB", "semanticPath", "incomplete"}
            )
        ),
    )
    _print_bucket(
        "Ambiguous (not paired)",
        cast(list, report["ambiguous"]),
        lambda o: (
            f"{cast(dict, o)['semanticPath']}: {len(cast(dict, o)['pathsA'])} in A, "
            f"{len(cast(dict, o)['pathsB'])} in B"
        ),
    )
    _print_bucket(
        "Uncomparable",
        cast(list, report["uncomparable"]),
        lambda o: (
            f"{base.shown_path(cast(dict, o)['pathA'])}: {cast(dict, o)['reasons'][0]}"
        ),
    )
    reasons = cast(list, report["incompleteReasons"])
    _print_bucket(
        "Limitations",
        [text for text in cast(list, report["limitations"]) if text not in reasons],
        lambda item: item,
    )
    if not report["complete"]:
        print_incomplete(report)
    elif not (s["added"] or s["removed"] or s["changed"]):
        print("No differences in the compared fields.")


def print_incomplete(report: dict[str, object]) -> None:
    """Say that the result is no proof, and why."""
    s = cast(dict, report["summary"])
    if s["added"] or s["removed"] or s["changed"] or s["ambiguous"]:
        meaning = "there may be more differences than those listed"
    else:
        meaning = (
            "no differences were found, but this does not show that the files are equal"
        )
    _print_bucket(
        f"COMPARISON INCOMPLETE: {meaning}. Reasons",
        cast(list, report["incompleteReasons"]),
        lambda item: item,
    )


def add_tolerance_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--tolerance",
        type=tolerance,
        default=DEFAULT_TOLERANCE,
        metavar="MM",
        help="Largest length difference (mm) treated as unchanged; also the "
        "angle tolerance unless --angle-tolerance is given",
    )
    parser.add_argument(
        "--angle-tolerance",
        type=tolerance,
        default=None,
        metavar="RAD",
        help="Largest angle difference (rad) treated as unchanged, and the "
        "largest change of a normalized orientation entry",
    )
    parser.add_argument(
        "--relative-tolerance",
        type=tolerance,
        default=DEFAULT_RELATIVE_TOLERANCE,
        metavar="X",
        help="Largest relative difference of dimensionless and material "
        "quantities treated as unchanged",
    )


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="gdml-inspector --diff",
        description=(
            "Compare two GDML files by their parsed structure and report added, "
            "removed, changed, ambiguous and uncomparable placements."
        ),
        formatter_class=HelpFormatter,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    parser.add_argument("gdml_a", type=Path, metavar="A.gdml", help="First GDML file")
    parser.add_argument("gdml_b", type=Path, metavar="B.gdml", help="Second GDML file")
    add_tolerance_options(parser)
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Write the full structured comparison as JSON to this path",
    )
    # Accepted for compatibility: the comparison no longer meshes anything,
    # so neither the tessellation backend nor the export budgets apply.
    parser.add_argument(
        "--backend",
        choices=base.BACKENDS,
        default=None,
        help="Ignored; the comparison does not mesh solids",
    )
    parser.add_argument("--max-objects", type=int, default=None, help="Ignored")
    parser.add_argument("--max-vertices", type=int, default=None, help="Ignored")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    for label, path in (("A", args.gdml_a), ("B", args.gdml_b)):
        if not path.is_file():
            print(f"GDML file {label} not found: {path}", file=sys.stderr)
            return 2

    model_a, model_b = build_model(args.gdml_a), build_model(args.gdml_b)
    check_outputs(
        [("--report", args.report)],
        [("input file A", args.gdml_a), ("input file B", args.gdml_b)],
        model_a.referenced | model_b.referenced,
    )
    report = build_report(
        model_a,
        model_b,
        tolerance=args.tolerance,
        angle_tolerance=args.angle_tolerance,
        relative_tolerance=args.relative_tolerance,
    )
    print_summary(report)

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"Wrote diff report {args.report}")

    s = cast(dict, report["summary"])
    if s["added"] or s["removed"] or s["changed"] or s["ambiguous"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
