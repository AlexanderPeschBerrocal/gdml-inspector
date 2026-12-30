"""Changes that ``--diff`` once missed while its report said ``complete`` (#195).

What a file means was checked with Geant4 11.4's reader: which definition it uses
when files share a name, which solid attributes have a unit, and how it numbers
copies.
"""

import json
import re
from collections import Counter
from pathlib import Path

import pytest

import gdml_inspector
from gdml_inspector import diff, semantic
from gdml_inspector.semantic import build_model

BOX = '<box name="shape" x="2" y="4" z="6" lunit="mm"/>'
WORLD = '<materialref ref="Galactic"/><solidref ref="world_box"/>'
LEAF = '<volumeref ref="leaf"/>'
SAME = {"added": 0, "removed": 0, "changed": 0, "ambiguous": 0, "uncomparable": 0}


def material(name, density, extra=""):
    return (
        f'<material name="{name}" Z="6"><D value="{density}" unit="g/cm3"/>'
        f'<atom value="12"/>{extra}</material>'
    )


def volume(name, daughters="", *, ref="G4_Si", solid="shape"):
    return (
        f'<volume name="{name}"><materialref ref="{ref}"/><solidref ref="{solid}"/>'
        f"{daughters}</volume>"
    )


def place(name, content, attributes=""):
    return f'<physvol name="{name}" {attributes}>{content}</physvol>'


def leaf_and_world(leaf="", placement="", attributes="", *, ref="G4_Si"):
    daughter = place("placed", f'<volumeref ref="leaf"/>{placement}', attributes)
    return (
        volume("leaf", leaf, ref=ref) + f'<volume name="world">{WORLD}{daughter}'
        "</volume>"
    )


@pytest.fixture
def geometry(write_gdml, tmp_path):
    """Write a main file and its external files into a folder of their own."""
    count = 0

    def write(files=None, **main):
        nonlocal count
        count += 1
        folder = tmp_path / f"geometry-{count}"
        folder.mkdir()
        for name, options in (files or {}).items():
            write_gdml(**options).rename(folder / f"{name}.gdml")
        options = {"solids": BOX, "structure": leaf_and_world()} | main
        return write_gdml(**options).rename(folder / "main.gdml")

    return write


def compare(path_a, path_b):
    return diff.build_report(build_model(path_a), build_model(path_b))


def assert_same(report):
    assert {k: report["summary"][k] for k in SAME} == SAME
    assert report["complete"] is True
    assert report["incompleteReasons"] == []


def changes(report):
    """What changed, by semantic path."""
    skip = {"pathA", "pathB", "semanticPath"}
    return {
        entry["semanticPath"]: {k: v for k, v in entry.items() if k not in skip}
        for entry in report["changed"]
    }


def external(name):
    return place(name, f'<file name="{name}.gdml"/>')


def part(name, materials, *, define="", daughters="", ref="Mix"):
    """An external file whose world volume has the material ``ref``."""
    return {
        "define": define,
        "materials": materials,
        "solids": BOX.replace("shape", f"{name}_shape"),
        "structure": volume(name, daughters, ref=ref, solid=f"{name}_shape"),
        "world": name,
    }


def with_parts(geometry, parts, *, materials="", placed=("part",)):
    return geometry(
        parts,
        materials=materials,
        structure=f'<volume name="world">{WORLD}{"".join(map(external, placed))}'
        "</volume>",
    )


# --- Problems that make a comparison incomplete --------------------------------


def missing_file(geometry):
    return with_parts(geometry, {})


def unreadable_file(geometry):
    path = with_parts(geometry, {})
    (path.parent / "part.gdml").write_text("<gdml>", encoding="utf-8")
    return path


def unknown_unit(geometry):
    return geometry(solids=BOX.replace("mm", "furlong"))


def unknown_density_unit(geometry):
    text = material("Mix", 1).replace("g/cm3", "stone/pint")
    return geometry(materials=text, structure=leaf_and_world(ref="Mix"))


def unknown_expression(geometry):
    return geometry(solids=BOX.replace('"2"', '"nowhere+1"'))


def unknown_twist(geometry):
    solid = '<twistedbox name="shape" x="1" y="1" z="1" PhiTwist="nowhere"/>'
    return geometry(solids=solid)


def unknown_density(geometry):
    text = material("Mix", "nowhere")
    return geometry(materials=text, structure=leaf_and_world(ref="Mix"))


def unknown_position(geometry):
    return geometry(structure=leaf_and_world(placement='<position x="nowhere"/>'))


def unknown_copynumber(geometry):
    return geometry(structure=leaf_and_world(attributes='copynumber="nowhere"'))


def unsupported_loop(geometry):
    loop = f'<loop for="nowhere" to="3" step="1">{BOX}</loop>'
    return geometry(solids=BOX + loop)


def missing_volume(geometry):
    ref = '<volumeref ref="nowhere"/>'
    return geometry(
        structure=f'<volume name="world">{WORLD}{place("placed", ref)}</volume>'
    )


def invalid_scale(geometry, x=-2):
    return geometry(structure=leaf_and_world(placement=f'<scale x="{x}" y="1" z="1"/>'))


def undefined_material(geometry):
    return geometry(structure=leaf_and_world(ref="nowhere"))


def no_setup(geometry):
    path = geometry()
    text = re.sub("<setup.*</setup>", "", path.read_text(encoding="utf-8"))
    path.write_text(text, encoding="utf-8")
    return path


INCOMPLETE = {
    missing_file: "missing file",
    unreadable_file: "Cannot expand file 'part.gdml'",
    unknown_unit: "furlong",
    unknown_density_unit: "stone/pint",
    unknown_expression: "nowhere+1",
    unknown_twist: "nowhere",
    unknown_density: "nowhere",
    unknown_position: "nowhere",
    unknown_copynumber: "nowhere",
    unsupported_loop: "nowhere",
    missing_volume: "nowhere",
    invalid_scale: "(-2, 1, 1)",
    undefined_material: "'nowhere'",
    no_setup: "no <setup>",
}


@pytest.mark.parametrize("problem", INCOMPLETE, ids=lambda f: f.__name__)
def test_the_same_problem_in_both_files_is_not_a_proof(geometry, capsys, problem):
    path = problem(geometry)
    out = path.parent / "report.json"
    assert diff.main([str(path), str(path), "--report", str(out)]) == 0
    report = json.loads(out.read_text())
    assert report["complete"] is False
    assert report["incompleteReasons"]
    details = [r for entry in report["uncomparable"] for r in entry["reasons"]]
    text = INCOMPLETE[problem]
    assert any(text in reason for reason in report["incompleteReasons"] + details)
    printed = capsys.readouterr().out
    assert "COMPARISON INCOMPLETE" in printed
    assert "No differences in the compared fields." not in printed
    assert text in printed


def scaled(geometry, *scales, ref="leaf"):
    placed = "".join(
        place(f"p{i}", f'<volumeref ref="{ref}"/><scale x="{x}" y="1" z="1"/>')
        for i, x in enumerate(scales)
    )
    assembly = f'<assembly name="group">{place("part", LEAF)}</assembly>'
    world = f'<volume name="world">{WORLD}{placed}</volume>'
    return geometry(structure=volume("leaf") + assembly + world)


def test_a_positive_scale_of_a_volume_has_no_effect(geometry):
    """Geant4 never resizes a volume, so nothing is guessed. Exported files can have
    many scales such as 0.99998."""
    rounded = scaled(geometry, *(0.99998 + i / 1e7 for i in range(20)))
    for report in (
        compare(rounded, rounded),
        compare(rounded, scaled(geometry, *[1] * 20)),
    ):
        assert_same(report)
        text = report["limitations"][0]
        assert text.startswith("Source A: 20 placements have a scale other than 1")


@pytest.mark.parametrize("scale, ref", [(-2, "leaf"), (0, "leaf"), (2, "group")])
def test_other_scales_are_incomplete_with_one_reason(geometry, scale, ref):
    path = scaled(geometry, *[scale] * 20, 3, ref=ref)
    report = compare(path, path)
    assert report["complete"] is False
    count = 21 if ref == "group" else 20
    texts = [f"Source {s}: {count} placements have a scale" for s in "AB"]
    for text, reason in zip(texts, report["incompleteReasons"], strict=True):
        assert reason.startswith(text)


def test_a_scale_of_minus_one_against_minus_two_is_incomplete(geometry):
    report = compare(invalid_scale(geometry, -1), invalid_scale(geometry, -2))
    assert report["complete"] is False
    (reason,) = report["incompleteReasons"]
    assert reason.startswith("Source B: ") and "(-2, 1, 1)" in reason


def test_a_problem_in_one_file_is_named_with_its_file(geometry):
    report = compare(geometry(), unknown_unit(geometry))
    assert report["complete"] is False
    assert {k: report["summary"][k] for k in SAME} == SAME
    (reason,) = report["incompleteReasons"]
    assert reason.startswith("Source B: ") and "furlong" in reason
    assert reason in report["limitations"]


def test_problems_that_hide_nothing_leave_a_comparison_complete(geometry):
    """An invalid solid, a repeated definition and a loop that never runs are
    compared like any other content."""
    path = geometry(
        define='<variable name="i" value="5"/>'
        '<position name="p" x="1"/><position name="p" x="2"/>',
        solids=BOX.replace('"2"', '"-2"')
        + '<loop for="i" to="3" step="1"><orb name="o" r="1"/></loop>',
        structure=leaf_and_world(placement='<positionref ref="p"/>'),
    )
    codes = {d["code"] for d in build_model(path).diagnostics}
    assert codes == {"duplicate-definition", "invalid-solid", "empty-loop"}
    assert_same(compare(path, path))


def test_every_diagnostic_code_has_a_decision():
    """Codes not known to be harmless count as a problem, so a new one cannot turn a
    comparison into a false proof. This test only asks for a decision about it."""
    source = "".join(
        p.read_text(encoding="utf-8")
        for p in sorted(Path(gdml_inspector.__file__).parent.glob("*.py"))
    )
    used = set(re.findall(r'\.diagnose\(\s*"([a-z0-9-]+)"', source))
    assert "external-file" in used
    # From meshing and budgets, which a comparison has not.
    never = {
        "boolean-approximated",
        "boolean-empty",
        "limit-reached",
        "pyg4ometry-fallback",
        "unsupported-solid-type",
    }
    incomplete = {
        "external-file",
        "invalid-scale",
        "missing-setup",
        "undefined-material",
        "missing-volume-reference",
        "unevaluable-expression",
        "unknown-unit",
        "unsupported-loop",
    }
    assert used == never | incomplete | set(diff.HARMLESS_DIAGNOSTICS)


def test_ambiguous_and_uncomparable_placements_are_reasons(geometry):
    dangling = '<union name="shape"><first ref="nowhere"/><second ref="x"/></union>'
    report = compare(geometry(solids=dangling), geometry(solids=dangling))
    assert report["incompleteReasons"] == [
        "1 placement(s) could not be fully compared, see their entries"
    ]
    copies = place("copy", '<volumeref ref="leaf"/>') * 2
    path = geometry(
        structure=volume("leaf") + f'<volume name="world">{WORLD}{copies}</volume>'
    )
    assert compare(path, path)["incompleteReasons"] == [
        "1 ambiguous group(s) were not paired"
    ]


# --- Solids that refer to other solids ----------------------------------------

SOLIDS_WITH_PARTS = {
    "reflectedSolid": '<reflectedSolid name="shape" solid="{ref}" sx="-1"/>',
    "scaledSolid": '<scaledSolid name="shape"><solidref ref="{ref}"/>'
    '<scale x="1" y="2" z="1"/></scaledSolid>',
    "multiUnion": '<multiUnion name="shape"><multiUnionNode name="n">'
    '<solid ref="{ref}"/><position x="1"/></multiUnionNode></multiUnion>',
    "union": '<union name="shape"><first ref="{ref}"/><second ref="{ref}"/></union>',
}


def solid_with_part(kind, x, name="inner", y=4):
    return f'<box name="{name}" x="{x}" y="{y}" z="6"/>' + SOLIDS_WITH_PARTS[
        kind
    ].format(ref=name)


@pytest.mark.parametrize("kind", SOLIDS_WITH_PARTS)
def test_a_change_inside_a_referenced_solid_is_reported(geometry, kind):
    before = geometry(solids=solid_with_part(kind, 2))
    assert_same(compare(before, geometry(solids=solid_with_part(kind, 2, "renamed"))))
    entry = changes(compare(before, geometry(solids=solid_with_part(kind, 3))))
    dimensions = entry["world/placed"]["dimensions"]
    assert all(key.endswith(".x") for key in dimensions)
    assert [c["to"] for c in dimensions.values()] == [3.0] * len(dimensions)


@pytest.mark.parametrize("kind", SOLIDS_WITH_PARTS)
def test_a_referenced_solid_that_is_missing_is_incomplete(geometry, kind):
    path = geometry(solids=SOLIDS_WITH_PARTS[kind].format(ref="nowhere"))
    report = compare(path, path)
    assert report["complete"] is False
    (entry,) = report["uncomparable"]
    assert "solid 'nowhere' is not defined" in entry["reasons"][0]


@pytest.mark.parametrize("kind", SOLIDS_WITH_PARTS)
def test_solids_in_external_files_are_followed(geometry, kind):
    def write(x, main=2):
        solids = solid_with_part(kind, x).replace("shape", "part_shape")
        parts = {"part": part("part", "", ref="G4_Si") | {"solids": solids}}
        return geometry(
            parts,
            solids=f'<box name="other" x="{main}" y="1" z="1"/>',
            structure=f'<volume name="world">{WORLD}{external("part")}</volume>',
        )

    assert_same(compare(write(2), write(2)))
    assert_same(compare(write(2), write(2, main=9)))
    assert list(changes(compare(write(2), write(3)))) == ["world/part"]


@pytest.mark.parametrize("kind", SOLIDS_WITH_PARTS)
def test_a_part_shared_by_name_with_another_file_is_the_first_one(geometry, kind):
    """Geant4 uses the first solid of a name in every file."""

    def write(main, own):
        solids = solid_with_part(kind, own).replace("shape", "part_shape")
        parts = {"part": part("part", "", ref="G4_Si") | {"solids": solids}}
        return geometry(
            parts,
            solids=f'<box name="inner" x="{main}" y="4" z="6"/>',
            structure=f'<volume name="world">{WORLD}{external("part")}</volume>',
        )

    assert_same(compare(write(2, 3), write(2, 4)))
    assert list(changes(compare(write(2, 3), write(5, 3)))) == ["world/part"]


# --- Attributes that are angles or plain numbers ------------------------------

ANGLES = [
    ("twistedbox", "PhiTwist"),
    ("twistedtrd", "PhiTwist"),
    ("twistedtrap", "PhiTwist"),
    ("twistedtrap", "Theta"),
    ("twistedtrap", "Phi"),
    ("twistedtrap", "Alph"),
    ("twistedtubs", "twistedangle"),
    ("twistedtubs", "phi"),
    ("twistedtubs", "totphi"),
    ("hype", "inst"),
    ("hype", "outst"),
    ("trap", "alpha1"),
    ("reflectedSolid", "rx"),
    ("reflectedSolid", "ry"),
    ("reflectedSolid", "rz"),
]
NUMBERS = [
    ("twistedtubs", "nseg"),
    ("elcone", "dx"),
    ("elcone", "dy"),
    ("polyhedra", "numsides"),
    ("reflectedSolid", "sx"),
    ("reflectedSolid", "sz"),
]
LENGTHS = [
    ("eltube", "dx"),
    ("reflectedSolid", "dx"),
    ("twistedtubs", "zlen"),
    ("arb8", "v1x"),
]


def one_attribute(geometry, kind, attribute, value, units):
    part = '<box name="inner" x="1" y="1" z="1"/>' if kind == "reflectedSolid" else ""
    ref = 'solid="inner"' if part else ""
    return geometry(
        solids=f'{part}<{kind} name="shape" {ref} {attribute}="{value}" {units}/>'
    )


@pytest.mark.parametrize("kind, attribute", ANGLES)
def test_angles_are_compared_with_their_unit(geometry, kind, attribute):
    def write(value, unit):
        return one_attribute(geometry, kind, attribute, value, f'aunit="{unit}"')

    assert_same(compare(write(180, "deg"), write("pi", "rad")))
    entry = changes(compare(write(1, "deg"), write(1, "rad")))["world/placed"]
    assert entry["dimensions"][attribute]["unit"] == "rad"


@pytest.mark.parametrize("kind, attribute", NUMBERS)
def test_numbers_do_not_depend_on_the_length_unit(geometry, kind, attribute):
    def write(value, unit):
        return one_attribute(geometry, kind, attribute, value, f'lunit="{unit}"')

    assert_same(compare(write(5, "mm"), write(5, "cm")))
    entry = changes(compare(write(5, "mm"), write(0.5, "cm")))["world/placed"]
    assert entry["dimensions"][attribute] == {"from": 5.0, "to": 0.5, "unit": ""}


def test_equal_components_match_whatever_their_order(geometry):
    elements = "".join(
        f'<element name="{name}" Z="1"><atom value="1.008"/></element>'
        for name in ("Ha", "Hb")
    )

    def write(*parts):
        fractions = "".join(f'<fraction n="{n}" ref="{ref}"/>' for ref, n in parts)
        mixture = f'<material name="Mix"><D value="1"/>{fractions}</material>'
        return geometry(
            materials=elements + mixture, structure=leaf_and_world(ref="Mix")
        )

    first = write(("Ha", 0.1), ("Hb", 0.9))
    assert_same(compare(first, write(("Hb", 0.9), ("Ha", 0.1))))
    assert changes(compare(first, write(("Ha", 0.2), ("Hb", 0.8))))


def test_the_normals_of_a_cut_tube_do_not_depend_on_the_length_unit(geometry):
    def write(low, size):
        return geometry(
            solids=f'<cutTube name="shape" rmax="{size}" z="{size}" deltaphi="1" '
            f'lowX="{low}" lowY="0" lowZ="-1" highX="0" highY="0.3" highZ="1" '
            f'lunit="{"mm" if size == 10 else "cm"}"/>'
        )

    assert_same(compare(write(0.1, 10), write(0.1, 1)))
    assert changes(compare(write(0.1, 10), write(0.2, 1)))


@pytest.mark.parametrize("kind, attribute", LENGTHS)
def test_lengths_are_compared_with_their_unit(geometry, kind, attribute):
    def write(value, unit):
        return one_attribute(geometry, kind, attribute, value, f'lunit="{unit}"')

    assert_same(compare(write(5, "mm"), write(0.5, "cm")))
    assert changes(compare(write(5, "mm"), write(5, "cm")))


# --- Materials of external files ----------------------------------------------


def test_a_density_changed_in_an_external_file_is_reported(geometry):
    paths = [
        with_parts(geometry, {"part": part("part", material("Mix", density))})
        for density in (1, 5)
    ]
    report = compare(*paths)
    entry = changes(report)["world/part"]
    assert entry["material"] == {
        "from": "Mix",
        "to": "Mix",
        "properties": {"D": {"from": 1.0, "to": 5.0, "unit": "g/cm3"}},
    }
    assert report["complete"] is True
    assert report["coverage"]["A"]["externalMaterials"] == []
    assert not any("by name only" in text for text in report["limitations"])
    assert_same(compare(paths[0], paths[0]))


def test_a_density_changed_in_a_nested_external_file_is_reported(geometry):
    def write(density):
        return with_parts(
            geometry,
            {
                "inner": part("inner", material("Mix", density)),
                "part": part(
                    "part",
                    material("Other", 2),
                    daughters=external("inner"),
                    ref="Other",
                ),
            },
        )

    entry = changes(compare(write(1), write(5)))
    assert list(entry) == ["world/part/inner"]
    assert entry["world/part/inner"]["material"]["properties"]["D"]["to"] == 5.0


def test_an_external_material_uses_the_definitions_of_its_own_file(geometry):
    def write(value, define):
        text = material("Mix", value)
        return with_parts(geometry, {"part": part("part", text, define=define)})

    five = '<constant name="d" value="5"/>'
    assert_same(compare(write("5", ""), write("d", five)))
    report = compare(write("d", five), write("d", five.replace("5", "6")))
    assert changes(report)["world/part"]["material"]["properties"]["D"] == {
        "from": 5.0,
        "to": 6.0,
        "unit": "g/cm3",
    }


def test_same_named_materials_of_two_files_are_not_mixed_up(geometry):
    def write(first, second):
        return with_parts(
            geometry,
            {
                "one": part("one", material("Mix", first)),
                "two": part("two", material("Mix", second)),
            },
            placed=("one", "two"),
        )

    assert_same(compare(write(1, 5), write(1, 5)))
    assert list(changes(compare(write(1, 5), write(1, 6)))) == ["world/two"]
    # Geant4 uses the first definition it reads everywhere, so a change of this one
    # concerns both volumes.
    entry = changes(compare(write(1, 5), write(2, 5)))
    assert entry["world/one"]["material"]["properties"] == {
        "D": {"from": 1.0, "to": 2.0, "unit": "g/cm3"}
    }
    assert entry["world/two"]["material"]["properties"] == {
        "firstDefinition.D": {"from": 1.0, "to": 2.0, "unit": "g/cm3"}
    }


def test_the_first_definition_of_an_element_is_compared_too(geometry):
    def element(z):
        return (
            f'<element name="E" Z="{z}"><atom value="20"/></element>'
            '<material name="Mix"><D value="3"/><fraction n="1" ref="E"/></material>'
        )

    def write(main):
        parts = {"part": part("part", element(8))}
        return with_parts(geometry, parts, materials=main)

    assert_same(compare(write(element(6)), write(element(6))))
    # Equal definitions in both files are one definition.
    assert_same(compare(write(""), write(element(8))))
    assert "world/part" in changes(compare(write(element(6)), write(element(7))))


def test_an_external_file_can_use_a_material_of_the_main_file(geometry):
    paths = [
        with_parts(
            geometry, {"part": part("part", "")}, materials=material("Mix", density)
        )
        for density in (1, 5)
    ]
    assert_same(compare(paths[0], paths[0]))
    entry = changes(compare(*paths))["world/part"]
    assert entry["material"]["properties"]["D"]["to"] == 5.0


def test_moving_a_material_to_another_file_is_no_difference(geometry):
    text = material("Mix", 1)
    assert_same(
        compare(
            with_parts(geometry, {"part": part("part", text)}),
            with_parts(geometry, {"part": part("part", "")}, materials=text),
        )
    )


def test_a_solid_in_an_external_file_uses_its_own_definitions(geometry):
    def write(own, main):
        def constant(value):
            return f'<constant name="twist" value="{value}"/>'

        solid = '<twistedbox name="part_shape" x="1" y="1" z="1" PhiTwist="twist"/>'
        spec = part("part", "", ref="G4_Si", define=constant(own)) | {"solids": solid}
        return geometry(
            {"part": spec},
            define=constant(main),
            structure=f'<volume name="world">{WORLD}{external("part")}</volume>',
        )

    assert_same(compare(write(0.1, 0.5), write(0.1, 0.6)))
    assert list(changes(compare(write(0.1, 0.5), write(0.2, 0.5)))) == ["world/part"]


# --- The order in which Geant4 reads definitions --------------------------------


def test_material_of_a_volume_in_a_later_structure(geometry):
    structure = volume("unused") + "</structure><structure>" + leaf_and_world(ref="Mix")
    paths = [
        geometry(materials=material("Mix", density), structure=structure)
        for density in (1, 5)
    ]
    report = compare(*paths)
    assert report["complete"] is True
    assert changes(report)["world/placed"]["material"]["properties"]["D"] == {
        "from": 1.0,
        "to": 5.0,
        "unit": "g/cm3",
    }


def germanium(density):
    return f'<material name="G4_Ge" Z="32"><D value="{density}"/></material>'


def incomplete(report, text):
    assert report["complete"] is False
    return any(text in reason for reason in incomplete_texts(report))


def incomplete_texts(report):
    entries = [*report["uncomparable"], *report["changed"]]
    return [
        *report["incompleteReasons"],
        *(text for e in entries for text in e.get("reasons", e.get("incomplete", []))),
    ]


def test_the_order_of_files_decides_about_a_material_of_the_database(geometry):
    # If the file without a definition is read first, Geant4 creates its own G4_Ge,
    # and the other file's definition has no effect.
    parts = {
        "one": part("one", "", ref="G4_Ge"),
        "two": part("two", germanium(9), ref="G4_Ge"),
    }
    first = with_parts(geometry, parts, placed=("one", "two"))
    second = with_parts(geometry, parts, placed=("two", "one"))
    assert_same(compare(first, first))
    report = compare(first, second)
    entry = changes(report)["world/two"]["material"]["properties"]
    assert entry["firstDefinition.type"] == {"from": "external", "to": None, "unit": ""}
    # The volume of the other file has no definition to compare with.
    assert [e["semanticPath"] for e in report["uncomparable"]] == ["world/one"]


@pytest.mark.parametrize("before", [True, False], ids=["before", "after"])
def test_a_volume_before_the_file_uses_the_database(geometry, before):
    def write(density):
        leaf = volume("leaf", ref="G4_Ge")
        module = (
            f'<volume name="holder">{WORLD.replace("world_box", "shape")}'
            f"{external('part')}</volume>"
        )
        structure = (leaf + module) if before else (module + leaf)
        placed = "".join(
            place(name, f'<volumeref ref="{name}"/>') for name in ("leaf", "holder")
        )
        return geometry(
            {"part": part("part", germanium(density), ref="G4_Ge")},
            structure=f'{structure}<volume name="world">{WORLD}{placed}</volume>',
        )

    assert_same(compare(write(5), write(5)))
    entry = changes(compare(write(5), write(6)))
    assert ("world/leaf" in entry) is not before


@pytest.mark.parametrize("before", [True, False], ids=["before", "after"])
def test_a_material_that_is_read_too_late_is_incomplete(geometry, before):
    placed = [external("part"), external("user")]
    path = geometry(
        {"part": part("part", material("Mix", 1)), "user": part("user", "")},
        structure=f'<volume name="world">{WORLD}'
        f"{''.join(reversed(placed) if before else placed)}</volume>",
    )
    report = compare(path, path)
    if before:
        assert incomplete(report, "Material 'Mix' is not defined")
    else:
        assert_same(report)


@pytest.mark.parametrize("tag", ["fraction", "composite"])
def test_a_component_must_be_defined_before_it_is_used(geometry, tag):
    element = '<element name="E" Z="8"><atom value="16"/></element>'
    mixture = f'<material name="Mix"><D value="3"/><{tag} n="1" ref="E"/></material>'

    def write(materials):
        return geometry(materials=materials, structure=leaf_and_world(ref="Mix"))

    assert_same(compare(write(element + mixture), write(element + mixture)))
    late = write(mixture + element)
    assert incomplete(compare(late, late), "element 'E' is used before it is defined")


def germanium_mixture(value, *, first="", kind="element"):
    """An element or isotope with the name of one in Geant4's database."""
    if kind == "element":
        text = f'<element name="Ge" Z="32"><atom value="{value}"/></element>'
    else:
        text = (
            f'<isotope name="Ge74" Z="32" N="74"><atom value="{value}"/></isotope>'
            '<element name="Own"><fraction n="1" ref="Ge74"/></element>'
        )
    ref = "Ge" if kind == "element" else "Own"
    mixture = f'<material name="Mix"><D value="3"/><fraction n="1" ref="{ref}"/>'
    return f"{first}{text}{mixture}</material>"


@pytest.mark.parametrize("kind", ["element", "isotope"])
def test_a_component_with_a_predefined_name_depends_on_the_order(geometry, kind):
    # A material that is given by Z=32 creates Geant4's germanium and its isotopes.
    plain = material("Plain", 2).replace('Z="6"', 'Z="32"')

    def write(value, first):
        return geometry(
            materials=germanium_mixture(value, first=first, kind=kind),
            structure=leaf_and_world(ref="Mix"),
        )

    own, database = write(40, ""), write(40, plain)
    assert_same(compare(own, own))
    assert_same(compare(database, database))
    entry = changes(compare(own, database))["world/placed"]["material"]["properties"]
    assert any("firstDefinition" in key for key in entry)
    # The usual values are those of the database.
    usual = 72.61 if kind == "element" else 73.92
    assert_same(compare(write(usual, ""), write(usual, plain)))


def test_an_element_creates_its_isotopes(geometry):
    # So an isotope that is defined after it has no effect.
    element = '<element name="Any" Z="32"><atom value="72.61"/></element>'
    paths = [
        geometry(
            materials=germanium_mixture(40, first=first, kind="isotope"),
            structure=leaf_and_world(ref="Mix"),
        )
        for first in ("", element)
    ]
    entry = changes(compare(*paths))["world/placed"]["material"]["properties"]
    assert any("firstDefinition" in key for key in entry)


def test_a_component_can_be_an_element_of_the_database(geometry):
    def write(ref):
        mixture = f'<material name="Mix"><D value="3"/><fraction n="1" ref="{ref}"/>'
        return geometry(
            materials=f"{mixture}</material>", structure=leaf_and_world(ref="Mix")
        )

    assert_same(compare(write("Ge"), write("Ge")))
    assert_same(compare(write("G4_WATER"), write("G4_WATER")))
    assert "world/placed" in changes(compare(write("Ge"), write("Si")))
    unknown = write("Unknown")
    assert incomplete(compare(unknown, unknown), "'Unknown' is not defined")


def test_an_undefined_material_counts_in_a_volume_that_is_not_placed(geometry):
    path = geometry(structure=volume("unused", ref="Nowhere") + leaf_and_world())
    assert incomplete(compare(path, path), "Material 'Nowhere' is not defined")


# --- Values a material refers to ---------------------------------------------


def with_property(
    geometry, values, *, name="index", prop="RINDEX", coldim=2, ref=None, define=""
):
    matrix = f'<matrix name="{name}" coldim="{coldim}" values="{values}"/>'
    text = f'<property name="{prop}" ref="{ref or name}"/>'
    return geometry(
        define=define + matrix,
        materials=material("Mix", 1, text),
        structure=leaf_and_world(ref="Mix"),
    )


def properties(report):
    return changes(report)["world/placed"]["material"]["properties"]


def test_a_changed_property_table_is_reported(geometry):
    before = with_property(geometry, "2*eV 1.33 3*eV 1.34")
    assert properties(
        compare(before, with_property(geometry, "2*eV 1.33 3*eV 1.5"))
    ) == {
        "property[RINDEX]": {
            "from": [2, 2],
            "to": [2, 2],
            "unit": "",
            "changedValues": 1,
            "firstChanges": [{"row": 2, "column": 2, "from": 1.34, "to": 1.5}],
        }
    }
    # A row more, and the same numbers in another shape.
    longer = with_property(geometry, "2*eV 1.33 3*eV 1.34 4*eV 1.35")
    entry = properties(compare(before, longer))["property[RINDEX]"]
    assert (entry["from"], entry["to"], entry["changedValues"]) == ([2, 2], [3, 2], 2)
    assert entry["firstChanges"][1] == {
        "row": 3,
        "column": 2,
        "from": None,
        "to": 1.35,
    }
    column = with_property(geometry, "2*eV 1.33 3*eV 1.34", coldim=1)
    entry = properties(compare(before, column))["property[RINDEX]"]
    assert (entry["from"], entry["to"]) == ([2, 2], [4, 1])
    renamed = with_property(geometry, "2*eV 1.33 3*eV 1.34", prop="GROUPVEL")
    entries = properties(compare(before, renamed))
    assert {key: (e["from"], e["to"]) for key, e in entries.items()} == {
        "property[RINDEX]": ([2, 2], None),
        "property[GROUPVEL]": (None, [2, 2]),
    }


def test_a_large_changed_table_gives_a_small_entry(geometry):
    """The entry is repeated for every placement of the material (#247)."""

    def write(factor):
        values = " ".join(f"{i} {i * factor}" for i in range(1, 501))
        return with_property(geometry, values)

    report = compare(write(1), write(2))
    entry = properties(report)["property[RINDEX]"]
    assert entry["changedValues"] == 500
    assert [(c["row"], c["column"]) for c in entry["firstChanges"]] == [
        (1, 2),
        (2, 2),
        (3, 2),
    ]
    assert len(json.dumps(report["changed"])) < 1000


def test_the_tolerance_applies_to_each_value_of_a_table(geometry):
    paths = [with_property(geometry, f"1 1.33 2 {v}") for v in (1.34, 1.34000001)]
    assert properties(compare(*paths))["property[RINDEX]"]["changedValues"] == 1
    models = [build_model(path) for path in paths]
    assert_same(diff.build_report(*models, relative_tolerance=1e-6))


def test_the_same_property_table_written_differently_is_no_difference(geometry):
    before = with_property(geometry, "2*eV 1.33 3*eV 1.34")
    after = with_property(
        geometry,
        "e2 1.33 3000*meV 1.34".replace("meV", "millielectronvolt"),
        name="other",
        define='<quantity name="e2" value="0.002" unit="keV"/>',
    )
    assert_same(compare(before, after))


def test_a_shared_definition_is_described_once(geometry, monkeypatch):
    """Files have thousands of volumes with the same solid and large table (#247)."""
    path = with_property(geometry, "1 2 3 4")
    text = path.read_text()
    leaf = text[text.index('<volume name="leaf"') : text.index('<volume name="world"')]
    copies = "".join(leaf.replace("leaf", f"leaf{i}") for i in range(20))
    placed = "".join(place("p", f'<volumeref ref="leaf{i}"/>') for i in range(20))
    text = text.replace(leaf, leaf + copies)
    path.write_text(text.replace("<physvol", placed + "<physvol", 1))
    calls = Counter()

    def counted(name):
        original = getattr(semantic._Describer, name)

        def call(self, *args):
            calls[name] += 1
            return original(self, *args)

        monkeypatch.setattr(semantic._Describer, name, call)

    counted("_material_into")
    counted("_solid_into")
    original = semantic.Description.text
    monkeypatch.setattr(
        semantic.Description,
        "text",
        lambda self: calls.update(["text"]) or original(self),
    )
    assert len(build_model(path).placements) == 22
    # Two materials and two solids: those of the leaves and of the world.
    assert calls == {"_material_into": 2, "_solid_into": 2, "text": 4}


def test_a_property_without_a_matrix_is_incomplete(geometry):
    path = with_property(geometry, "2*eV 1.33", ref="nowhere")
    report = compare(path, path)
    assert report["complete"] is False
    (entry,) = report["uncomparable"]
    assert "matrix 'nowhere' is not defined" in entry["reasons"][0]


@pytest.mark.parametrize(
    "tag, unit, wrong", [("T", "kelvin", "eV"), ("P", "atm", "K"), ("MEE", "eV", "J/m")]
)
def test_the_unit_of_a_material_quantity_must_be_known(geometry, tag, unit, wrong):
    def write(unit):
        text = material("Mix", 1, f'<{tag} value="300" unit="{unit}"/>')
        return geometry(materials=text, structure=leaf_and_world(ref="Mix"))

    assert_same(compare(write(unit), write(unit)))
    # Geant4 aborts for a unit of another quantity too.
    report = compare(write(wrong), write(wrong))
    assert incomplete(report, f"{tag} of material 'Mix' has the unknown unit '{wrong}'")


def test_the_text_about_incomplete_materials_names_no_cause(geometry):
    """It can be a component, but also a unit, an expression or a matrix."""
    path = unknown_density_unit(geometry)
    text = (
        "1 material(s) could not be fully described (e.g. 'Mix'); see uncomparable "
        "entries."
    )
    assert compare(path, path)["limitations"] == [f"Source {s}: {text}" for s in "AB"]


def test_a_property_uses_the_matrix_of_its_own_file(geometry):
    def write(index, main):
        def matrix(value):
            return f'<matrix name="index" coldim="2" values="1 {value}"/>'

        text = material("Mix", 1, '<property name="RINDEX" ref="index"/>')
        parts = {"part": part("part", text, define=matrix(index))}
        return geometry(
            parts,
            define=matrix(main),
            structure=f'<volume name="world">{WORLD}{external("part")}</volume>',
        )

    assert_same(compare(write(1.3, 1), write(1.3, 2)))
    assert list(changes(compare(write(1.3, 1), write(1.4, 1)))) == ["world/part"]


def test_a_quantity_named_by_a_material_is_compared_by_value(geometry):
    def write(density, name="rho", unit="g/cm3"):
        text = f'<material name="Mix" Z="6"><Dref ref="{name}"/><atom value="12"/>'
        return geometry(
            define=f'<quantity name="{name}" value="{density}" unit="{unit}"/>',
            materials=text + "</material>",
            structure=leaf_and_world(ref="Mix"),
        )

    plain = geometry(materials=material("Mix", 2), structure=leaf_and_world(ref="Mix"))
    assert_same(compare(write(2), write(2000, "other", "mg/cm3")))
    assert_same(compare(write(2), plain))
    change = properties(compare(write(2), write(3)))
    assert change["D"]["from"] == pytest.approx(2)
    assert change["D"]["to"] == pytest.approx(3)


# --- Variables that a loop changes --------------------------------------------

LATER_LOOP = '<loop for="i" from="1" to="3" step="1"><orb name="o[i]" r="i"/></loop>'


def before_loop(geometry, value, *, content="", solid=BOX, materials="", files=None):
    """A geometry that uses ``i``, which a loop changes after that."""
    return geometry(
        files,
        define=f'<variable name="i" value="{value}"/>',
        solids=solid + LATER_LOOP,
        materials=materials,
        structure=leaf_and_world(content, ref="Mix" if materials else "G4_Si"),
    )


MIX = (
    '<element name="E" Z="6"><atom value="{atom}"/></element>'
    '<material name="Mix"><T value="{t}"/><D value="{d}"/>'
    '<fraction n="{n}" ref="E"/></material>'
)
MIX_VALUES = {"atom": "12", "t": "300", "d": "1", "n": "1"}


@pytest.mark.parametrize("key", MIX_VALUES)
def test_a_material_has_the_values_from_before_a_loop(geometry, key):
    def write(text, value):
        materials = MIX.format(**MIX_VALUES | {key: text})
        return before_loop(geometry, value, materials=materials)

    assert_same(compare(write("i", 5), write("5", 7)))
    assert list(changes(compare(write("i", 1), write("i", 5)))) == ["world/placed"]


def test_a_solid_has_the_values_from_before_a_loop(geometry):
    def write(text, value, after=False):
        solid = f'<twistedbox name="shape" x="5" y="5" z="5" PhiTwist="{text}"/>'
        solids = LATER_LOOP + solid if after else solid + LATER_LOOP
        define = f'<variable name="i" value="{value}"/>'
        return geometry(define=define, solids=solids)

    assert_same(compare(write("i/10", 2), write("0.2", 7)))
    assert changes(compare(write("i/10", 1), write("i/10", 2)))
    # After the loop, the variable has the value of its last step.
    assert_same(compare(write("i/10", 1, after=True), write("0.3", 1)))


@pytest.mark.parametrize(
    "define, content",
    [
        ('<constant name="c" value="i*2"/>', '<D value="c"/>'),
        ('<quantity name="c" value="i" unit="g/cm3"/>', '<Dref ref="c"/>'),
        (
            '<matrix name="c" coldim="1" values="i 7"/>',
            '<property name="P" ref="c"/><D value="1"/>',
        ),
    ],
    ids=["constant", "quantity", "matrix"],
)
def test_a_definition_has_the_values_from_before_a_loop(geometry, define, content):
    text = f'<material name="Mix" Z="6">{content}<atom value="12"/></material>'
    paths = [
        geometry(
            define=f'<variable name="i" value="{value}"/>{define}',
            materials=text,
            solids=f'{BOX}<loop for="i" from="1" to="3" step="1">'
            '<box name="b[i]" x="i" y="1" z="1"/></loop>',
            structure=leaf_and_world(ref="Mix"),
        )
        for value in (1, 2)
    ]
    assert list(changes(compare(*paths))) == ["world/placed"]


def test_the_texts_of_a_material_are_not_expressions(geometry):
    """``K`` is also the unit kelvin, and ``i`` a variable here."""
    text = MIX.format(**MIX_VALUES).replace("<element", '<element formula="{}"')
    k, i = (
        before_loop(geometry, 1, materials=text.format(formula))
        for formula in ("K", "i")
    )
    component = build_model(k).materials["Mix"].values
    assert component["fraction[0].formula"] == ("text", "K")
    assert "world/placed" in changes(compare(k, i))


def test_a_loop_in_an_external_file_has_its_own_variable(geometry):
    def write(value):
        define = f'<variable name="i" value="{value}"/>'
        spec = part("part", material("Mix", "i"), define=define)
        return with_parts(
            geometry, {"part": spec | {"solids": spec["solids"] + LATER_LOOP}}
        )

    assert list(changes(compare(write(1), write(5)))) == ["world/part"]


# --- Copy numbers and auxiliary information ------------------------------------


def numbered(geometry, number, **main):
    attributes = "" if number is None else f'copynumber="{number}"'
    return geometry(structure=leaf_and_world(attributes=attributes), **main)


def test_a_changed_copynumber_is_reported(geometry):
    report = compare(numbered(geometry, 1), numbered(geometry, 2))
    assert changes(report) == {"world/placed": {"copynumber": {"from": 1, "to": 2}}}
    assert report["complete"] is True


def test_the_same_copynumber_written_differently_is_no_difference(geometry):
    assert_same(compare(numbered(geometry, None), numbered(geometry, 0)))
    define = '<constant name="n" value="2"/>'
    assert_same(
        compare(numbered(geometry, 7), numbered(geometry, "3*n+1", define=define))
    )


def twisted_loop(geometry, attributes):
    """Two solids of a type that is not drawn, one for each step of a loop."""
    placed = "".join(place(f"p{i}", f'<volumeref ref="leaf{i}"/>') for i in (0, 1))
    return geometry(
        define='<variable name="i" value="7"/>',
        solids='<loop for="i" from="1" to="2" step="1">'
        f'<twistedtrap name="t[i]" {attributes} lunit="mm" aunit="deg"/></loop>',
        structure=volume("leaf0", solid="t_0")
        + volume("leaf1", solid="t_1")
        + f'<volume name="world">{WORLD}{placed}</volume>',
    )


@pytest.mark.parametrize("key", ["PhiTwist", "Theta", "Alph", "z"])
def test_every_solid_of_a_loop_has_its_own_values(geometry, key):
    a = twisted_loop(geometry, f'{key}="10*i"')
    values = [build_model(a).solids[name].values[key][1] for name in ("t_0", "t_1")]
    assert values[1] == pytest.approx(2 * values[0])
    # The value of the last step for all copies, and the same values in other words.
    report = compare(a, twisted_loop(geometry, f'{key}="20"'))
    assert report["summary"]["changed"] == 1
    assert_same(compare(a, twisted_loop(geometry, f'{key}="i*20/2"')))


def test_the_copynumbers_of_a_loop_follow_its_variable(geometry):
    def write(number):
        loop = (
            '<loop for="i" from="1" to="3" step="1"><physvol name="copy[i]" '
            f'copynumber="{number}"><volumeref ref="leaf"/>'
            '<position x="10*i"/></physvol></loop>'
        )
        return geometry(
            define='<variable name="i" value="1"/>',
            structure=volume("leaf") + f'<volume name="world">{WORLD}{loop}</volume>',
        )

    explicit = geometry(
        structure=volume("leaf")
        + f'<volume name="world">{WORLD}'
        + "".join(
            place(
                f"copy_{i - 1}",
                f'<volumeref ref="leaf"/><position x="{10 * i}"/>',
                f'copynumber="{i}"',
            )
            for i in (1, 2, 3)
        )
        + "</volume>"
    )
    assert_same(compare(write("i"), explicit))
    changed = changes(compare(write("i"), write("4-i")))
    assert changed == {
        "world/copy_0": {"copynumber": {"from": 1, "to": 3}},
        "world/copy_2": {"copynumber": {"from": 3, "to": 1}},
    }


def test_replicas_have_the_numbers_that_geant4_gives_them(geometry):
    slab = '<box name="shape" x="250" y="1000" z="1000"/>'
    replica = (
        '<replicavol number="4"><volumeref ref="leaf"/><replicate_along_axis>'
        '<direction x="1"/><width value="250" unit="mm"/><offset value="0" unit="mm"/>'
        "</replicate_along_axis></replicavol>"
    )
    explicit = "".join(
        place(
            f"leaf[{i}]",
            f'<volumeref ref="leaf"/><position x="{250 * i - 375}"/>',
            f'copynumber="{i}"',
        )
        for i in range(4)
    )
    a, b = (
        geometry(
            solids=slab,
            structure=volume("leaf")
            + f'<volume name="world">{WORLD}{daughters}</volume>',
        )
        for daughters in (replica, explicit)
    )
    assert_same(compare(a, b))


def test_repeated_copies_are_paired_by_place_and_not_by_number(geometry):
    def write(numbers):
        copies = "".join(
            place(
                "copy",
                f'<volumeref ref="leaf"/><position x="{10 * i}"/>',
                f'copynumber="{n}"',
            )
            for i, n in enumerate(numbers)
        )
        return geometry(
            structure=volume("leaf") + f'<volume name="world">{WORLD}{copies}</volume>'
        )

    report = compare(write([1, 2, 3]), write([1, 3, 2]))
    assert report["summary"]["ambiguous"] == 0
    assert [entry["copynumber"] for entry in report["changed"]] == [
        {"from": 2, "to": 3},
        {"from": 3, "to": 2},
    ]


def test_copynumbers_that_geant4_ignores_are_not_compared(geometry):
    """Geant4 numbers the volumes of an assembly itself."""

    def write(inside, outside):
        inner = place("in", '<volumeref ref="leaf"/>', f'copynumber="{inside}"')
        outer = place("placed", '<volumeref ref="group"/>', f'copynumber="{outside}"')
        return geometry(
            structure=volume("leaf")
            + f'<assembly name="group">{inner}</assembly>'
            + f'<volume name="world">{WORLD}{outer}</volume>'
        )

    assert_same(compare(write(1, 2), write(3, 4)))


def aux(kind, value, unit="", content=""):
    unit = f' auxunit="{unit}"' if unit else ""
    return f'<auxiliary auxtype="{kind}" auxvalue="{value}"{unit}>{content}</auxiliary>'


def with_aux(geometry, text):
    return geometry(structure=leaf_and_world(text))


def auxiliary(report):
    (entry,) = report["changed"]
    assert {k for k in entry if not k.startswith(("path", "semantic"))} == {"auxiliary"}
    assert report["complete"] is True
    return {k: (v["from"], v["to"]) for k, v in entry["auxiliary"].items()}


@pytest.mark.parametrize(
    "before, after, expected",
    [
        (
            aux("SensDet", "Tracker"),
            aux("SensDet", "Calo"),
            {"SensDet": ("Tracker", "Calo")},
        ),
        ("", aux("SensDet", "Calo"), {"SensDet": (None, "Calo")}),
        (aux("Flag", ""), "", {"Flag": ("", None)}),
        (
            aux("Cut", "1", "mm"),
            aux("Cut", "1", "cm"),
            {"Cut.unit": ("mm", "cm")},
        ),
        (
            aux("Region", "R", content=aux("gamcut", "1") + aux("ecut", "2")),
            aux("Region", "R", content=aux("ecut", "3") + aux("gamcut", "1")),
            {"Region.ecut": ("2", "3")},
        ),
        # Only the entry that changed, not those sorted after it.
        (
            aux("Id", "a") + aux("Id", "b") + aux("Id", "c"),
            aux("Id", "z") + aux("Id", "b") + aux("Id", "c"),
            {"Id": ("a", "z")},
        ),
        (
            aux("Id", "a") + aux("Id", "b"),
            aux("Id", "c") + aux("Id", "d"),
            {"Id[0]": ("a", "c"), "Id[1]": ("b", "d")},
        ),
        # Geant4 passes the text on, so another spelling of a number may matter.
        (aux("Id", "1"), aux("Id", "1.0"), {"Id": ("1", "1.0")}),
        (aux("Id", "0x1F"), aux("Id", "0x2F"), {"Id": ("0x1F", "0x2F")}),
        # The same entry twice is not the same as once.
        (aux("Id", "a") * 2, aux("Id", "a"), {"Id": ("a", None)}),
    ],
)
def test_changed_auxiliary_entries_are_reported(geometry, before, after, expected):
    assert auxiliary(
        compare(with_aux(geometry, before), with_aux(geometry, after))
    ) == (expected)


def test_the_order_of_auxiliary_entries_does_not_matter(geometry):
    inner = [aux("ecut", "1"), aux("gamcut", "2")]
    entries = [aux("SensDet", "T"), aux("Region", "R", content="".join(inner))]
    other = [aux("Region", "R", content="".join(inner[::-1])), aux("SensDet", "T")]
    assert_same(
        compare(
            with_aux(geometry, "".join(entries)), with_aux(geometry, "".join(other))
        )
    )


def test_auxiliary_entries_of_external_files_are_compared(geometry):
    def write(value):
        text = aux("SensDet", value)
        parts = {"part": part("part", "", ref="G4_Si", daughters=text)}
        return with_parts(geometry, parts)

    assert auxiliary(compare(write("T"), write("C"))) == {"SensDet": ("T", "C")}


def test_changed_user_information_of_a_file_is_not_a_proof(geometry):
    def write(cut, suffix="0x1"):
        path = geometry()
        text = aux(
            "Region", "R", content=aux("volume", f"leaf{suffix}") + aux("ecut", cut)
        )
        content = path.read_text(encoding="utf-8")
        path.write_text(
            content.replace("<setup", f"<userinfo>{text}</userinfo><setup"),
            encoding="utf-8",
        )
        return path

    assert_same(compare(write(1), write(1, "0x2")))
    report = compare(write(1), write(2))
    assert report["complete"] is False
    (reason,) = report["incompleteReasons"]
    assert "<userinfo>" in reason and "Region.ecut" in reason
    assert compare(geometry(), write(1))["complete"] is False
