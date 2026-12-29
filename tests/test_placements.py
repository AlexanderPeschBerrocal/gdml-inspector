"""Analytic fixtures for the shared GDML placement normalizer."""

import json
import math

import pytest

from gdml_inspector import cli
from gdml_inspector.api import Geometry, world_triangles
from gdml_inspector.geometry import signed_volume

from .helpers import bounds, hierarchy_nodes, lazy_builder, scene_builder, vertices

BOX = '<box name="slice" x="250" y="1000" z="1000"/>'


def fixture(write_gdml, daughter, solids=BOX, mother="world_box", define=""):
    return write_gdml(
        solids=solids,
        define=define,
        structure=f"""
    <volume name="layer"><materialref ref="G4_Si"/><solidref ref="slice"/></volume>
    <volume name="world"><solidref ref="{mother}"/>{daughter}</volume>""",
    )


def replica(axis, width, unit="mm", offset=0):
    return f"""<replicavol number="4"><volumeref ref="layer"/>
    <replicate_along_axis><direction {axis}="1"/><width value="{width}" unit="{unit}"/>
    <offset value="{offset}" unit="{unit}"/></replicate_along_axis></replicavol>"""


@pytest.mark.parametrize("axis", "xyz")
def test_replica_transforms_and_exports(write_gdml, axis):
    box = (
        '<box name="slice" '
        + " ".join(f'{key}="{250 if key == axis else 1000}"' for key in "xyz")
        + "/>"
    )
    path = fixture(
        write_gdml,
        replica(axis, "sizes[1,2]", "cm"),
        box,
        define="""
    <quantity name="pitch" type="length" value="2.5" unit="cm"/>
    <matrix name="sizes" coldim="2" values="0 pitch"/>""",
    )
    scene, nodes = hierarchy_nodes(path)
    assert scene["meta"]["bbox"] == pytest.approx([-500] * 3 + [500] * 3)
    assert [
        nodes[f"world/layer[{i}]"]["localMatrix"][4 * "xyz".index(axis) + 3]
        for i in range(4)
    ] == [-375, -125, 125, 375]
    lazy = lazy_builder(path)
    lazy.build_chunks()
    assert lazy.completeness() == scene["meta"]["completeness"]
    assert lazy.completeness()["knownPlacements"] == 5
    assert (
        scene_builder(path, max_objects=1).build()["meta"]["completeness"][
            "placements"
        ]["truncated"]
        == 3
    )


@pytest.mark.parametrize("spec", ['number="3" width="30"', 'width="30"', 'number="3"'])
def test_offset_division_resizes_box(write_gdml, spec):
    path = fixture(
        write_gdml,
        f'<divisionvol axis="kYAxis" {spec} offset="10" unit="cm"><volumeref ref="layer"/></divisionvol>',
    )
    scene, nodes = hierarchy_nodes(path)
    assert [nodes[f"world/layer[{i}]"]["localMatrix"][7] for i in range(3)] == [
        -250,
        50,
        350,
    ]
    assert scene["meta"]["bbox"] == pytest.approx([-500, -400, -500, 500, 500, 500])


TUBES = '<tube name="mother" rmin="2" rmax="10" z="8"/><tube name="slice" rmin="2" rmax="10" z="8"/>'


@pytest.mark.parametrize("replicated", [False, True])
def test_radial_shells(write_gdml, replicated):
    decl = (
        replica("rho", 2, offset=2)
        if replicated
        else '<divisionvol axis="kRho" number="4"><volumeref ref="layer"/></divisionvol>'
    )
    path = fixture(write_gdml, decl, TUBES, "mother")
    builder = scene_builder(path)
    assert builder.build()["meta"]["objects"] == 4
    for i, pv in enumerate(builder.volumes["world"].element.findall("physvol")):
        ref = pv.find("volumeref").get("ref")
        mesh, _ = builder.solid_mesh(builder.volumes[ref].solid)
        radii = [math.hypot(x, y) for x, y, z in vertices(mesh)]
        assert [min(radii), max(radii)] == pytest.approx([2 + 2 * i, 4 + 2 * i])


@pytest.mark.parametrize("replicated", [False, True])
def test_phi_wedges(write_gdml, replicated):
    decl = (
        replica("phi", 90, "deg")
        if replicated
        else '<divisionvol axis="kPhi" number="4" width="90" unit="deg"><volumeref ref="layer"/></divisionvol>'
    )
    scene, nodes = hierarchy_nodes(fixture(write_gdml, decl, TUBES, "mother"))
    assert nodes["world/layer[0]"]["localMatrix"][:2] == pytest.approx(
        [math.sqrt(0.5), -math.sqrt(0.5)]
    )
    assert bounds(
        [
            scene["positions"][i : i + 3]
            for i in range(0, len(scene["positions"]) // 4, 3)
        ]
    ) == pytest.approx([0, 0, -4, 10, 10, 4], abs=1e-6)


def test_parameterised_boxes(write_gdml):
    path = fixture(
        write_gdml,
        """<paramvol ncopies="2"><volumeref ref="layer"/>
    <parameterised_position_size>
    <parameters number="1"><position x="-2" unit="cm"/><box_dimensions x="1" y="2" z="3" lunit="cm"/></parameters>
    <parameters number="2"><position x="10"/><rotation z="90" unit="deg"/><box_dimensions x="4" y="6" z="8"/></parameters>
    </parameterised_position_size></paramvol>""",
    )
    assert scene_builder(path).build()["meta"]["bbox"] == pytest.approx(
        [-25, -10, -15, 13, 10, 15]
    )


def test_nested_external_file_scopes_and_provenance(write_gdml, tmp_path):
    sub = tmp_path / "pieces"
    sub.mkdir()
    part = write_gdml(
        solids='<box name="part" x="a" y="4" z="6"/>',
        define='<constant name="a" value="2"/>',
        structure='<volume name="part"><materialref ref="G4_Si"/>'
        '<solidref ref="part"/></volume>',
        world="part",
    )
    part.rename(sub / "part.gdml")
    middle = write_gdml(
        solids="",
        structure='<volume name="middle"><solidref ref="world_box"/><physvol name="part">'
        '<file name="part.gdml" volname="part"/><position y="3"/></physvol></volume>',
        world="middle",
    )
    middle.rename(sub / "middle.gdml")
    path = fixture(
        write_gdml,
        '<physvol name="middle"><file name="pieces/middle.gdml"/><position x="1" unit="cm"/></physvol>',
        define='<constant name="a" value="50"/>',
    )
    builder = scene_builder(path)
    builder.redact_paths = True
    meta = builder.build()["meta"]
    assert meta["bbox"] == pytest.approx([9, 1, -3, 11, 5, 3])
    deps = meta["provenance"]["input"]["dependencies"]
    assert [d["file"] for d in deps] == ["middle.gdml", "part.gdml"]
    assert all(len(d["sha256"]) == 64 and "path" not in d for d in deps)


@pytest.mark.parametrize("mode", [[], ["--lazy"], ["--gltf"]])
def test_output_cannot_overwrite_placement_dependency(write_gdml, tmp_path, mode):
    from gdml_inspector import cli

    part = write_gdml(
        solids=BOX,
        structure='<volume name="part"><solidref ref="world_box"/></volume>',
        world="part",
    )
    dependency = tmp_path / "part.gdml"
    part.rename(dependency)
    source = fixture(
        write_gdml, '<physvol name="part"><file name="part.gdml"/></physvol>'
    )
    original = dependency.read_bytes()
    option = "--report" if mode == ["--gltf"] else "--out"
    assert cli.main([*mode, str(source), option, str(dependency)]) == 2
    assert dependency.read_bytes() == original


@pytest.mark.parametrize("main_size", [None, 9])
def test_external_solids_use_the_vertices_of_their_own_file(
    write_gdml, tmp_path, main_size
):
    def define(size):
        points = [(0, 0, 0), (size, 0, 0), (0, size, 0), (0, 0, size)]
        return "".join(
            f'<position name="v_{i}" x="{x}" y="{y}" z="{z}"/>'
            for i, (x, y, z) in enumerate(points)
        )

    names = ["tet", "facets", "looped_0"]
    write_gdml(
        define=define(3) + '<variable name="i" value="1"/>',
        solids="""
<tet name="tet" vertex1="v_0" vertex2="v_1" vertex3="v_2" vertex4="v_3"/>
<tessellated name="facets">
  <triangular vertex1="v_0" vertex2="v_2" vertex3="v_1"/>
  <triangular vertex1="v_0" vertex2="v_1" vertex3="v_3"/>
  <triangular vertex1="v_0" vertex2="v_3" vertex3="v_2"/>
  <triangular vertex1="v_1" vertex2="v_2" vertex3="v_3"/>
</tessellated>
<loop for="i" from="1" to="1" step="1">
  <tet name="looped[i]" vertex1="v[i]" vertex2="v[i+1]" vertex3="v[i+2]" vertex4="v[i+3]"/>
</loop>""",
        structure="".join(
            f'<volume name="{name}"><materialref ref="G4_Si"/>'
            f'<solidref ref="{name}"/></volume>'
            for name in names
        ),
        world="tet",
    ).rename(tmp_path / "part.gdml")
    path = fixture(
        write_gdml,
        "".join(
            f'<physvol name="{name}"><file name="part.gdml" volname="{name}"/></physvol>'
            for name in names
        ),
        # The main file may use the same position names for other points.
        define=define(main_size) if main_size else "",
    )
    geometry = Geometry.load(path, backend="python")
    assert [p.path for p in geometry.placements] == [f"world/{n}" for n in names]
    assert not geometry.diagnostics
    for placement in geometry.placements:
        triangles = world_triangles(geometry, placement)
        assert signed_volume(triangles) == pytest.approx(3**3 / 6)
        assert bounds(vertices(triangles)) == [0, 0, 0, 3, 3, 3]


@pytest.mark.parametrize("name", ["missing.gdml", "fixture-1.gdml"])
def test_failed_files_are_locatable(write_gdml, name):
    path = fixture(
        write_gdml, f'<physvol name="sensor"><file name="{name}"/></physvol>'
    )
    scene, nodes = hierarchy_nodes(path)
    assert not nodes["world/sensor"]["rendered"]
    assert scene["meta"]["completeness"]["unexpandedConstructs"] == {"file": 1}
    assert "sensor" in scene["meta"]["warnings"][0]


@pytest.mark.parametrize("lazy", [False, True])
def test_json_summary_and_strict_policy(write_gdml, tmp_path, lazy):
    path = fixture(write_gdml, replica("x", 250) + "<paramvol/>")
    report = tmp_path / "full.json"
    args = (["--lazy"] if lazy else []) + [
        str(path),
        "--backend",
        "python",
        "--validate-only",
        "--strict",
        "--fail-on",
        "unsupported",
        "--report",
        str(report),
        "--report-format",
        "full",
    ]
    assert cli.main(args) != 0
    data = json.loads(report.read_text())
    assert data["completeness"] == scene_builder(path).build()["meta"]["completeness"]
    assert data["diagnostics"][0]["identifier"] == "world"


def test_concave_scaled_extrusion(write_gdml):
    points = [(0, 0), (2, 0), (2, 1), (1, 1), (1, 2), (0, 2)]
    polygon = "".join(f'<twoDimVertex x="{x}" y="{y}"/>' for x, y in reversed(points))
    path = fixture(
        write_gdml,
        '<physvol><volumeref ref="layer"/></physvol>',
        f"""
    <xtru name="slice" lunit="cm">{polygon}
    <section zOrder="1" zPosition="3" xOffset="1" scalingFactor="2"/>
    <section zOrder="0" zPosition="0" scalingFactor="1"/></xtru>""",
    )
    builder = scene_builder(path)
    assert builder.build()["meta"]["bbox"] == pytest.approx([0, 0, 0, 50, 40, 30])
    mesh, _ = builder.solid_mesh("slice")
    assert signed_volume(mesh) == pytest.approx(21000)


def test_unknown_daughters_beyond_a_budget_stop(write_gdml):
    path = write_gdml(
        solids=BOX,
        structure="""
    <volume name="layer"><solidref ref="slice"/></volume>
    <volume name="unknown"><solidref ref="slice"/><paramvol ncopies="3"/></volume>
    <volume name="world"><solidref ref="world_box"/>
    <physvol name="first"><volumeref ref="layer"/></physvol>
    <physvol name="second"><volumeref ref="layer"/></physvol>
    <physvol name="last"><volumeref ref="unknown"/></physvol></volume>""",
    )
    meta = scene_builder(path, max_objects=1).build()["meta"]
    summary = meta["completeness"]
    assert summary["knownPlacementsIsLowerBound"]
    assert summary["unexpandedConstructs"] == {"paramvol": 1}
    assert summary["placements"]["truncated"] == 2
    assert any(d["identifier"] == "unknown" for d in meta["diagnostics"])


def test_matrix_index_and_angle_quantity(write_gdml):
    path = fixture(
        write_gdml,
        '<physvol><volumeref ref="layer"/><rotation z="rot[2]"/></physvol>',
        '<box name="slice" x="2" y="4" z="6"/>',
        define="""<quantity name="quarter" value="90" type="angle" unit="deg"/>
                 <matrix name="rot" coldim="1" values="0 quarter"/>
                 <expression name="bad">rot[0]</expression>""",
    )
    meta = scene_builder(path).build()["meta"]
    assert meta["bbox"] == pytest.approx([-2, -1, -3, 2, 1, 3])
    assert [d["identifier"] for d in meta["diagnostics"]] == ["bad"]


@pytest.mark.parametrize(
    "division, reason",
    [
        ('axis="kXAxis" number="4" width="250"', None),
        ('axis="kXAxis" number="3" width="250" offset="250"', None),
        ('axis="kXAxis" number="5" width="250"', "division exceeds mother"),
        (
            'axis="kXAxis" number="4" width="250" offset="1"',
            "division exceeds mother",
        ),
        (
            'axis="kXAxis" number="3" width="250" offset="-1"',
            "division exceeds mother",
        ),
        (
            'axis="kXAxis" number="2" offset="1000"',
            "expected positive width and mother extent",
        ),
        (
            'axis="kXAxis" number="2" offset="1200"',
            "expected positive width and mother extent",
        ),
    ],
)
def test_divisions_must_fit_into_the_mother(write_gdml, division, reason):
    path = fixture(
        write_gdml,
        f'<divisionvol {division} unit="mm"><volumeref ref="layer"/></divisionvol>',
    )
    builder = scene_builder(path)
    meta = builder.build()["meta"]
    if reason is None:
        assert meta["warnings"] == []
        assert meta["objects"] in (3, 4)
    else:
        assert any(reason in warning for warning in meta["warnings"])
        assert builder.completeness()["unexpandedConstructs"] == {"divisionvol": 1}


@pytest.mark.parametrize("width, resized", [(250, False), (500, True)])
def test_slices_of_a_resized_daughter_are_not_drawn_wrongly(write_gdml, width, resized):
    """The daughter is itself divided, so its slices fit only its own size."""
    if resized:
        outer = (
            f'<divisionvol axis="kXAxis" width="{width}" number="2" unit="mm">'
            '<volumeref ref="layer"/></divisionvol>'
        )
    else:
        outer = replica("x", width)
    path = write_gdml(
        solids=BOX + '<box name="thin" x="250" y="1000" z="250"/>',
        structure=f"""
<volume name="slab"><materialref ref="G4_Si"/><solidref ref="thin"/></volume>
<volume name="layer"><materialref ref="G4_Si"/><solidref ref="slice"/>
  {replica("z", 250).replace("layer", "slab")}</volume>
<volume name="world"><solidref ref="world_box"/>{outer}</volume>""",
    )
    builder = scene_builder(path)
    meta = builder.build()["meta"]
    unexpanded = builder.completeness()["unexpandedConstructs"]
    if resized:
        assert unexpanded == {"divisionvol": 1}
        assert any(
            "nested division of a resized daughter" in w for w in meta["warnings"]
        )
    else:
        assert unexpanded == {}
        assert meta["objects"] == 16
