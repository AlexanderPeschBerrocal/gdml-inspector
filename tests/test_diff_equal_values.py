"""``--diff`` finds no difference between two ways to write the same values (#214).

Each equal pair was read with Geant4 11.4.0, which makes the same solid or material of
both. Next to each pair is a real change, which must still be found.
"""

import pytest

from gdml_inspector import diff
from gdml_inspector.semantic import build_model

BOXES = """<box name="shape" x="2" y="4" z="6" lunit="mm"/>
<box name="wide" x="8" y="4" z="6" lunit="mm"/>"""
NONE = {"added": 0, "removed": 0, "changed": 0, "ambiguous": 0, "uncomparable": 0}


def volume(name, daughters="", *, solid="shape", ref="G4_Si"):
    return (
        f'<volume name="{name}"><materialref ref="{ref}"/><solidref ref="{solid}"/>'
        f"{daughters}</volume>"
    )


@pytest.fixture
def geometry(write_gdml):
    """One placement, world/p, of a volume with this solid and material."""

    def write(solid="shape", *, ref="G4_Si", solids="", define="", materials=""):
        placed = '<physvol name="p"><volumeref ref="leaf"/></physvol>'
        return write_gdml(
            define=define,
            materials=materials,
            solids=BOXES + solids,
            structure=volume("leaf", solid=solid, ref=ref)
            + volume("world", placed, solid="world_box"),
        )

    return write


def report(path_a, path_b):
    return diff.build_report(build_model(path_a), build_model(path_b))


def assert_equal(path_a, path_b):
    for pair in (path_a, path_b), (path_b, path_a):
        result = report(*pair)
        assert {key: result["summary"][key] for key in NONE} == NONE
        assert result["complete"] is True


def changed(path_a, path_b):
    """The raw paths and what changed, the same in both directions."""
    found = []
    for pair in (path_a, path_b), (path_b, path_a):
        result = report(*pair)
        entries = result["changed"]
        others = {key: n for key, n in result["summary"].items() if key in NONE}
        assert entries and others == NONE | {"changed": len(entries)}
        skip = {"pathA", "pathB", "semanticPath"}
        found.append(
            {(e["pathA"], e["pathB"], *sorted(set(e) - skip)) for e in entries}
        )
    assert found[0] == {(a, b, *rest) for b, a, *rest in found[1]}
    return found[0]


# --- Defaults (#214) -----------------------------------------------------------

UNITS = 'lunit="mm" aunit="deg"'
ZPLANES = '<zplane rmin="1" rmax="3" z="0"/><zplane rmin="1" rmax="4" z="5"/>'
RZPOINTS = '<rzpoint r="1" z="0"/><rzpoint r="3" z="0"/><rzpoint r="2" z="5"/>'
TRAP = 'z="9" y1="3" x1="4" x2="4" y2="3" x3="4" x4="4"'
# The attributes that can be left out, their default and the solid.
DEFAULTS = {
    "tube": ("rmin startphi", 0, '<tube rmax="5" z="9" deltaphi="90" {}/>'),
    "cutTube": (
        "rmin startphi",
        0,
        '<cutTube rmax="5" z="9" deltaphi="90" lowX="0" lowY="0" lowZ="-1" highX="0" '
        'highY="0" highZ="1" {}/>',
    ),
    "cone": (
        "rmin1 rmin2 startphi",
        0,
        '<cone rmax1="5" rmax2="4" z="9" deltaphi="90" {}/>',
    ),
    "sphere": (
        "rmin startphi starttheta",
        0,
        '<sphere rmax="5" deltaphi="90" deltatheta="70" {}/>',
    ),
    "torus": ("rmin startphi", 0, '<torus rmax="5" rtor="20" deltaphi="90" {}/>'),
    "polycone": ("startphi", 0, f'<polycone deltaphi="90" {{}}>{ZPLANES}</polycone>'),
    "genericPolycone": (
        "startphi",
        0,
        f'<genericPolycone deltaphi="90" {{}}>{RZPOINTS}</genericPolycone>',
    ),
    "polyhedra": (
        "startphi",
        0,
        f'<polyhedra numsides="5" deltaphi="90" {{}}>{ZPLANES}</polyhedra>',
    ),
    "genericPolyhedra": (
        "startphi",
        0,
        f'<genericPolyhedra numsides="5" deltaphi="90" {{}}>{RZPOINTS}</genericPolyhedra>',
    ),
    "zplane": (
        "rmin",
        0,
        '<polycone deltaphi="90" lunit="mm" aunit="deg"><zplane rmax="3" z="0" {}/>'
        '<zplane rmin="1" rmax="4" z="5"/></polycone>',
    ),
    "hype": ("rmin inst outst", 0, '<hype rmax="5" z="9" {}/>'),
    "para": ("alpha theta phi", 0, '<para x="3" y="4" z="5" {}/>'),
    "trap": ("theta phi alpha1 alpha2", 0, f"<trap {TRAP} {{}}/>"),
    "twistedtrap": ("Theta Phi Alph", 0, f'<twistedtrap PhiTwist="20" {TRAP} {{}}/>'),
    "twistedtubs": (
        "midinnerrad midouterrad negativeEndz positiveEndz nseg totphi",
        0,
        '<twistedtubs twistedangle="20" endinnerrad="2" endouterrad="5" zlen="20" '
        'phi="90" {}/>',
    ),
    "twistedtubs in the middle": (
        "endinnerrad endouterrad zlen phi",
        0,
        '<twistedtubs twistedangle="20" midinnerrad="2" midouterrad="5" '
        'negativeEndz="-10" positiveEndz="10" nseg="4" totphi="360" {}/>',
    ),
    "reflected": ("rx ry rz dx dy dz", 0, '<reflectedSolid solid="wide" {}/>'),
    "reflected scale": ("sx sy sz", 1, '<reflectedSolid solid="wide" {}/>'),
}


@pytest.mark.parametrize("kind", DEFAULTS)
def test_a_default_that_is_written_out(geometry, kind):
    names, default, text = DEFAULTS[kind]
    units = "" if kind == "zplane" else UNITS

    def write(attributes):
        solid = text.format(f"{attributes} {units}").replace(" ", ' name="s" ', 1)
        return geometry("s", solids=solid)

    plain = write("")
    assert_equal(plain, write(" ".join(f'{n}="{default}"' for n in names.split())))
    for name in names.split():
        found = changed(plain, write(f'{name}="0.5"'))
        assert found == {("world/p", "world/p", "dimensions")}


@pytest.mark.parametrize(
    "text, other",
    [
        # Missing cuts are 0 or 1000 km, depending on whether Geant4 validates the file.
        ('<ellipsoid name="s" ax="3" by="4" cz="5" {}/>', 'zcut1="0"'),
        # Without deltaphi, Geant4 cannot load the solid.
        ('<tube name="s" rmax="3" z="5" {}/>', 'deltaphi="0"'),
    ],
)
def test_other_missing_attributes_are_a_difference(geometry, text, other):
    paths = [geometry("s", solids=text.format(value)) for value in ("", other)]
    assert changed(*paths) == {("world/p", "world/p", "solidStructure")}


@pytest.mark.parametrize("kind", ["union", "subtraction", "intersection"])
def test_a_boolean_without_position(geometry, kind):
    tags = ["position", "rotation", "firstposition", "firstrotation"]

    def write(parts):
        boolean = f'<{kind} name="s"><first ref="shape"/><second ref="wide"/>'
        return geometry(
            "s",
            solids=f"{boolean}{parts}</{kind}>",
            define='<position name="zero"/>',
        )

    plain = write("")
    zeros = "".join(f'<{tag} name="{tag}" x="0" y="0"/>' for tag in tags)
    assert_equal(plain, write(zeros))
    assert_equal(plain, write('<positionref ref="zero"/>'))
    for tag in tags:
        found = changed(plain, write(f'<{tag} name="v" y="0.1"/>'))
        assert found == {("world/p", "world/p", "dimensions")}
    missing = report(plain, write('<positionref ref="nowhere"/>'))
    assert missing["summary"]["changed"] == 1 and not missing["complete"]


def test_a_multi_union_node_without_position(geometry):
    def write(parts):
        return geometry(
            "s",
            solids='<multiUnion name="s"><multiUnionNode name="a"><solid ref="shape"/>'
            f'{parts}</multiUnionNode><multiUnionNode name="b"><solid ref="wide"/>'
            '<position name="w" z="5"/></multiUnionNode></multiUnion>',
        )

    zeros = '<position name="v" x="0"/><rotation name="r" z="0"/>'
    assert_equal(write(""), write(zeros))
    found = changed(write(""), write('<position name="v" x="0.1"/>'))
    assert found == {("world/p", "world/p", "dimensions")}


# --- Materials (#214) ----------------------------------------------------------


@pytest.fixture
def material(geometry):
    def write(content, define=""):
        text = (
            f'<material name="Mix" Z="6">{content}<D value="2"/><atom value="12"/>'
            "</material>"
        )
        return geometry(
            ref="Mix",
            materials=text,
            define=define,
        )

    return write


def material_changes(path_a, path_b):
    assert changed(path_a, path_b) == {("world/p", "world/p", "material")}
    (entry,) = report(path_a, path_b)["changed"]
    return entry["material"]["properties"]


@pytest.mark.parametrize(
    "first, second, other",
    [
        (
            '<P unit="pascal" value="100000"/>',
            '<P unit="bar" value="1"/>',
            '<P unit="atmosphere" value="1"/>',
        ),
        (
            '<P value="202650"/>',
            '<P unit="atm" value="2"/>',
            '<P unit="Pa" value="2"/>',
        ),
        ('<T value="300"/>', '<T unit="kelvin" value="300"/>', '<T value="300.1"/>'),
        (
            '<MEE unit="eV" value="78"/>',
            '<MEE unit="keV" value="0.078"/>',
            '<MEE unit="keV" value="78"/>',
        ),
        ('<MEE value="78"/>', '<MEE unit="eV" value="78"/>', ""),
        # What Geant4 takes if there is none.
        ("", '<T value="293.15"/>', '<T value="273.15"/>'),
        ("", '<P unit="atmosphere" value="1"/>', '<P unit="bar" value="1"/>'),
    ],
)
def test_quantities_of_a_material_in_other_units(material, first, second, other):
    assert_equal(material(first), material(second))
    assert len(material_changes(material(first), material(other))) == 1


def test_changed_quantities_have_the_unit_in_the_report(material):
    a = material('<T value="300"/><P unit="bar" value="1"/><MEE unit="keV" value="1"/>')
    found = material_changes(a, material('<MEE unit="keV" value="2"/>'))
    assert found == {
        "T": {"from": 300, "to": 293.15, "unit": "K"},
        "P": {"from": pytest.approx(1e5), "to": 101325, "unit": "pascal"},
        "MEE": {"from": pytest.approx(1e3), "to": pytest.approx(2e3), "unit": "eV"},
    }


@pytest.mark.parametrize(
    "tag, value, unit, plain",
    [("T", 300, "K", 300), ("P", 2, "bar", 200000), ("MEE", 0.078, "keV", 78)],
)
def test_quantities_given_by_name(material, tag, value, unit, plain):
    define = f'<quantity name="q" type="x" value="{value}" unit="{unit}"/>'
    named = material(f'<{tag}ref ref="q"/>', define)
    assert_equal(named, material(f'<{tag} value="{plain}"/>'))
    assert set(material_changes(named, material(f'<{tag} value="{plain + 1}"/>'))) == {
        tag
    }


def table(material, values, columns=2):
    return material(
        '<property name="RINDEX" ref="m"/>',
        f'<matrix name="m" coldim="{columns}" values="{values}"/>',
    )


def test_the_rows_of_a_property_table_are_sorted(material):
    a = table(material, "1 1.3 2 1.4 3 1.5")
    assert_equal(a, table(material, "3 1.5 1 1.3 2 1.4"))
    # The same numbers in other rows.
    found = material_changes(a, table(material, "3 1.3 2 1.4 1 1.5"))
    assert found["property[RINDEX]"]["changedValues"] == 2
    # One column is a constant, which is the first value.
    found = material_changes(
        table(material, "1.3 1.4", 1), table(material, "1.4 1.3", 1)
    )
    assert found["property[RINDEX]"]["changedValues"] == 2


def test_rows_with_the_same_energy_keep_their_order(material):
    """Geant4 puts a later one before the others: 1:1.3 2:1.6 2:1.4 for the first."""
    a = table(material, "1 1.3 2 1.4 2 1.6")
    assert_equal(a, table(material, "2 1.4 1 1.3 2 1.6"))
    found = material_changes(a, table(material, "1 1.3 2 1.6 2 1.4"))
    assert found["property[RINDEX]"]["firstChanges"] == [
        {"row": 2, "column": 2, "from": 1.6, "to": 1.4},
        {"row": 3, "column": 2, "from": 1.4, "to": 1.6},
    ]


def test_a_matrix_in_an_expression_is_not_sorted(geometry):
    def write(values):
        matrix = f'<matrix name="m" coldim="2" values="{values}"/>'
        return geometry(
            "s",
            define=matrix,
            solids='<box name="s" x="m[1,2]" y="4" z="6" lunit="mm"/>',
        )

    found = changed(write("1 2 3 4"), write("3 4 1 2"))
    assert found == {("world/p", "world/p", "dimensions")}
