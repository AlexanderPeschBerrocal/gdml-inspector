"""When the world is drawn: with include_world, and when a file holds nothing
else, such as a single part."""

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


@pytest.fixture
def nested(write_gdml):
    """A world with a container that holds a leaf."""

    def write(material):
        def volume(name, material, daughter=""):
            return f"""<volume name="{name}"><materialref ref="{material}"/>
<solidref ref="shape"/>{daughter}</volume>"""

        def place(ref):
            return f'<physvol name="{ref}"><volumeref ref="{ref}"/></physvol>'

        return write_gdml(
            solids='<box name="shape" x="2" y="4" z="6" lunit="mm"/>',
            structure=volume("leaf", "G4_Si")
            + volume("box", "G4_AIR", place("leaf"))
            + volume("world", material, place("box")),
        )

    return write


@pytest.mark.parametrize("material", ["G4_AIR", "Galactic"])
@pytest.mark.parametrize(
    ("options", "drawn"),
    [
        ({}, ["leaf"]),
        ({"include_world": True}, ["leaf", "world"]),
        ({"include_containers": True}, ["box", "leaf"]),
        (
            {"include_world": True, "include_containers": True},
            ["box", "leaf", "world"],
        ),
    ],
    ids=["neither", "world", "containers", "both"],
)
def test_the_world_and_containers_have_separate_options(
    nested, material, options, drawn
):
    path = nested(material)

    scene = scene_builder(path, **options).build()
    assert sorted(o["volume"] for o in scene["objects"]) == drawn
    assert scene["meta"]["completeness"]["placements"]["excluded"] == 3 - len(drawn)

    lazy = lazy_builder(path, **options)
    lazy.build_chunks()
    assert lazy.total_objects == len(drawn)
    placements = api_geometry(path, **options).placements
    assert sorted(p.volume for p in placements) == drawn
    nodes = gltf_document(path, **options)[0]["nodes"]
    assert sum("mesh" in node for node in nodes) == len(drawn)


@pytest.mark.parametrize("mode", [[], ["--lazy"], ["--gltf"], ["--compare"]])
def test_include_world_works_on_the_command_line(nested, tmp_path, capsys, mode):
    out = tmp_path / ("v.glb" if mode == ["--gltf"] else "v.html")
    files = [str(nested("G4_AIR"))] * (2 if mode == ["--compare"] else 1)
    assert cli.main([*mode, *files, "--include-world", "--out", str(out)]) == 0
    expected = "2 objects," if mode == ["--compare"] else "drew 2 of 3 placements"
    assert expected in capsys.readouterr().out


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
