"""Changes that ``--diff`` once missed while its report said ``complete`` (#195).

What a file means was checked with Geant4 11.4's reader: which definition it uses
when files share a name, which solid attributes have a unit, and how it numbers
copies.
"""

import json
import re
from pathlib import Path

import pytest

import gdml_inspector
from gdml_inspector import diff
from gdml_inspector.semantic import build_model

BOX = '<box name="shape" x="2" y="4" z="6" lunit="mm"/>'
WORLD = '<materialref ref="Galactic"/><solidref ref="world_box"/>'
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
