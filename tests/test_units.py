"""Explicit supported units, checked against physical conversion factors."""

import math
import xml.etree.ElementTree as ET

import pytest

from gdml_inspector import cli, geometry
from gdml_inspector.diff import build_report
from gdml_inspector.semantic import build_model

from .helpers import bounds, lazy_builder, scene_builder, vertices


@pytest.mark.parametrize(
    ("unit", "factor"),
    [
        ("mm", 1),
        ("millimeter", 1),
        ("cm", 10),
        ("m", 1000),
        ("um", 0.001),
        ("nm", 1e-6),
    ],
)
@pytest.mark.parametrize("attribute", ["lunit", "unit"])
def test_length_conversion_to_millimetres(unit, factor, attribute):
    assert geometry.length({"x": "2.5", attribute: unit}, "x") == pytest.approx(
        2.5 * factor
    )


@pytest.mark.parametrize(
    ("unit", "value"),
    [("deg", 90), ("degree", 90), ("rad", math.pi / 2), ("radian", math.pi / 2)],
)
def test_explicit_angle_conversion_to_radians(unit, value):
    assert geometry.angle({"phi": str(value), "aunit": unit}, "phi") == pytest.approx(
        math.pi / 2
    )


def test_unitless_lengths_are_millimetres():
    assert geometry.length({"x": "2.5"}, "x") == 2.5


def test_unitless_angles_are_radians():
    assert geometry.angle({"deltaphi": str(math.pi / 2)}, "deltaphi") == pytest.approx(
        math.pi / 2
    )


def test_missing_angle_attribute_uses_its_degree_default():
    assert geometry.angle({}, "deltaphi", default_deg=360) == pytest.approx(2 * math.pi)


@pytest.mark.parametrize(
    ("expression", "constants", "expected"),
    [
        ("5", {}, 5.0),
        ("2*pi", {"pi": math.pi}, 2 * math.pi),
        ("halfpi + 1", {"halfpi": math.pi / 2}, math.pi / 2 + 1),
        ("sqrt(4) + sin(0)", {}, 2.0),
        ("2^3", {}, 8.0),
        ("-3 + 1", {}, -2.0),
        ("(1 + 2) * 3", {}, 9.0),
    ],
)
def test_expression_evaluates_supported_syntax(expression, constants, expected):
    assert geometry.evaluate_expression(expression, constants) == pytest.approx(
        expected
    )


@pytest.mark.parametrize(
    "expression",
    [
        "unknown_name",
        "1 + unknown_name",
        "__import__('os')",
        "'a string'",
        "[1, 2]",
        "1 if True else 2",
        "os.system('echo hi')",
        "(lambda: 1)()",
        "not a valid expression at all (",
    ],
)
def test_expression_rejects_unsupported_or_unsafe_syntax(expression):
    assert geometry.evaluate_expression(expression, {}) is None


@pytest.mark.parametrize(
    ("unit", "coordinates"),
    [("mm", (10, -20, 30)), ("cm", (1, -2, 3)), ("m", (0.01, -0.02, 0.03))],
)
def test_position_coordinates_use_their_declared_unit(unit, coordinates):
    x, y, z = coordinates
    element = ET.fromstring(f'<position x="{x}" y="{y}" z="{z}" unit="{unit}"/>')
    assert geometry.parse_vec(element, geometry.LEN_UNITS) == pytest.approx(
        (10, -20, 30)
    )


def test_box_dimensions_are_full_lengths_not_half_lengths():
    triangles = geometry.mesh_box({"x": "2", "y": "4", "z": "6", "lunit": "cm"})
    assert bounds(vertices(triangles)) == pytest.approx([-10, -20, -30, 10, 20, 30])


@pytest.mark.parametrize("mode", ["standalone", "lazy"])
def test_mixed_solid_and_placement_units_have_millimetre_world_bounds(
    single_volume, mode
):
    path = single_volume(
        '<box name="shape" x="2" y="4" z="6" lunit="cm"/>',
        placement='<position x="0.1" y="0.2" z="0.3" unit="m"/>',
    )
    # Centre (100,200,300) mm and half-lengths (10,20,30) mm.
    expected = [90, 180, 270, 110, 220, 330]
    if mode == "standalone":
        assert scene_builder(path).build()["meta"]["bbox"] == pytest.approx(expected)
    else:
        builder = lazy_builder(path)
        builder.build_chunks()
        assert builder.global_bbox_min + builder.global_bbox_max == pytest.approx(
            expected
        )


SWEEP = 'startphi="0" deltaphi="360" aunit="deg"'
CORNER = 2 / math.sqrt(3)  # of a hexagon whose sides are 1 mm from the axis
# Solids with a unit on some of their parts, and the bounds in mm that Geant4 11.4.0
# gives them, whatever that unit is.
PARTS = {
    "polycone": (
        f"""<polycone name="shape" {SWEEP} OWN>
  <zplane rmin="0" rmax="1" z="0" PART/><zplane rmin="0" rmax="1" z="5"/>
</polycone>""",
        ["zplane"],
        [-1, -1, 0, 1, 1, 5],
    ),
    "polyhedra": (
        f"""<polyhedra name="shape" numsides="6" {SWEEP} OWN>
  <zplane rmin="0" rmax="1" z="0" PART/><zplane rmin="0" rmax="1" z="5"/>
</polyhedra>""",
        ["zplane"],
        [-CORNER, -1, 0, CORNER, 1, 5],
    ),
    "xtru": (
        """<xtru name="shape" OWN>
  <twoDimVertex x="0" y="0" PART/><twoDimVertex x="1" y="0" PART/>
  <twoDimVertex x="1" y="1"/>
  <section zOrder="0" zPosition="0" xOffset="0" yOffset="0" scalingFactor="1"/>
  <section zOrder="1" zPosition="3" xOffset="1" yOffset="0" scalingFactor="1" PART/>
</xtru>""",
        ["section", "twoDimVertex"],
        [0, 0, 0, 2, 1, 3],
    ),
}


def solid_with_parts(kind, own, part):
    return PARTS[kind][0].replace("OWN", own).replace("PART", part)


@pytest.mark.parametrize("part", ['lunit="cm"', 'unit="cm"', 'lunit="nonsense"'])
@pytest.mark.parametrize(
    ("own", "factor", "used"),
    # Geant4 does not read a "unit" of a solid.
    [("", 1, "mm"), ('lunit="um"', 1e-3, "um"), ('unit="m"', 1, "mm")],
)
@pytest.mark.parametrize("kind", PARTS)
def test_a_unit_on_a_part_of_a_solid_is_ignored(
    single_volume, kind, own, factor, used, part
):
    _, tags, expected = PARTS[kind]
    path = single_volume(solid_with_parts(kind, own, part))
    meta = scene_builder(path, quality="high").build()["meta"]
    assert meta["bbox"] == pytest.approx([v * factor for v in expected])
    found = {d["construct"]: d for d in meta["diagnostics"]}
    assert sorted(found) == tags
    attribute, unit, _ = part.replace("=", "").split('"')
    for tag, diagnostic in found.items():
        assert (diagnostic["code"], diagnostic["severity"]) == (
            "ignored-unit",
            "warning",
        )
        assert diagnostic["message"] == (
            f"Geant4 ignores {attribute}={unit!r} on a <{tag}>; using the unit of the "
            f"solid 'shape', {used!r}. Write the values in that unit and remove the "
            "attribute."
        )


@pytest.mark.parametrize(
    ("own", "part"), [("", 'lunit="mm"'), ('lunit="cm"', 'lunit="centimeter"')]
)
@pytest.mark.parametrize("kind", PARTS)
def test_the_unit_of_the_solid_on_a_part_is_not_reported(
    single_volume, kind, own, part
):
    path = single_volume(solid_with_parts(kind, own, part))
    assert scene_builder(path).build()["meta"]["diagnostics"] == []


@pytest.mark.parametrize("kind", ["genericPolycone", "genericPolyhedra"])
def test_a_unit_on_an_rzpoint_is_reported(single_volume, kind):
    points = "".join(
        f'<rzpoint r="{r}" z="{z}" lunit="cm"/>'
        for r, z in ((0, 0), (1, 0), (1, 5), (0, 5))
    )
    path = single_volume(f'<{kind} name="shape" numsides="6" {SWEEP}>{points}</{kind}>')
    found = {
        (d["code"], d["construct"], d["count"])
        for d in scene_builder(path).build()["meta"]["diagnostics"]
    }
    assert found == {
        ("ignored-unit", "rzpoint", 4),
        ("unsupported-solid-type", kind, 1),
    }


@pytest.mark.parametrize("kind", PARTS)
def test_a_unit_of_the_solid_does_not_change_its_parts(single_volume, kind):
    plain = build_model(single_volume(solid_with_parts(kind, "", "")))
    path = single_volume(solid_with_parts(kind, 'unit="cm"', 'lunit="mm"'))
    scene = scene_builder(path, quality="high").build()["meta"]
    assert scene["bbox"] == pytest.approx(PARTS[kind][2])
    assert scene["diagnostics"] == []
    report = build_report(plain, build_model(path), 1e-6)
    assert (report["summary"]["changed"], report["complete"]) == (0, True)


def test_solids_are_checked_in_the_unit_that_geant4_uses(single_volume):
    # Geant4 loads the first file, but not the second one.
    planes = (
        '<polycone name="shape" startphi="0" deltaphi="360" aunit="deg">'
        '<zplane rmin="{}" rmax="2" z="0" lunit="{}"/><zplane rmin="1" rmax="2" z="5"/>'
        "</polycone>"
    )
    meta = scene_builder(single_volume(planes.format(1, "cm"))).build()["meta"]
    assert [d["code"] for d in meta["diagnostics"]] == ["ignored-unit"]
    meta = scene_builder(single_volume(planes.format(3, "um"))).build()["meta"]
    (invalid,) = [d for d in meta["diagnostics"] if d["code"] == "invalid-solid"]
    assert "rmin (3 mm) is larger than rmax (2 mm) in zplane 1" in invalid["message"]


def test_an_ignored_unit_fails_only_with_fail_on_warning(single_volume, tmp_path):
    path = single_volume(solid_with_parts("polycone", "", 'lunit="cm"'))
    options = [str(path), "--out", str(tmp_path / "out.html"), "--strict"]
    assert cli.main(options) == 0
    assert cli.main([*options, "--fail-on", "warning"]) == geometry.STRICT_EXIT_CODE
