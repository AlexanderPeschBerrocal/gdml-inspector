"""GDML <loop> expansion. The expected placements were checked against
Geant4 11.4's own reader, which these rules follow."""

import json

import pytest

from gdml_inspector import cli, loops

from .helpers import hierarchy_nodes, lazy_builder, scene_builder

DEFINE = """<variable name="i" value="7"/><variable name="j" value="2"/>
<constant name="n" value="3"/>"""
PLACED = """<volumeref ref="part"/><position x="10*i" y="j" unit="mm"/></physvol>"""


def loop(body, var="i", first="1", last="n", step="1"):
    start = f'from="{first}"' if first is not None else ""
    return f'<loop for="{var}" {start} to="{last}" step="{step}">{body}</loop>'


@pytest.fixture
def write_loop(write_gdml):
    def write(daughters, *, solids="", structure="", define=""):
        return write_gdml(
            define=DEFINE + define,
            solids=f'<box name="box" x="i" y="2" z="3" lunit="mm"/>{solids}',
            structure=f"""<volume name="part"><materialref ref="G4_Si"/>
            <solidref ref="box"/></volume>{structure}
            <volume name="world"><materialref ref="Galactic"/>
            <solidref ref="world_box"/>{daughters}</volume>""",
        )

    return write


def positions(path):
    _scene, nodes = hierarchy_nodes(path)
    return {
        p.removeprefix("world/"): tuple(node["localMatrix"][3:12:4])
        for p, node in nodes.items()
        if p != "world"
    }


def codes(builder):
    return {d.code for d in builder.scene.diagnostics.values()}


def test_placements_are_repeated_with_the_variable_substituted(write_loop):
    path = write_loop(
        loop(f'<physvol name="p[i]">{PLACED}', last="6", step="2")
        + '<physvol name="after"><volumeref ref="part"/>'
        '<position x="100+i" unit="mm"/></physvol>'
    )
    # name[i] becomes name_{i-1}; the variable keeps its last value, 5.
    assert positions(path) == {
        "p_0": (10, 2, 0),
        "p_2": (30, 2, 0),
        "p_4": (50, 2, 0),
        "after": (105, 0, 0),
    }
    builder = scene_builder(path)
    scene = builder.build()
    assert codes(builder) == set()
    assert scene["meta"]["completeness"]["complete"]
    assert scene["meta"]["completeness"]["knownPlacements"] == 5
    # Solids are read before the loop runs, with the variable's first value.
    assert builder.solids["box"].get("x") == "7.0"


def test_without_from_the_loop_starts_at_the_variables_value(write_loop):
    path = write_loop(loop(f'<physvol name="p">{PLACED}', first=None, last="9"))
    assert positions(path) == {
        "p[0]": (70, 2, 0),
        "p[1]": (80, 2, 0),
        "p[2]": (90, 2, 0),
    }


def test_nested_loops_generate_solids_volumes_and_placements(write_loop):
    path = write_loop(
        loop(
            '<physvol name="in[i]"><volumeref ref="V[i][2]x"/>'
            '<position x="i*20" unit="mm"/></physvol>'
        ),
        solids=loop(
            loop('<box name="s[i,j]" x="i" y="j" z="5" lunit="mm"/>', "j", last="2")
        ),
        structure=loop(
            loop(
                '<volume name="V[i][j+1]x"><materialref ref="G4_Si"/>'
                '<solidref ref="s[i,j]"/></volume>',
                "j",
                last="2",
            )
        ),
    )
    assert positions(path) == {f"in_{k}": (20 * k + 20, 0, 0) for k in range(3)}
    builder = scene_builder(path)
    builder.build()
    assert codes(builder) == set()
    assert {f"s_{a}_{b}" for a in range(3) for b in range(2)} <= set(builder.solids)
    # V_2_1x is V[3][2]x, made for i=3 and j=1.
    assert builder.volumes["V_2_1x"].solid == "s_2_0"
    assert builder.solids["s_2_0"].attrib["x"] == "3.0"


def test_an_inner_loop_may_depend_on_the_outer_one(write_loop):
    path = write_loop(
        loop(loop(f'<physvol name="p">{PLACED}', "j", first="i", last="2"), last="2")
    )
    assert sorted(positions(path).values()) == [(10, 1, 0), (10, 2, 0), (20, 2, 0)]


def test_a_volume_made_by_a_loop_may_contain_a_loop(write_loop):
    path = write_loop(
        '<physvol name="a"><volumeref ref="M_1"/></physvol>',
        structure=loop(
            '<volume name="M[i]"><materialref ref="Galactic"/>'
            '<solidref ref="world_box"/>'
            + loop(f'<physvol name="p[i][j]">{PLACED}', "j", last="i")
            + "</volume>"
        ),
    )
    assert positions(path) == {
        "a": (0, 0, 0),
        "a/p_1_0": (20, 1, 0),
        "a/p_1_1": (20, 2, 0),
    }


def test_repeated_names_are_numbered_and_unique_names_kept(write_loop):
    anonymous = f"<physvol>{PLACED}"
    path = write_loop(
        '<physvol name="a[1]"><volumeref ref="part"/></physvol>'
        + loop(f'<physvol name="a">{PLACED}', last="2")
        + loop(f'<physvol name="a">{PLACED}{anonymous}', last="2")
    )
    assert list(positions(path)) == [
        "a[1]",
        "a[0]",
        "a[2]",
        "a[3]",
        "part[0]",
        "a[4]",
        "part[1]",
    ]


def test_a_loop_that_counts_down_never_runs(write_loop):
    path = write_loop(loop(f'<physvol name="p">{PLACED}', first="5", step="-1"))
    builder = scene_builder(path)
    completeness = builder.build()["meta"]["completeness"]
    assert codes(builder) == {"empty-loop"}
    assert completeness["knownPlacements"] == 1


@pytest.mark.parametrize(
    ("options", "reason"),
    [
        ({"var": "nope"}, "'nope' is not a <variable>"),
        ({"var": "n"}, "'n' is not a <variable>"),
        ({"step": "0"}, "never ends"),
        ({"step": "-1"}, "never ends"),
        ({"first": "3", "step": "0"}, "never ends"),
        ({"first": "4", "last": "3"}, "never ends"),
        ({"first": "1.5"}, "'1.5' is not an integer"),
        ({"last": "missing"}, "'missing' is not an integer"),
        ({"last": "2000000"}, "more than 1,000,000 copies"),
    ],
)
def test_a_loop_that_cannot_run_is_an_error(write_loop, monkeypatch, options, reason):
    if options.get("last") == "2000000":
        monkeypatch.setattr(loops, "MAX_LOOP_COPIES", 1000)
        reason = "more than 1,000 copies"
    path = write_loop(
        loop(loop(f'<physvol name="p">{PLACED}', **options), "j", last="2")
        + f'<physvol name="after">{PLACED}'
    )
    builder = scene_builder(path)
    completeness = builder.build()["meta"]["completeness"]
    (diagnostic,) = builder.scene.diagnostics.values()
    assert (diagnostic.code, diagnostic.severity) == ("unsupported-loop", "error")
    assert reason in diagnostic.message
    # The nest is left out completely, and the summary says so.
    assert completeness["unexpandedConstructs"] == {"loop": 1}
    assert completeness["knownPlacementsIsLowerBound"]
    assert not completeness["complete"]
    assert positions(path) == {"after": (70, 2, 0)}
    assert (
        cli.main([str(path), "--backend", "python", "--validate-only", "--strict"]) == 5
    )


def test_a_loop_in_an_assembly_is_reported_as_geant4_ignores_it(write_loop):
    path = write_loop(
        '<physvol name="a"><volumeref ref="group"/></physvol>',
        structure=f"""<assembly name="group">
        {loop(f'<physvol name="p">{PLACED}')}</assembly>""",
    )
    builder = scene_builder(path)
    completeness = builder.build()["meta"]["completeness"]
    assert codes(builder) == {"unsupported-loop"}
    assert completeness["unexpandedConstructs"] == {"loop": 1}


def test_lazy_gltf_and_diff_see_the_copies(write_loop, tmp_path):
    three = write_loop(loop(f'<physvol name="p[i]">{PLACED}'))
    four = write_loop(loop(f'<physvol name="p[i]">{PLACED}', last="n+1"))
    lazy = lazy_builder(three)
    lazy.build_chunks()
    assert lazy.completeness() == scene_builder(three).build()["meta"]["completeness"]
    out = tmp_path / "loop.gltf"
    assert (
        cli.main(["--gltf", str(three), "--backend", "python", "--out", str(out)]) == 0
    )
    names = {node.get("name") for node in json.loads(out.read_text())["nodes"]}
    assert {"p_0", "p_1", "p_2"} <= names
    report = tmp_path / "diff.json"
    assert cli.main(["--diff", str(three), str(four), "--report", str(report)]) == 1
    result = json.loads(report.read_text())
    assert result["complete"]
    assert result["summary"]["added"] == 1


def test_a_diff_with_an_unexpanded_loop_is_incomplete(write_loop, tmp_path):
    path = write_loop(loop(f'<physvol name="p">{PLACED}', step="0"))
    report = tmp_path / "diff.json"
    cli.main(["--diff", str(path), str(path), "--report", str(report)])
    assert not json.loads(report.read_text())["complete"]


def test_loops_in_an_external_file_use_its_own_variables(write_loop, write_gdml):
    nested = write_loop(
        loop('<physvol name="p[i]"><volumeref ref="V[i]"/></physvol>', last="2"),
        solids=loop('<box name="s[i]" x="i" y="2" z="3" lunit="mm"/>'),
        structure=loop(
            '<volume name="V[i]"><materialref ref="G4_Si"/>'
            '<solidref ref="s[i]"/></volume>'
        ),
    )
    # Geant4 shares volume names across files, so the two worlds need their own.
    nested.write_text(nested.read_text().replace('"world"', '"nested"'))
    path = write_gdml(
        solids="",
        structure=f"""<volume name="world"><materialref ref="Galactic"/>
        <solidref ref="world_box"/><physvol name="file"><file name="{nested.name}"/>
        </physvol></volume>""",
    )
    assert set(positions(path)) == {"file", "file/p_0", "file/p_1"}
    builder = scene_builder(path)
    assert builder.build()["meta"]["objects"] == 2
    assert codes(builder) == set()
