"""Parts of a GDML file kept in other files as XML entities.

Which files load, and which daughters they give, was checked with Geant4 11.4.
"""

import hashlib
from xml.etree.ElementTree import ParseError

import pytest

from gdml_inspector import cli
from gdml_inspector.api import Geometry

from .helpers import scene_builder

LEAF = '<physvol name="{}"><volumeref ref="leaf"/></physvol>'
PLACE_FILE = '<physvol name="part"><file name="sub/part.gdml"/></physvol>'


def gdml(entities="", daughters="", materials="<materials/>"):
    return f"""<?xml version="1.0"?>
<!DOCTYPE gdml [{entities}]>
<gdml><define/>{materials}
<solids><box name="big" x="100" y="100" z="100"/><box name="s" x="10" y="10" z="10"/></solids>
<structure><volume name="leaf"><materialref ref="G4_Si"/><solidref ref="s"/></volume>
<volume name="W"><materialref ref="G4_AIR"/><solidref ref="big"/>{daughters}</volume>
</structure><setup name="Default" version="1.0"><world ref="W"/></setup></gdml>"""


def entity(name, file):
    return f'<!ENTITY {name} SYSTEM "{file}">'


@pytest.fixture
def load(tmp_path):
    def load(main, **options):
        path = tmp_path / "main.gdml"
        path.write_text(main, encoding="utf-8")
        geometry = Geometry.load(path, backend="python", **options)
        return (
            [p.path for p in geometry.placements],
            [(d.code, d.severity, d.message) for d in geometry.diagnostics],
        )

    return load


@pytest.mark.parametrize(
    "file, system",
    [
        ("part.xml", "part.xml"),
        ("sub/part.xml", "sub/part.xml"),
        ("a b.xml", "a b.xml"),
        ("a b.xml", "a%20b.xml"),
    ],
)
def test_an_entity_stands_for_the_contents_of_its_file(load, tmp_path, file, system):
    path = tmp_path / file
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>' + LEAF.format("a") + LEAF.format("b"),
        encoding="utf-8",
    )
    main = gdml(entity("parts", system), "&parts;" + LEAF.format("c"))
    assert load(main) == (["W/a", "W/b", "W/c"], [])


def test_entities_used_inside_an_entity_file(load, tmp_path):
    (tmp_path / "outer.xml").write_text("&inner;&name;", encoding="utf-8")
    (tmp_path / "inner.xml").write_text(LEAF.format("a"), encoding="utf-8")
    entities = entity("outer", "outer.xml") + entity("inner", "inner.xml")
    entities += "<!ENTITY name '" + LEAF.format("b") + "'>"
    assert load(gdml(entities, "&outer;")) == (["W/a", "W/b"], [])


@pytest.mark.parametrize(
    "system, reason",
    [
        ("absent.xml", "missing file"),
        ("../outside.xml", "expected a relative file"),
        ("/etc/hostname", "expected a relative file"),
        ("file:///etc/hostname", "expected a relative file"),
        ("http://127.0.0.1:9/part.xml", "expected a relative file"),
        ("link.xml", "expected a relative file"),
    ],
)
def test_a_file_that_cannot_be_used_is_reported(tmp_path, system, reason):
    directory = tmp_path / "input"
    directory.mkdir()
    outside = tmp_path / "outside.xml"
    outside.write_text(LEAF.format("secret"), encoding="utf-8")
    try:
        (directory / "link.xml").symlink_to(outside)
    except OSError:
        pytest.skip("cannot make symbolic links here")
    path = directory / "main.gdml"
    path.write_text(gdml(entity("p", system), "&p;" + LEAF.format("a")), "utf-8")
    geometry = Geometry.load(path, backend="python")
    assert [p.path for p in geometry.placements] == ["W/a"]
    (diagnostic,) = geometry.diagnostics
    assert (diagnostic.code, diagnostic.severity) == ("external-file", "error")
    assert reason in diagnostic.message
    assert "/etc" not in diagnostic.message and str(tmp_path) not in diagnostic.message


def test_an_unused_entity_needs_no_file(load):
    assert load(gdml(entity("p", "absent.xml"), LEAF.format("a"))) == (["W/a"], [])


def test_a_missing_section_names_the_missing_file(load):
    main = gdml(entity("solids", "solids.xml"))
    start, end = main.index("<solids>"), main.index("</solids>") + len("</solids>")
    with pytest.raises(ValueError, match=r"<solids>.*'solids\.xml'.*missing file"):
        load(main[:start] + "&solids;" + main[end:])


@pytest.mark.parametrize(
    "files, message",
    [
        ({"a.xml": "&a;"}, "a.xml: recursive entity reference"),
        ({"a.xml": "&b;", "b.xml": "&a;"}, "b.xml: recursive entity reference"),
        ({"a.xml": "\n<physvol>"}, "a.xml: .*line 2"),
        ({"a.xml": "\n &nope;"}, "a.xml: undefined entity &nope;: line 2, column 1"),
    ],
)
def test_errors_name_the_entity_file(load, tmp_path, files, message):
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    with pytest.raises(ParseError, match=message):
        load(gdml(entity("a", "a.xml") + entity("b", "b.xml"), "&a;"))


def test_two_entities_for_the_same_file_cannot_hide_a_cycle(load, tmp_path):
    (tmp_path / "a.xml").write_text("&b;", encoding="utf-8")
    with pytest.raises(ParseError, match="recursive entity reference"):
        load(gdml(entity("a", "a.xml") + entity("b", "a.xml"), "&a;"))


def test_an_undeclared_entity_keeps_its_message(load):
    with pytest.raises(ParseError, match="^undefined entity &nope;: line"):
        load(gdml("", "&nope;"))


def test_repeated_entities_cannot_exhaust_the_memory(load, tmp_path):
    (tmp_path / "big.xml").write_text(" " * 100_000 + LEAF.format("a"), "utf-8")
    entities = entity("e0", "big.xml")
    for level in range(1, 9):
        entities += f'<!ENTITY e{level} "{f"&e{level - 1};" * 10}">'
    with pytest.raises(ParseError, match="amplification"):
        load(gdml(entities, "&e8;"))


def test_entities_of_an_external_gdml_file(load, tmp_path):
    """They are relative to that file and may lie elsewhere in the main file's
    directory. Materials from them count as defined."""
    sub = tmp_path / "sub"
    sub.mkdir()
    materials = (
        '<materials><material name="M" Z="14"><D value="2"/><atom value="28"/>'
        "</material></materials>"
    )
    (tmp_path / "materials.xml").write_text(materials, encoding="utf-8")
    (sub / "near.xml").write_text(LEAF.format("a"), encoding="utf-8")
    part = gdml(
        entity("m", "../materials.xml") + entity("near", "near.xml"), "&near;", "&m;"
    ).replace('"G4_Si"', '"M"')
    part = part.replace('"leaf"', '"part_leaf"').replace('"W"', '"part_W"')
    (sub / "part.gdml").write_text(part, encoding="utf-8")
    (sub / "near.xml").write_text(
        LEAF.format("a").replace("leaf", "part_leaf"), encoding="utf-8"
    )
    paths, diagnostics = load(gdml("", PLACE_FILE))
    assert paths == ["W/part/a"]
    assert [d for d in diagnostics if d[0] != "duplicate-definition"] == []


@pytest.mark.parametrize("redact", [True, False])
def test_entity_files_are_listed_with_their_digest(tmp_path, redact):
    text = LEAF.format("a")
    (tmp_path / "part.xml").write_text(text, encoding="utf-8")
    path = tmp_path / "main.gdml"
    path.write_text(gdml(entity("p", "part.xml"), "&p;&p;"), encoding="utf-8")
    builder = scene_builder(path)
    builder.redact_paths = redact
    (listed,) = builder.build()["meta"]["provenance"]["input"]["dependencies"]
    assert listed["file"] == "part.xml"
    assert listed["sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert ("path" in listed) == (not redact)


def test_the_command_line_draws_the_rest_and_fails_only_when_strict(tmp_path, capsys):
    path = tmp_path / "main.gdml"
    path.write_text(gdml(entity("p", "absent.xml"), "&p;" + LEAF.format("a")), "utf-8")
    arguments = [str(path), "--backend", "python", "--out", str(tmp_path / "v.html")]
    assert cli.main(arguments) == 0
    assert "Cannot read 'absent.xml'" in capsys.readouterr().out
    assert cli.main([*arguments, "--strict"]) != 0
