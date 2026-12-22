"""Repeated names resolve to the definition Geant4's GDML reader uses.

The expected choices were checked with Geant4 11.4: the first solid, volume,
assembly and material, but the last position, rotation and scale.
"""

import pytest

from gdml_inspector.api import Geometry
from gdml_inspector.diff import build_report
from gdml_inspector.semantic import build_model

from .helpers import scene_builder

LEAF = '<volume name="leaf"><materialref ref="{}"/><solidref ref="{}"/></volume>'
WORLD = """<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="pv"><volumeref ref="{}"/>{}</physvol></volume>"""
SMALL = '<box name="shape" x="2" y="2" z="2" lunit="mm"/>'
LARGE = '<box name="{}" x="20" y="20" z="20" lunit="mm"/>'


def size(path):
    bounds = scene_builder(path).build()["meta"]["bbox"]
    return bounds[3] - bounds[0]


def load(path):
    geometry = Geometry.load(path, backend="python")
    (placement,) = geometry.placements
    (diagnostic,) = geometry.diagnostics
    assert diagnostic.code == "duplicate-definition"
    return placement, diagnostic.message


def test_first_solid_is_used(single_volume):
    path = single_volume(SMALL + LARGE.format("shape"))
    assert size(path) == 2
    assert load(path)[1].endswith("solid definition: shape (using the first)")


def test_boolean_uses_the_first_operand(single_volume):
    path = single_volume(
        SMALL.replace("shape", "part")
        + LARGE.format("part")
        + '<union name="shape"><first ref="part"/><second ref="part"/></union>'
    )
    assert size(path) == 2


def test_first_volume_is_used_with_its_daughters(write_gdml):
    first = LEAF.format("G4_Si", "shape")
    second = LEAF.format("G4_Fe", "large").replace(
        "</volume>", '<physvol name="x"><volumeref ref="other"/></physvol></volume>'
    )
    path = write_gdml(
        solids=SMALL + LARGE.format("large"),
        structure=LEAF.format("G4_Fe", "large").replace("leaf", "other")
        + first
        + second
        + WORLD.format("leaf", ""),
    )
    placement, message = load(path)
    assert (placement.path, placement.solid) == ("world/pv", "shape")
    assert placement.material == "G4_Si"
    assert message.endswith("volume definition: leaf (using the first)")


def test_first_assembly_is_used(write_gdml):
    group = (
        '<assembly name="group"><physvol name="{0}"><volumeref ref="leaf"/>'
        '<position name="{0}_p" x="{1}" unit="mm"/></physvol></assembly>'
    )
    path = write_gdml(
        solids=SMALL,
        structure=LEAF.format("G4_Si", "shape")
        + group.format("a", 1)
        + group.format("b", 2)
        + WORLD.format("group", ""),
    )
    placement, message = load(path)
    assert placement.path == "world/pv/a"
    assert placement.matrix[0][3] == 1
    assert message.endswith("assembly definition: group (using the first)")


@pytest.mark.parametrize(
    ("tag", "first", "last", "element", "expected"),
    [
        ("position", 'x="1" unit="mm"', 'x="2" unit="mm"', (0, 3), 2),
        ("rotation", 'z="0" unit="deg"', 'z="180" unit="deg"', (0, 0), -1),
        ("scale", 'x="1" y="1" z="-1"', 'x="1" y="1" z="1"', (2, 2), 1),
    ],
)
def test_last_transform_is_used(single_volume, tag, first, last, element, expected):
    path = single_volume(
        define=f'<{tag} name="t" {first}/><{tag} name="t" {last}/>',
        placement=f'<{tag}ref ref="t"/>',
    )
    placement, message = load(path)
    row, column = element
    assert placement.matrix[row][column] == pytest.approx(expected)
    assert message.endswith(f"{tag} definition: t (using the last)")


@pytest.mark.parametrize(
    "definition",
    [
        '<constant name="c" value="{}"/>',
        '<variable name="c" value="{}"/>',
        '<expression name="c">{}</expression>',
        '<quantity name="c" type="length" value="{}" unit="mm"/>',
    ],
)
def test_redefined_values_say_that_geant4_rejects_the_file(single_volume, definition):
    path = single_volume(
        define=definition.format(1) + definition.format(2),
        placement='<position name="p" x="c" unit="mm"/>',
    )
    placement, message = load(path)
    assert placement.matrix[0][3] == 2
    assert message.endswith("c (using the last; Geant4 rejects the file)")


@pytest.mark.parametrize("kind", ["material", "element", "isotope"])
def test_diff_compares_the_first_material(tmp_path, kind):
    parts = {
        "isotope": '<isotope name="I" N="10" Z="5"><atom value="{}"/></isotope>',
        "element": '<element name="E"><fraction n="{}" ref="I"/></element>',
        "material": '<material name="M"><D value="{}"/><fraction n="1" ref="E"/></material>',
    }

    def write(name, repeat):
        materials = "".join(
            text.format(1) + (text.format(7) if tag == repeat else "")
            for tag, text in parts.items()
        )
        path = tmp_path / name
        path.write_text(
            f"""<gdml><define/><materials>{materials}</materials>
<solids>{SMALL}</solids>
<structure>{LEAF.format("M", "shape")}</structure>
<setup name="Default" version="1.0"><world ref="leaf"/></setup></gdml>"""
        )
        return path

    single, repeated = write("a.gdml", None), write("b.gdml", kind)
    summary = build_report(build_model(single), build_model(repeated), 1e-6)["summary"]
    assert (summary["changed"], summary["unchanged"]) == (0, 1)
