"""Portable HTML/resource regressions retained from the initial extraction."""

import json

import pytest

from gdml_inspector import cli
from gdml_inspector._assets import embed_json, embed_script


def test_single_file_export_from_different_working_directory(
    tmp_path, monkeypatch, example_gdml
):
    monkeypatch.chdir(tmp_path)
    output = tmp_path / "nested" / "viewer.html"
    assert (
        cli.main([str(example_gdml), "--backend", "python", "--out", str(output)]) == 0
    )
    document = output.read_text()
    embedded = document.split("const SCENE = ", 1)[1].split(";\nconst HIERARCHY =", 1)[
        0
    ]
    assert json.loads(embedded)["meta"]["objects"] == 5
    assert "GDML Inspector" in document
    assert "__SCENE__" not in document
    assert "__HIERARCHY__" not in document
    assert "<script src=" not in document


@pytest.mark.parametrize("mode", [[], ["--lazy"]])
def test_embedded_gdml_names_cannot_close_script(tmp_path, mode, example_gdml):
    source = tmp_path / "escape.gdml"
    source.write_text(example_gdml.read_text().replace("G4_Si", "&lt;/script&gt;"))
    output = tmp_path / "escape.html"
    assert (
        cli.main([*mode, str(source), "--backend", "python", "--out", str(output)]) == 0
    )
    document = output.read_text()
    assert document.count("</script>") == (2 if "--lazy" in mode else 1)
    assert "\\u003c/script>" in document


@pytest.mark.parametrize("mode", [[], ["--lazy"]])
def test_no_template_token_is_left_unreplaced(tmp_path, mode, example_gdml):
    import re

    output = tmp_path / "viewer.html"
    args = [*mode, str(example_gdml), "--backend", "python", "--out", str(output)]
    assert cli.main(args) == 0
    document = output.read_text()
    assert re.findall(r"__[A-Z][A-Z_]*__", document) == []
    assert "function clipDiscard" not in document  # lives inside a GLSL string
    assert "bool clipDiscard(vec3 p)" in document
    assert document.count("</script>") == (2 if "--lazy" in mode else 1)


def test_embedded_json_has_no_markup_and_keeps_its_value():
    value = {"a</script>": "<!--<script>", "b": ["\u2028", "&<"]}
    text = embed_json(value)
    assert "<" not in text and "\u2028" not in text
    assert json.loads(text) == value


def test_embedded_script_keeps_proto_as_an_ordinary_key():
    assert embed_script({"__proto__": {"__proto__": 1}, "a": "__proto__"}) == (
        '{["__proto__"]:{["__proto__"]:1},"a":"__proto__"}'
    )
    # The same characters inside a string or a longer key stay as they are.
    for value in ({'x"__proto__': 1}, ['"__proto__":'], ["</script>"]):
        assert embed_script(value) == embed_json(value)
