"""The --compare page's command line and file contents; its camera link is
exercised in a browser by test_compare_browser.py."""

import json
import re

from gdml_inspector import cli, compare


def _panes(html):
    match = re.search(r"const PANES = (\{.*?\});\n", html, re.S)
    return json.loads(match.group(1))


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
    panes = _panes(html)
    assert set(panes) == {"a", "b"}
    for pane in panes.values():
        assert "const SCENE = " in pane
        assert "gdml-inspector:set-camera" in pane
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
    assert html.count("</script>") == 1
    assert "leaf<\\/script>" in _panes(html)["a"]


def test_missing_file_exits_2(example_gdml, tmp_path, capsys):
    missing = tmp_path / "missing.gdml"
    assert compare.main([str(example_gdml), str(missing)]) == 2
    assert "GDML file B not found" in capsys.readouterr().err
