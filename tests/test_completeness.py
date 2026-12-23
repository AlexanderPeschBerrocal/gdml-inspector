"""The completeness summary separates drawn, approximated, unmeshable,
excluded and budget-truncated placements, consistently across exports."""

import json

from gdml_inspector import cli
from gdml_inspector.geometry import PLACEMENT_STATUSES, format_completeness

from .helpers import lazy_builder, scene_builder

WORLD = '<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>'


def completeness(path, **options):
    return scene_builder(path, **options).build()["meta"]["completeness"]


def three_leaves(write_gdml, extra_world="", extra_structure="", solids=""):
    return write_gdml(
        solids='<box name="shape" x="2" y="4" z="6" lunit="mm"/>' + solids,
        structure=f"""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
{extra_structure}
{WORLD}
  <physvol name="a"><volumeref ref="leaf"/><position x="-10" y="0" z="0" unit="mm"/></physvol>
  <physvol name="b"><volumeref ref="leaf"/></physvol>
  <physvol name="c"><volumeref ref="leaf"/><position x="10" y="0" z="0" unit="mm"/></physvol>
  {extra_world}
</volume>""",
    )


def test_a_fully_drawn_geometry_is_complete(write_gdml):
    summary = completeness(three_leaves(write_gdml))
    assert summary == {
        "placements": {
            "represented": 3,
            "approximated": 0,
            "notMeshed": 0,
            "excluded": 1,  # the world, by the include_world=False default
            "truncated": 0,
        },
        "knownPlacements": 4,
        "knownPlacementsIsLowerBound": False,
        "unexpandedConstructs": {},
        "worldOnly": False,
        "complete": True,
    }
    assert set(summary["placements"]) == set(PLACEMENT_STATUSES)


def test_including_the_world_moves_it_from_excluded_to_represented(write_gdml):
    # The fixture's world is Galactic, which also makes it a container.
    summary = completeness(
        three_leaves(write_gdml), include_world=True, include_containers=True
    )
    assert summary["placements"]["represented"] == 4
    assert summary["placements"]["excluded"] == 0


def test_budget_truncation_counts_placements_that_were_never_traversed(write_gdml):
    summary = completeness(three_leaves(write_gdml), max_objects=1)
    assert summary["placements"]["represented"] == 1
    # b is rejected by the budget; c is never reached by traversal at all.
    assert summary["placements"]["truncated"] == 2
    assert summary["knownPlacements"] == 4
    assert summary["complete"] is False


def test_truncation_through_assemblies_and_nested_volumes_is_counted(write_gdml):
    path = write_gdml(
        solids='<box name="shape" x="1" y="1" z="1" lunit="mm"/>'
        '<box name="mother_box" x="10" y="10" z="10" lunit="mm"/>',
        structure=f"""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="mother"><materialref ref="G4_Si"/><solidref ref="mother_box"/>
  <physvol name="m1"><volumeref ref="leaf"/></physvol>
  <physvol name="m2"><volumeref ref="leaf"/><position x="2" y="0" z="0" unit="mm"/></physvol>
</volume>
<assembly name="group">
  <physvol name="g1"><volumeref ref="mother"/></physvol>
  <physvol name="g2"><volumeref ref="mother"/><position x="20" y="0" z="0" unit="mm"/></physvol>
</assembly>
{WORLD}
  <physvol name="first"><volumeref ref="leaf"/></physvol>
  <physvol name="grouped"><volumeref ref="group"/></physvol>
</volume>""",
    )
    full = completeness(path)
    # world + first + 2 x (mother + 2 leaves); the assembly itself is no placement.
    assert full["knownPlacements"] == 8
    assert full["placements"]["represented"] == 5
    assert full["placements"]["excluded"] == 3  # world and both mother containers
    cut = completeness(path, max_objects=1)
    assert cut["knownPlacements"] == 8
    assert sum(cut["placements"].values()) == 8
    assert cut["placements"]["represented"] == 1


def test_unmeshable_and_approximated_solids_are_separate_from_drawn_ones(write_gdml):
    path = three_leaves(
        write_gdml,
        solids="""
<hype name="round" rmax="1" z="2" lunit="mm"/>
<union name="approx"><first ref="shape"/><second ref="round"/></union>""",
        extra_structure="""
<volume name="odd"><materialref ref="G4_Si"/><solidref ref="round"/></volume>
<volume name="rough"><materialref ref="G4_Si"/><solidref ref="approx"/></volume>""",
        extra_world="""
  <physvol name="d"><volumeref ref="odd"/></physvol>
  <physvol name="e"><volumeref ref="rough"/></physvol>""",
    )
    summary = completeness(path)
    assert summary["placements"]["represented"] == 3
    assert summary["placements"]["approximated"] == 1
    assert summary["placements"]["notMeshed"] == 1
    assert summary["complete"] is False


def test_unexpanded_constructs_make_the_total_a_lower_bound(write_gdml):
    path = three_leaves(
        write_gdml,
        extra_world='<replicavol number="4"><volumeref ref="leaf"/></replicavol>',
    )
    summary = completeness(path)
    assert summary["unexpandedConstructs"] == {"replicavol": 1}
    assert summary["knownPlacementsIsLowerBound"] is True
    assert summary["complete"] is False
    assert any("contents unknown" in line for line in format_completeness(summary))


def test_drawn_placements_match_the_exported_objects(example_gdml):
    meta = scene_builder(example_gdml).build()["meta"]
    counts = meta["completeness"]["placements"]
    assert counts["represented"] + counts["approximated"] == meta["objects"]


def test_lazy_export_reports_the_same_completeness(write_gdml):
    path = three_leaves(write_gdml)
    builder = lazy_builder(path, max_objects=2)
    builder.build_chunks()
    assert builder.completeness() == completeness(path, max_objects=2)


def test_cli_prints_the_summary_and_embeds_it(write_gdml, tmp_path, capsys):
    path = three_leaves(write_gdml)
    output = tmp_path / "viewer.html"
    assert (
        cli.main(
            [
                str(path),
                "--backend",
                "python",
                "--max-objects",
                "1",
                "--out",
                str(output),
            ]
        )
        == 0
    )
    printed = capsys.readouterr().out
    assert "Completeness: drew 1 of 4 placements" in printed
    assert "2 not drawn: object/vertex budget reached" in printed
    assert '"completeness"' in output.read_text(encoding="utf-8")


def test_lazy_cli_writes_completeness_into_the_manifest(write_gdml, tmp_path, capsys):
    path = three_leaves(write_gdml)
    output = tmp_path / "lazy.html"
    assert (
        cli.main(["--lazy", str(path), "--backend", "python", "--out", str(output)])
        == 0
    )
    assert "Completeness: drew 3 of 4 placements (complete)" in capsys.readouterr().out
    manifests = list((tmp_path / "lazy.assets").glob("*.json"))
    embedded = output.read_text(encoding="utf-8")
    assert '"completeness"' in embedded or any(
        "completeness" in json.loads(m.read_text(encoding="utf-8")) for m in manifests
    )
