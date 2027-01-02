"""The --compare page's command line and file contents; its camera link is
exercised in a browser by test_compare_browser.py."""

import json
import re

from gdml_inspector import cli, compare


def _inputs(html):
    """The two scenes the page carries, as its script parses them."""
    return {
        key: json.loads(
            re.search(
                rf'<script type="application/json" id="input{key.upper()}">(.*?)</script>',
                html,
                re.S,
            ).group(1)
        )
        for key in ("a", "b")
    }


def _pane_html(html):
    return json.loads(re.search(r"const PANE_HTML = (\".*?\");\n", html).group(1))


def test_writes_one_page_embedding_both_viewers(example_gdml, tmp_path, capsys):
    out = tmp_path / "compare.html"
    code = cli.main(
        [
            "--compare",
            str(example_gdml),
            str(example_gdml),
            "--backend",
            "python",
            "--out",
            str(out),
        ]
    )
    assert code == 0
    html = out.read_text(encoding="utf-8")
    inputs = _inputs(html)
    for side in inputs.values():
        assert set(side) == {"scene", "hierarchy", "solids"}
        assert side["scene"]["meta"]["sourceFile"] == "detector.gdml"
    # One viewer template, reading its scene from the page: the scenes are
    # not embedded a second time.
    pane = _pane_html(html)
    assert "const SCENE = window.parent.compareInput(" in pane
    assert "gdml-inspector:set-camera" in pane
    assert '"positions"' not in pane
    # Same file name on both sides: the labels say which is which.
    assert "A: detector.gdml" in html and "B: detector.gdml" in html
    assert "Wrote" in capsys.readouterr().out


def test_embedded_viewers_cannot_close_the_script_element(tmp_path, write_gdml):
    path = write_gdml(
        solids='<box name="shape" x="1" y="1" z="1"/>',
        structure="""
<volume name="leaf&lt;/script&gt;"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf&lt;/script&gt;"/></physvol>
</volume>""",
    )
    out = tmp_path / "compare.html"
    assert (
        compare.main([str(path), str(path), "--backend", "python", "--out", str(out)])
        == 0
    )
    html = out.read_text(encoding="utf-8")
    # Only the page's own four script elements close (two scene blocks,
    # overlay.js and the page script); the name survives parsing.
    assert html.count("</script>") == 4
    assert "leaf\\u003c/script>" in html
    names = {o["volume"] for o in _inputs(html)["a"]["scene"]["objects"]}
    assert names == {"leaf</script>"}


def test_missing_file_exits_2(example_gdml, tmp_path, capsys):
    missing = tmp_path / "missing.gdml"
    assert compare.main([str(example_gdml), str(missing)]) == 2
    assert "GDML file B not found" in capsys.readouterr().err


def test_change_items_carry_paths_and_drawn_bounds_per_side():
    report = {
        "added": [{"path": "w/new", "material": "Si", "solidType": "box"}],
        "removed": [{"path": "w/old", "material": "Si", "solidType": "box"}],
        "changed": [
            {"pathA": "w/c0x10a40", "pathB": "w/c0x10a80", "semanticPath": "w/c"}
        ],
        "uncomparable": [],
        "ambiguous": [
            {"semanticPath": "w/rep", "pathsA": ["w/rep", "w/rep"], "pathsB": ["w/rep"]}
        ],
    }
    boxes_a = {"w/old": [0, 0, 0, 1, 1, 1], "w/c0x10a40": [0, 0, 0, 2, 2, 2]}
    boxes_b = {"w/new": [5, 5, 5, 6, 6, 6], "w/rep": [1, 1, 1, 3, 3, 3]}
    items = {
        item["path"]: item for item in compare.change_items(report, boxes_a, boxes_b)
    }
    assert items["w/new"]["status"] == "added"
    assert (items["w/new"]["pathsA"], items["w/new"]["boxA"]) == ([], None)
    assert items["w/new"]["boxB"] == [5, 5, 5, 6, 6, 6]
    assert items["w/old"]["boxB"] is None
    # A container or budget-cut placement is listed but has no drawn box.
    assert items["w/c"]["boxA"] == [0, 0, 0, 2, 2, 2] and items["w/c"]["boxB"] is None
    assert items["w/rep"]["status"] == "ambiguous"
    assert items["w/rep"]["pathsA"] == ["w/rep", "w/rep"]


def test_page_embeds_the_comparison_of_both_files(write_gdml, tmp_path, capsys):
    leaf = """
<volume name="leaf"><materialref ref="{m}"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol></volume>"""
    solid = '<box name="shape" x="1" y="1" z="1"/>'
    path_a = write_gdml(solids=solid, structure=leaf.format(m="G4_Si"))
    path_b = write_gdml(solids=solid, structure=leaf.format(m="Galactic"))
    out = tmp_path / "compare.html"
    assert (
        compare.main(
            [str(path_a), str(path_b), "--backend", "python", "--out", str(out)]
        )
        == 0
    )
    assert "1 changed" in capsys.readouterr().out
    html = out.read_text(encoding="utf-8")
    report = json.loads(re.search(r"const REPORT = (\{.*?\});\n", html).group(1))
    changes = json.loads(re.search(r"const CHANGES = (\[.*?\]);\n", html).group(1))
    assert report["summary"]["changed"] == 1 and report["complete"] is True
    assert report["digestA"].startswith("sha256:")
    (item,) = changes
    assert item["status"] == "changed" and item["path"] == "world/placed"
    assert item["detail"]["material"]["to"] == "Galactic"
