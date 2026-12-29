"""Integration coverage for the optional pyg4ometry backend -- skipped
entirely when the package isn't installed (see .github/workflows/
pyg4ometry.yml for the dedicated CI job that installs it). This is a
different, additive layer to tests/test_diagnostics.py's own
`_diagnose_fallback()` shape test, which needs no real pyg4ometry at all:
here the real package actually meshes real GDML files."""

import math

import pytest

pytest.importorskip("pyg4ometry")

from gdml_inspector import lazy, standalone
from gdml_inspector.geometry import QUALITY_SEGMENTS, signed_volume
from gdml_inspector.pyg4ometry_backend import Pyg4ometrySceneBuilder

from .helpers import DEFAULT_OPTIONS, scene_builder


def pyg4ometry_builder(path, **options):
    return Pyg4ometrySceneBuilder(path, **(DEFAULT_OPTIONS | options))


def test_pyg4ometry_backend_reports_identity_and_analytic_bounds(single_volume):
    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')
    scene = pyg4ometry_builder(path).build()
    meta = scene["meta"]
    assert meta["backend"] == "pyg4ometry"
    assert meta["objects"] == 1
    assert meta["vertices"] > 0
    assert meta["vertices"] % 3 == 0
    assert meta["bbox"] == pytest.approx([-1, -2, -3, 1, 2, 3])
    assert meta["warnings"] == []


def _scene_volume(scene):
    p = scene["positions"]
    tris = [
        (tuple(p[i : i + 3]), tuple(p[i + 3 : i + 6]), tuple(p[i + 6 : i + 9]))
        for i in range(0, len(p), 9)
    ]
    return signed_volume(tris)


def test_pyg4ometry_and_python_backends_agree_on_a_boolean_solid(single_volume):
    # An independent CSG implementation (pyg4ometry's) and csg.py must give
    # the same exact volume for a box with a cubic cavity: 48 - 1.
    path = single_volume("""
<box name="a" x="2" y="4" z="6" lunit="mm"/>
<box name="b" x="1" y="1" z="1" lunit="mm"/>
<subtraction name="shape"><first ref="a"/><second ref="b"/></subtraction>""")
    theirs = pyg4ometry_builder(path).build()
    ours = scene_builder(path).build()
    assert theirs["meta"]["backend"] == "pyg4ometry"
    assert theirs["meta"]["warnings"] == [] == ours["meta"]["warnings"]
    assert _scene_volume(theirs) == pytest.approx(47.0, rel=1e-5)
    assert _scene_volume(ours) == pytest.approx(47.0, rel=1e-12)


@pytest.mark.parametrize("quality", ["fast", "medium", "high"])
def test_quality_sets_the_number_of_segments(single_volume, quality):
    from pyg4ometry import config

    default = config.SolidDefaults.Tubs.nslice
    path = single_volume(
        '<tube name="shape" rmax="10" z="10" deltaphi="360" aunit="deg" lunit="mm"/>'
    )
    theirs = pyg4ometry_builder(path, quality=quality).build()
    assert theirs["meta"]["warnings"] == []
    n = QUALITY_SEGMENTS[quality]
    polygon = n / 2 * 10**2 * math.sin(2 * math.pi / n)
    assert _scene_volume(theirs) == pytest.approx(polygon * 10, rel=1e-5)
    ours = scene_builder(path, quality=quality).build()
    assert _scene_volume(theirs) == pytest.approx(_scene_volume(ours), rel=1e-5)
    assert config.SolidDefaults.Tubs.nslice == default


@pytest.mark.parametrize(
    "transform",
    [
        '<firstposition name="p" x="10" unit="mm"/>',
        '<firstrotation name="r" z="90" unit="deg"/>',
        '<firstpositionref ref="shift"/>',
    ],
)
@pytest.mark.parametrize("nested", [False, True])
def test_a_transformed_first_operand_uses_the_python_mesher(
    single_volume, transform, nested
):
    name = "moved" if nested else "shape"
    solids = f"""
<box name="a" x="2" y="4" z="6" lunit="mm"/>
<box name="b" x="1" y="1" z="8" lunit="mm"/>
<union name="{name}"><first ref="a"/><second ref="b"/>{transform}</union>"""
    if nested:
        solids += '<union name="shape"><first ref="b"/><second ref="moved"/></union>'
    path = single_volume(solids, define='<position name="shift" x="10" unit="mm"/>')
    theirs = pyg4ometry_builder(path).build()
    ours = scene_builder(path).build()
    assert theirs["meta"]["bbox"] == pytest.approx(ours["meta"]["bbox"])
    assert _scene_volume(theirs) == pytest.approx(_scene_volume(ours))
    warnings = theirs["meta"]["warnings"]
    assert len(warnings) == (2 if nested else 1)  # one per affected solid
    assert "ignores the first operand's transform in shape" in warnings[-1]


def test_pyg4ometry_reader_failure_names_the_dangling_reference(write_gdml):
    # cms2018.gdml's union MBSLPhiGas names a physvol as its second operand:
    # pyg4ometry cannot read the file at all, and the reason must be clear.
    path = write_gdml(
        solids="""
<box name="a" x="2" y="2" z="2" lunit="mm"/>
<union name="broken"><first ref="a"/><second ref="not_a_solid"/></union>""",
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="broken"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol>
</volume>""",
    )
    meta = pyg4ometry_builder(path).build()["meta"]
    codes = {d["code"] for d in meta["diagnostics"]}
    assert {"missing-solid-reference", "pyg4ometry-fallback"} <= codes
    fallback = next(
        d for d in meta["diagnostics"] if d["code"] == "pyg4ometry-fallback"
    )
    assert "1 dangling solid reference" in fallback["message"]
    assert meta["objects"] == 1  # drawn from the remaining operand


def test_pyg4ometry_reader_failure_falls_back_to_python_with_reason(
    single_volume, monkeypatch
):
    import pyg4ometry.gdml

    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')

    def broken_reader(*args, **kwargs):
        raise KeyError("dangling Boolean operand")

    monkeypatch.setattr(pyg4ometry.gdml, "Reader", broken_reader)
    scene = pyg4ometry_builder(path).build()
    assert scene["meta"]["backend"] == "pyg4ometry"
    assert scene["meta"]["objects"] == 1
    assert scene["meta"]["bbox"] == pytest.approx([-1, -2, -3, 1, 2, 3])
    assert any(
        "KeyError: 'dangling Boolean operand'" in warning
        and "using the Python solid mesher" in warning
        for warning in scene["meta"]["warnings"]
    )


def test_standalone_cli_actually_selects_the_pyg4ometry_backend(single_volume, capsys):
    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')
    exit_code = standalone.main(
        [str(path), "--backend", "pyg4ometry", "--validate-only"]
    )
    assert exit_code == 0
    assert "Using pyg4ometry backend" in capsys.readouterr().out


def test_lazy_cli_actually_selects_the_pyg4ometry_backend(single_volume, capsys):
    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')
    exit_code = lazy.main([str(path), "--backend", "pyg4ometry", "--validate-only"])
    assert exit_code == 0
    assert "Using pyg4ometry backend" in capsys.readouterr().out


@pytest.mark.parametrize(
    "daughter",
    [
        """<replicavol number="4"><volumeref ref="layer"/>
    <replicate_along_axis><direction x="1"/><width value="250" unit="mm"/>
    <offset value="0" unit="mm"/></replicate_along_axis></replicavol>""",
        '<divisionvol axis="kXAxis" number="4" width="250" offset="0" unit="mm"><volumeref ref="layer"/></divisionvol>',
        """<paramvol ncopies="1"><volumeref ref="layer"/>
    <parameterised_position_size><parameters number="1"><position x="5"/>
    <box_dimensions x="2" y="4" z="6" lunit="mm"/></parameters></parameterised_position_size></paramvol>""",
    ],
)
def test_expanded_daughters_match_python(write_gdml, daughter):
    path = write_gdml(
        solids='<box name="slice" x="250" y="1000" z="1000"/>',
        structure=f"""<volume name="layer"><materialref ref="G4_Si"/><solidref ref="slice"/></volume>
        <volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>{daughter}</volume>""",
    )
    ours = scene_builder(path).build()
    theirs = pyg4ometry_builder(path).build()
    assert theirs["meta"]["completeness"] == ours["meta"]["completeness"]
    assert theirs["meta"]["bbox"] == pytest.approx(ours["meta"]["bbox"])
    assert [o["path"] for o in theirs["objects"]] == [
        o["path"] for o in ours["objects"]
    ]


@pytest.mark.parametrize(
    "solid, objects, codes",
    [
        ('<box name="shape" x="-2" y="4" z="6"/>', 0, {"invalid-solid"}),
        (
            '<box name="a" x="2" y="4" z="6"/>'
            '<tube name="b" rmin="3" rmax="1" z="1" deltaphi="7"/>'
            '<union name="shape"><first ref="a"/><second ref="b"/></union>',
            1,
            {"invalid-solid", "boolean-approximated"},
        ),
        (
            '<box name="a" x="2" y="4" z="6"/><box name="b" x="-2" y="4" z="6"/>'
            '<multiUnion name="shape"><multiUnionNode name="n1"><solid ref="a"/>'
            '</multiUnionNode><multiUnionNode name="n2"><solid ref="b"/>'
            '<position name="p" x="1"/></multiUnionNode></multiUnion>',
            0,
            {"invalid-solid", "unsupported-solid-type"},
        ),
        (
            '<box name="b" x="-2" y="4" z="6"/><scaledSolid name="shape">'
            '<solidref ref="b"/><scale name="s" x="1" y="1" z="2"/></scaledSolid>',
            0,
            {"invalid-solid", "unsupported-solid-type"},
        ),
    ],
)
def test_solids_geant4_rejects_are_errors(single_volume, solid, objects, codes):
    meta = pyg4ometry_builder(single_volume(solid)).build()["meta"]
    found = {d["code"] for d in meta["diagnostics"]} - {"pyg4ometry-fallback"}
    assert (meta["objects"], found) == (objects, codes)
    assert meta["completeness"]["placements"]["represented"] == 0


def test_solids_made_of_valid_ones_are_still_drawn(single_volume):
    path = single_volume(
        '<box name="a" x="2" y="4" z="6"/><box name="b" x="-2" y="4" z="6"/>'
        '<scaledSolid name="shape"><solidref ref="a"/>'
        '<scale name="s" x="1" y="1" z="2"/></scaledSolid>'
    )
    meta = pyg4ometry_builder(path).build()["meta"]
    assert meta["completeness"]["placements"]["represented"] == 1
