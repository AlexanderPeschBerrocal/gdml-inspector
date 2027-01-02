"""Expressions are accepted, rejected and calculated as in Geant4.

The values were printed by Geant4 11.4.0 (G4GDMLEvaluator), with the constants and
matrices below. None stands for an expression that it cannot evaluate.
"""

import pytest

from gdml_inspector import cli
from gdml_inspector.diff import build_model, build_report
from gdml_inspector.geometry import evaluate_expression, plain_number

from .helpers import api_geometry, gltf_document, lazy_builder, scene_builder

CONSTANTS = {"lambda": 3, "a": 2, "sin": 7, "x_0": 11, "_u": 9, "m_": 100, "é": 1}
MATRICES = {
    "M": (2, [1, 2, 3, 4, 5, 6]),
    "R": (3, [7, 8, 9]),
    "C": (1, [10, 20]),
}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # Spaces and numbers
        ("", 0),
        (" ", None),
        (" 20", 20),
        ("\t2 *\n3 ", 6),
        ("010*2", 20),
        ("1_0", None),
        (".5", 0.5),
        ("5.", 5),
        (".", None),
        ("1e", None),
        ("1.2.3", None),
        ("0e5", 0),
        ("0x1F", 31),
        ("0x1.8p2", 6),
        ("0x", None),
        ("1e400", None),
        ("1e-400", None),
        ("inf", None),
        ("nan", None),
        ("\u0661", None),
        # Names
        ("lambda*2", 6),
        ("_u", None),
        ("é", None),
        ("2cm", None),
        ("sin", 7),
        # Order of the operators
        ("2^3^2", 64),
        ("2**3**2", 64),
        ("-2^2", -4),
        ("2^-2^2", 0.0625),
        ("2-3-4", -5),
        ("12/2*3", 18),
        ("2*-3+--1", -5),
        ("1+2>2*1==1", 1),
        ("0&&0||1", 1),
        ("1||1&&0", 1),
        ("3!=3", 0),
        ("1<2<=0", 0),
        ("(3>2)*5", 5),
        ("(1&&1)*4", 4),
        ("1||1/0", None),
        ("3> =2", None),
        ("7%4", None),
        ("7//4", None),
        ("!1", None),
        ("1&1", None),
        ("2(3)", None),
        ("(2", None),
        ("2)", None),
        ("()", None),
        ("2+", None),
        # Functions
        ("sin (0)", 0),
        ("min((1+2)*2,pow(2,3))", 6),
        ("min(1,)", None),
        ("min((1,2),3)", None),
        ("sin()", None),
        ("foo(1)", None),
        ("(1,2)", None),
        ("sqrt(-1)", None),
        ("(-8)^(1/3)", None),
        ("0^-1", None),
        ("exp(1000)", None),
        ("exp(-1000)", None),
        ("1/(1e200*1e200)", 0),
        # Matrices
        ("M[2,1]", 3),
        ("M[ 3 , a ]", 6),
        ("M[a-1,1]*2", 2),
        ("M_2_1", 6),
        ("M[1][2]", 2),
        ("M[4,1]", None),
        ("M[1,3]", None),
        ("M[0,1]", None),
        ("M[1.5,1]", None),
        ("M[2]", None),
        ("M_00_1", None),
        ("M [1,1]", None),
        ("M[M[1,1],1]", None),
        ("M[1,1", None),
        ("R[2]", 8),
        ("R[1,2]", None),
        ("C[2]", 20),
        ("C[2,1]", None),
        ("x[1]", 11),
        ("m[0]", 99),
    ],
)
def test_expressions_mean_what_they_mean_in_geant4(text, expected):
    assert evaluate_expression(text, CONSTANTS, MATRICES) == expected
    assert plain_number(text) in (None, expected)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("-" * 200_000 + "5", 5),
        ("(" * 200_000 + "5" + ")" * 200_000, 5),
        ("abs(" * 200_000 + "5" + ")" * 200_000, 5),
        ("(" * 200_000, None),
        ("5" + " " * 200_000 + "+" + " " * 200_000 + "1" + " " * 200_000, 6),
        ("M_" + "9" * 200_000, None),
        ("M[" + "9" * 200_000 + ",1]", None),
        ("9" * 200_000, None),
    ],
    ids=["signs", "parentheses", "calls", "open", "spaces", "name", "index", "digits"],
)
def test_long_expressions_neither_crash_nor_take_long(text, expected):
    assert evaluate_expression(text, CONSTANTS, MATRICES) == expected


def test_a_result_that_is_not_finite_cannot_be_used():
    # Geant4 goes on with infinity.
    assert evaluate_expression("1e200*1e200", {}) is None


def test_integers_can_be_constants_and_matrix_values():
    # An int has no is_integer() before Python 3.12.
    matrices = {"M": (2, [1, 2, 3, 4, 5, 6]), "C": (1, [2, 1])}
    for text, expected in ("M[ 3 , a ]", 6), ("a", 2), ("M[3,2]", 6), ("C[1]", 2):
        value = evaluate_expression(text, {"a": 2}, matrices)
        assert (value, type(value)) == (expected, float)


@pytest.mark.parametrize("text", [" ", "\n  \n", "\n a*2 \n", ""])
def test_an_expression_with_only_spaces_is_an_error(single_volume, text):
    # Geant4 rejects spaces, but takes an empty text as 0.
    path = single_volume(
        '<box name="shape" x="q+4" y="4" z="6"/>',
        define=f'<constant name="a" value="2"/><expression name="q">{text}</expression>',
    )
    meta = scene_builder(path).build()["meta"]
    if text and not text.strip():
        found = {(d["code"], d["identifier"]) for d in meta["diagnostics"]}
        assert ("unevaluable-expression", "q") in found
        assert ("invalid-solid", "shape") in found
        assert meta["objects"] == 0
    else:
        assert meta["diagnostics"] == []
        size = 8 if text else 4
        assert meta["bbox"][3] == pytest.approx(size / 2)


@pytest.mark.parametrize(
    ("x", "size"),
    [
        (" 20", 20),
        ("010*2", 20),
        ("lambda*2", 6),
        ("(3&gt;2)*5", 5),
        ("(1&amp;&amp;1)*4", 4),
        ("2^3^2", 64),
        ("sizes[2]", 5),
    ],
)
def test_solids_use_them(single_volume, x, size):
    path = single_volume(
        f'<box name="shape" x="{x}" y="4" z="6"/>',
        define='<constant name="lambda" value="3"/>'
        '<matrix name="sizes" coldim="2" values="1 5"/>',
    )
    meta = scene_builder(path).build()["meta"]
    assert meta["diagnostics"] == []
    assert meta["bbox"] == pytest.approx([-size / 2, -2, -3, size / 2, 2, 3])


# --- Solids with a number that cannot be evaluated ---

BOX = '<box name="part" x="5" y="5" z="5"/>'
UNION = '<union name="shape"><first ref="part"/><second ref="part"/>{}</union>'
POINTS = """<position name="v0" x="0" y="0" z="0"/><position name="v1" x="1"/>
<position name="v2" y="1"/><position name="v3" z="nope"/>
<rotation name="turn" x="nope"/><scale name="half" x="1_0" y="1" z="1"/>"""
FACETS = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
TESSELLATED = "".join(
    f'<triangular vertex1="v{a}" vertex2="v{b}" vertex3="v{c}"/>' for a, b, c in FACETS
)
BROKEN = {
    "flat": '<box name="shape" x="nope" y="4" z="6"/>',
    "python number": '<box name="shape" x="1_0" y="4" z="6"/>',
    # Without the number, these would still have a volume.
    "optional": '<ellipsoid name="shape" ax="2" by="4" cz="6" zcut1="nope"/>',
    "angle": '<tube name="shape" rmax="5" z="10" deltaphi="nope"/>',
    "start": '<tube name="shape" rmax="5" z="10" startphi="nope" deltaphi="6"/>',
    "plane": '<polycone name="shape" deltaphi="6"><zplane z="0" rmin="nope" rmax="5"/>'
    '<zplane z="5" rmax="5"/></polycone>',
    "tet": '<tet name="shape" vertex1="v0" vertex2="v1" vertex3="v2" vertex4="v3"/>',
    "tessellated": f'<tessellated name="shape">{TESSELLATED}</tessellated>',
    "Boolean": BOX + UNION.format('<position name="p" x="nope"/>'),
    "named": BOX + UNION.format('<rotationref ref="turn"/>'),
    "first": BOX + UNION.format('<firstpositionref ref="v3"/>'),
    "scale": BOX + '<scaledSolid name="shape"><solidref ref="part"/>'
    '<scaleref ref="half"/></scaledSolid>',
}


@pytest.fixture(params=BROKEN.values(), ids=BROKEN)
def broken(request, single_volume):
    return single_volume(request.param, define=POINTS)


def check(diagnostics, completeness):
    errors = [d for d in diagnostics if d["severity"] == "error"]
    # A broken position, rotation or scale is an error of its own too.
    (error,) = [d for d in errors if d["code"] != "unevaluable-expression"]
    assert (error["code"], error["identifier"]) == ("invalid-solid", "shape")
    assert "could not be evaluated" in error["message"]
    placements = completeness["placements"]
    assert (placements["notMeshed"], placements["represented"]) == (1, 0)
    assert completeness["complete"] is False


def test_the_solid_is_not_drawn(broken):
    meta = scene_builder(broken).build()["meta"]
    assert meta["objects"] == 0
    check(meta["diagnostics"], meta["completeness"])
    assert api_geometry(broken).placements == ()
    lazy = lazy_builder(broken)
    lazy.build_chunks()
    diagnostics = [d.as_dict() for d in lazy.scene.diagnostics.values()]
    check(diagnostics, lazy.completeness())
    gltf, _, _ = gltf_document(broken)
    assert not gltf.get("meshes")


@pytest.mark.parametrize("mode", [[], ["--lazy"]])
def test_strict_fails(broken, tmp_path, mode):
    args = [*mode, str(broken), "--backend", "python"]
    args += ["--out", str(tmp_path / "out.html")]
    assert cli.main([*args, "--strict"]) == 5


def test_a_comparison_with_such_a_solid_is_incomplete(broken):
    model = build_model(broken)
    assert build_report(model, model, 1e-6)["complete"] is False


@pytest.mark.parametrize(
    "solid",
    [
        '<box name="shape" x="2" y="4" z="6" r="n/a"/>',
        BOX + '<union name="shape" x="n/a"><first ref="part"/><second ref="part"/>'
        '<position name="p" x="1" r="n/a"/></union>',
        '<polycone name="shape" z="n/a" deltaphi="6"><zplane z="0" rmax="5"/>'
        '<zplane z="5" rmax="5" x="n/a"/></polycone>',
    ],
    ids=["box", "Boolean", "polycone"],
)
def test_numbers_that_geant4_does_not_read_only_warn(single_volume, solid):
    meta = scene_builder(single_volume(solid)).build()["meta"]
    assert meta["objects"] == 1
    found = {(d["code"], d["severity"]) for d in meta["diagnostics"]}
    assert found == {("unevaluable-expression", "warning")}


def test_positions_of_placements_are_errors(single_volume, tmp_path):
    path = single_volume(placement='<position x="1_0" y="inf" z="3"/>')
    meta = scene_builder(path).build()["meta"]
    assert meta["bbox"] == pytest.approx([-1, -2, 0, 1, 2, 6])
    found = {(d["code"], d["severity"], d["identifier"]) for d in meta["diagnostics"]}
    assert found == {
        ("unevaluable-expression", "error", "x"),
        ("unevaluable-expression", "error", "y"),
    }
    args = [str(path), "--backend", "python", "--out", str(tmp_path / "x.html")]
    assert cli.main(args) == 0
    assert cli.main([*args, "--strict"]) == 5


@pytest.mark.parametrize(
    ("placement", "define", "severity"),
    [
        ('<rotation z="nope"/>', "", "error"),
        ('<scale x="nope"/>', "", "error"),
        ('<positionref ref="p"/>', '<position name="p" x="nope"/>', "error"),
        # Geant4 also reads what nothing uses, but not other attributes.
        ("", '<rotation name="r" x="nope"/>', "error"),
        ('<position x="5" r="nope"/>', "", "warning"),
    ],
    ids=["rotation", "scale", "named", "unused", "not read"],
)
def test_transforms_that_geant4_cannot_evaluate(
    single_volume, placement, define, severity
):
    path = single_volume(placement=placement, define=define)
    meta = scene_builder(path).build()["meta"]
    assert meta["objects"] == 1
    (found,) = meta["diagnostics"]
    assert (found["code"], found["severity"]) == ("unevaluable-expression", severity)
    told = "Geant4 normally cannot load" in found["message"]
    assert told == (severity == "error")


LEAF = '<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>'
PLACED = '<physvol name="p"><volumeref ref="leaf"/><position x="{}"/></physvol>'


@pytest.fixture(params=["file", "assembly", "loop"])
def placed_by(request, write_gdml):
    """Writes a file with a placement at ``x`` in an external file, an assembly or a
    loop."""

    def world(daughters, name="world"):
        return (
            f'<volume name="{name}"><materialref ref="Galactic"/>'
            f'<solidref ref="world_box"/>{daughters}</volume>'
        )

    def write(x):
        placed = PLACED.format(x)
        options = {"solids": '<box name="shape" x="2" y="4" z="6"/>'}
        if request.param == "file":
            part = write_gdml(
                structure=LEAF + world(placed, "part"), world="part", **options
            )
            daughter = f'<physvol name="f"><file name="{part.name}"/></physvol>'
            return write_gdml(structure=world(daughter), solids="")
        if request.param == "assembly":
            assembly = f'<assembly name="a">{placed}</assembly>'
            daughter = '<physvol name="f"><volumeref ref="a"/></physvol>'
            return write_gdml(structure=LEAF + assembly + world(daughter), **options)
        loop = f'<loop for="i" from="1" to="2" step="1">{placed}</loop>'
        options["define"] = '<variable name="i" value="1"/>'
        return write_gdml(structure=LEAF + world(loop), **options)

    return write


@pytest.mark.parametrize("mode", [[], ["--lazy"]])
def test_strict_finds_such_a_position_everywhere(placed_by, tmp_path, mode):
    args = ["--backend", "python", "--strict", "--out", str(tmp_path / "x.html")]
    assert cli.main([*mode, str(placed_by("5")), *args]) == 0
    assert cli.main([*mode, str(placed_by("nope")), *args]) == 5
