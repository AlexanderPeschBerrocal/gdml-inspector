"""Names with an index that looks like an address are shown in full (#294)."""

import pytest

from gdml_inspector import compare, diff
from gdml_inspector import geometry as geometry_module
from gdml_inspector.api import Geometry
from gdml_inspector.semantic import build_model

from .helpers import hierarchy_nodes

ADDRESS = "0x55d0c8a3f2c0"


@pytest.mark.parametrize(
    "name, shown",
    {
        "cell10x20": "cell10x20",
        "cell_10xffff": "cell_10xffff",
        "cell_10x10000": "cell_1",
        f"cell{ADDRESS}": "cell",
        f"cell10x20{ADDRESS}": "cell10x20",
        f"cell{ADDRESS}[3]": "cell[3]",
        "cell0x20[3]": "cell0x20[3]",
        f"{ADDRESS[2:]}0x_left": f"{ADDRESS[2:]}0x_left",
    }.items(),
)
def test_shown_name(name, shown):
    assert geometry_module.shown_name(name) == shown
    path = geometry_module.shown_path(f"world{ADDRESS}/{name}/leaf0x7")
    assert path == f"world/{shown}/leaf0x7"


@pytest.fixture
def cells(write_gdml):
    def write(first, second):
        placed = "".join(
            f'<physvol name="{name}"><volumeref ref="leaf{ADDRESS}"/>'
            f'<position name="p{x}" x="{x}"/></physvol>'
            for name, x in (("cell10x10", first), ("cell10x20", second))
        )
        return write_gdml(
            solids='<box name="shape" x="2" y="4" z="6"/>',
            structure=f'<volume name="leaf{ADDRESS}"><materialref ref="G4_Si"/>'
            '<solidref ref="shape"/></volume><volume name="world">'
            '<materialref ref="Galactic"/><solidref ref="world_box"/>'
            f"{placed}</volume>",
        )

    return write


def test_a_comparison_names_the_changed_copy(cells, capsys):
    a, b = cells(0, 10), cells(0, 15)
    assert diff.main([str(a), str(b)]) == 1
    assert "world/cell10x20: translation" in capsys.readouterr().out
    report = diff.build_report(build_model(a), build_model(b))
    (item,) = compare.change_items(report, {}, {})
    assert item["path"] == "world/cell10x20"


def test_the_viewer_and_the_api_keep_the_index(cells):
    path = cells(0, 10)
    _scene, nodes = hierarchy_nodes(path)
    cells = [nodes[f"world/{name}"] for name in ("cell10x10", "cell10x20")]
    assert [node["semanticName"] for node in cells] == ["cell10x10", "cell10x20"]
    assert [node["semanticVolume"] for node in cells] == ["leaf", "leaf"]
    paths = [p.semantic_path for p in Geometry.load(path).placements]
    assert paths == ["world/cell10x10", "world/cell10x20"]
