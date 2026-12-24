"""A file that holds only a world volume, such as a single part, is drawn."""

import json

import pytest

from gdml_inspector import cli

from .helpers import api_geometry, gltf_document, lazy_builder, scene_builder

NOTE = "the world is the only volume, so it is included"


@pytest.fixture
def world(write_gdml):
    def write(daughters="", material="G4_WATER"):
        return write_gdml(
            solids='<box name="shape" x="2" y="4" z="6" lunit="mm"/>',
            structure=f"""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="{material}"/><solidref ref="shape"/>
{daughters}</volume>""",
        )

    return write


# Galactic volumes count as containers, which are left out as well.
@pytest.mark.parametrize("material", ["G4_WATER", "Galactic"])
def test_every_export_draws_a_lone_world(world, material):
    path = world(material=material)

    scene = scene_builder(path).build()
    assert [o["volume"] for o in scene["objects"]] == ["world"]
    assert scene["meta"]["bbox"] == pytest.approx([-1, -2, -3, 1, 2, 3])
    summary = scene["meta"]["completeness"]
    assert summary["placements"]["represented"] == 1
    assert summary["placements"]["excluded"] == 0
    assert summary["worldOnly"] and summary["complete"]

    lazy = lazy_builder(path)
    lazy.build_chunks()
    assert lazy.total_objects == 1
    assert [p.volume for p in api_geometry(path).placements] == ["world"]
    assert len(gltf_document(path)[0]["meshes"]) == 1


@pytest.mark.parametrize(
    "daughters",
    [
        '<physvol name="a"><volumeref ref="leaf"/></physvol>',
        '<physvol name="a"><volumeref ref="missing"/></physvol>',
        '<physvol name="a"><file name="missing.gdml"/></physvol>',
        '<paramvol ncopies="2"><volumeref ref="leaf"/></paramvol>',
    ],
    ids=["volume", "missing volume", "missing file", "unsupported"],
)
def test_a_world_with_daughters_is_still_left_out(world, daughters):
    scene = scene_builder(world(daughters)).build()
    assert "world" not in [o["volume"] for o in scene["objects"]]
    assert scene["meta"]["completeness"]["worldOnly"] is False


def test_an_explicit_include_world_needs_no_note(world):
    scene = scene_builder(world(), include_world=True).build()
    assert len(scene["objects"]) == 1
    assert scene["meta"]["completeness"]["worldOnly"] is False


@pytest.mark.parametrize("mode", [[], ["--lazy"], ["--gltf"]])
def test_the_command_line_says_why_the_world_is_drawn(world, tmp_path, capsys, mode):
    out = tmp_path / ("v.glb" if mode == ["--gltf"] else "v.html")
    assert cli.main([*mode, str(world()), "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "drew 1 of 1 placements (complete)" in printed
    assert NOTE in printed


def test_the_report_records_it(world, tmp_path):
    report = tmp_path / "report.json"
    argv = [str(world()), "--validate-only", "--report", str(report)]
    assert cli.main([*argv, "--report-format", "full"]) == 0
    assert json.loads(report.read_text("utf-8"))["completeness"]["worldOnly"] is True
