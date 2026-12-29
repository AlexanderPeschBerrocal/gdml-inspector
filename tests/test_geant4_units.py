"""Units and expressions mean what they mean in Geant4 (values: Geant4 11.4)."""

import math

import pytest

from gdml_inspector import units
from gdml_inspector.diff import build_model, build_report
from gdml_inspector.geometry import evaluate_expression

from .geant4_units import EXPRESSION_NAMES, UNITS_TABLE
from .helpers import scene_builder


def named(table):
    return {name: value for name, value in table.items() if name}


def test_predefined_names_match_the_evaluator():
    assert units.PREDEFINED == pytest.approx(EXPRESSION_NAMES, rel=1e-9)


def test_unit_attributes_match_the_units_table():
    everything = {n: v for table in UNITS_TABLE.values() for n, v in table.items()}
    assert named(units.LEN_UNITS) == pytest.approx(UNITS_TABLE["Length"], rel=1e-9)
    assert named(units.ANGLE_UNITS) == pytest.approx(UNITS_TABLE["Angle"], rel=1e-9)
    assert named(units.QUANTITY_UNITS) == pytest.approx(everything, rel=1e-9)


def test_lengths_and_angles_are_exactly_those_of_geant4():
    # Checks of solids that compare without a tolerance need the last digit.
    lengths, angles = UNITS_TABLE["Length"], UNITS_TABLE["Angle"]
    assert named(units.LEN_UNITS) == lengths
    assert named(units.ANGLE_UNITS) == angles
    names = {n for row in units._LENGTHS + units._ANGLES for n in row[0].split()}
    assert {n: units.PREDEFINED[n] for n in names} == {
        n: EXPRESSION_NAMES[n] for n in names
    }


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("2*cm", 20),
        ("1.45864*eV", 1.45864e-6),
        ("90*deg", math.pi / 2),
        ("e", math.e),
        ("min(1, 2)", 1),
        ("max(1, 2)", 2),
        ("sinh(1)", 1.1752011936438014),
        ("cosh(1)", 1.5430806348152437),
        ("tanh(1)", 0.76159415595576485),
        ("log10(100)", 2),
        # Geant4 rejects these.
        ("min(1, 2, 3)", None),
        ("max(1)", None),
        ("log(8, 2)", None),
        ("2 cm", None),
    ],
)
def test_expressions(expression, expected):
    value = evaluate_expression(expression, {})
    assert value is None if expected is None else value == pytest.approx(expected)


def test_solids_positions_and_matrices_use_them(single_volume):
    path = single_volume(
        '<tube name="shape" rmax="2*cm" z="max(3, 4)" deltaphi="1000" aunit="mrad"/>',
        define='<matrix name="RINDEX" coldim="2" values="1.45*eV 1.2 2.2*eV 1.3"/>'
        '<quantity name="energy" value="3" unit="MeV"/>'
        '<quantity name="density" type="density" value="1" unit="g/cm3"/>',
        placement='<position x="1e-6" unit="km"/>',
    )
    scene = scene_builder(path).build()
    assert scene["meta"]["diagnostics"] == []
    # A 1 rad wedge of radius 20 mm along x, moved by 1 mm.
    expected = [1, 0, -2, 21, 20 * math.sin(1), 2]
    assert scene["meta"]["bbox"] == pytest.approx(expected, abs=1e-6)


def test_unknown_units_are_still_errors(single_volume):
    # Geant4 knows "micron" in expressions only.
    path = single_volume('<box name="shape" x="1" y="1" z="1" lunit="micron"/>')
    codes = {d["code"] for d in scene_builder(path).build()["meta"]["diagnostics"]}
    assert codes == {"unknown-unit"}


@pytest.mark.parametrize("name", ["m", "e", "pi"])
def test_redefining_a_predefined_name_warns_and_uses_the_files_value(
    single_volume, name
):
    path = single_volume(
        '<box name="shape" x="NAME" y="2" z="2" lunit="mm"/>'.replace("NAME", name),
        define=f'<constant name="{name}" value="4"/>',
    )
    meta = scene_builder(path).build()["meta"]
    assert meta["bbox"] == pytest.approx([-2, -1, -1, 2, 1, 1])
    (diagnostic,) = meta["diagnostics"]
    assert diagnostic["code"] == "duplicate-definition"
    assert "Geant4 rejects the file" in diagnostic["message"]


def test_diff_does_not_read_chemical_symbols_as_units(tmp_path):
    def write(name, formula):
        path = tmp_path / name
        path.write_text(
            f"""<gdml><define/><materials>
<element name="E" formula="{formula}" Z="19"><atom value="39"/></element>
<material name="M"><D value="1"/><fraction n="1" ref="E"/></material></materials>
<solids><box name="shape" x="1" y="1" z="1"/></solids>
<structure><volume name="world"><materialref ref="M"/><solidref ref="shape"/></volume>
</structure><setup name="Default" version="1.0"><world ref="world"/></setup></gdml>""",
            encoding="utf-8",
        )
        return build_model(path)

    # Kelvin and mole are both 1 in Geant4's units.
    report = build_report(write("a.gdml", "K"), write("b.gdml", "mol"), 1e-6)
    assert report["summary"]["changed"] == 1
