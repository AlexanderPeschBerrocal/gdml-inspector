"""Which <setup> names the world (#198).

The expected worlds were checked with Geant4 11.4: ``GetWorldVolume()`` and external
files without ``volname`` use the setup named Default, or the only one there is.
"""

import json
import re

import pytest

from gdml_inspector import cli, diff, geometry, lazy
from gdml_inspector.api import Geometry
from gdml_inspector.semantic import build_model

BUILD = ["--backend", "python", "--quality", "fast"]


def setup(name, *worlds):
    refs = "".join(f'<world ref="{world}"/>' for world in worlds)
    return f'<setup name="{name}" version="1.0">{refs}</setup>'


DEFAULT = setup("Default", "one")
TEST = setup("Test", "two")
NO_WORLD = setup("Default")

# Setups, the world, and the code of the diagnostic. With "missing-setup", Geant4
# finds no world.
CASES = {
    "default first": (DEFAULT + TEST, "one", "several-worlds"),
    "default last": (TEST + DEFAULT, "one", "several-worlds"),
    "one": (DEFAULT, "one", None),
    "one with another name": (TEST, "two", None),
    "one without a name": ('<setup><world ref="two"/></setup>', "two", None),
    "no default": (TEST + setup("B", "one"), "two", "missing-setup"),
    "two defaults": (DEFAULT + setup("Default", "two"), "two", "several-worlds"),
    "one name twice": (setup("A", "one") + setup("A", "two"), "two", "several-worlds"),
    "two worlds": (setup("Default", "one", "two"), "two", "several-worlds"),
    "same world": (setup("Test", "one") + DEFAULT, "one", None),
    "same world, no default": (
        setup("A", "two") + setup("B", "two"),
        "two",
        "missing-setup",
    ),
    # Setups without a world do not count.
    "default without world": (NO_WORLD + TEST, "two", None),
    "default without world, two others": (
        NO_WORLD + TEST + setup("B", "one"),
        "two",
        "missing-setup",
    ),
    "other without world": (setup("A") + DEFAULT, "one", None),
    "default again without world": (DEFAULT + NO_WORLD, "one", None),
    # The name must be exactly "Default".
    "address": (TEST + setup("Default0x7f00", "one"), "two", "missing-setup"),
    "lower case": (TEST + setup("default", "one"), "two", "missing-setup"),
}


def volume(name, daughters=""):
    return (
        f'<volume name="{name}"><materialref ref="G4_AIR"/>'
        f'<solidref ref="{name}_box"/>{daughters}</volume>'
    )


@pytest.fixture
def write(tmp_path):
    """A file with the possible worlds "one", "two" and "last", which are boxes of
    1, 2 and 3 mm."""

    def write(setups, name="main"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        solids = "".join(
            f'<box name="{world}_box" x="{size}" y="{size}" z="{size}"/>'
            for size, world in enumerate(("one", "two", "last"), 1)
        )
        path = tmp_path / f"{name}.gdml"
        path.write_text(
            f"<gdml><define/><materials/><solids>{solids}</solids><structure>"
            f"{volume('one')}{volume('two')}{volume('last')}</structure>{setups}</gdml>",
            encoding="utf-8",
        )
        return path

    return write


@pytest.fixture
def write_main(tmp_path):
    """A file that places part.gdml."""

    def write_main(attributes=""):
        file = f'<physvol name="placed"><file name="part.gdml" {attributes}/></physvol>'
        path = tmp_path / "main.gdml"
        path.write_text(
            '<gdml><define/><materials/><solids><box name="world_box" x="9" y="9" '
            f'z="9"/></solids><structure>{volume("world", file)}</structure>'
            f"{setup('Default', 'world')}</gdml>",
            encoding="utf-8",
        )
        return path

    return write_main


def check(path, world, code, file):
    geometry = Geometry.load(path, backend="python")
    (placement,) = geometry.placements
    size = {"one": 1, "two": 2, "last": 3}[world]
    bounds = geometry.bounds
    assert bounds.max == pytest.approx((size / 2,) * 3)
    assert placement.path.split("::")[-1].split("/")[-1] in {world, "placed"}
    found = [(d.code, d.severity, d.identifier) for d in geometry.diagnostics]
    assert found == ([(code, "warning", file)] if code else [])


@pytest.mark.parametrize("setups, world, code", CASES.values(), ids=CASES)
def test_the_world_of_the_main_file(write, setups, world, code):
    check(write(setups), world, code, "main.gdml")


@pytest.mark.parametrize("setups, world, code", CASES.values(), ids=CASES)
def test_the_world_of_an_external_file(write, write_main, setups, world, code):
    write(setups, "part")
    check(write_main(), world, code, "part.gdml")
    check(write_main('volname="last"'), "last", None, "part.gdml")


def test_the_messages_name_the_used_setup_and_the_others(write, write_main):
    write(TEST + DEFAULT, "part")
    (diagnostic,) = Geometry.load(write_main(), backend="python").diagnostics
    assert diagnostic.message == (
        "part.gdml names several worlds in <setup>; using 'one' from setup 'Default', "
        "as Geant4 does by default. Not used: 'two' from 'Test'."
    )
    many = "".join(setup(f"S{i}", "one") for i in range(9))
    (diagnostic,) = Geometry.load(write(many), backend="python").diagnostics
    assert diagnostic.message == (
        "main.gdml has several setups, but none is named 'Default'; using 'one' from "
        "setup 'S0'. Not used: 'one' from 'S1', 'one' from 'S2', 'one' from 'S3', "
        "'one' from 'S4', 'one' from 'S5', 3 more. Geant4 finds no world in this file "
        "by default."
    )


def test_external_files_with_the_same_name_have_a_message_each(
    write, write_main, tmp_path
):
    write(DEFAULT, "part")
    write(TEST + DEFAULT, "a/part")
    write(DEFAULT + setup("Default", "two"), "b/part")
    write("", "c/part")
    write("", "d/part")
    files = "".join(
        f'<physvol name="{folder}{i}"><file name="{folder}/part.gdml"/></physvol>'
        for folder in "abcd"
        for i in range(2)
    )
    path = write_main()
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("</volume>", f"{files}</volume>"), "utf-8")
    several = {
        "a/part.gdml": "using 'one' from setup 'Default'",
        "b/part.gdml": "using 'two' from setup 'Default'",
    }
    missing = {
        f"{folder}/part.gdml": "using the last volume, 'last'" for folder in "cd"
    }
    expected = several | missing
    geometry = Geometry.load(path, backend="python")
    found = {d.identifier: d for d in geometry.diagnostics if d.construct == "setup"}
    assert found.keys() == expected.keys()
    for name, used in expected.items():
        assert found[name].count == 1  # not one per placement
        assert found[name].message.startswith(f"{name} ")
        assert used in found[name].message
    report = compare(path, path)
    for source in "AB":
        texts = [f"Source {source}: {d.message}" for d in found.values()]
        assert set(texts) <= set(report["limitations"])
        reasons = {t for t in report["incompleteReasons"] if t in texts}
        assert reasons == {t for t in texts if "has no <setup>" in t}
    # --redact-paths keeps these names, which are never absolute paths.
    page, saved = tmp_path / "v.html", tmp_path / "report.json"
    args = [str(path), *BUILD, "--out", str(page), "--redact-paths"]
    assert cli.main([*args, "--report", str(saved)]) == 0
    diagnostics = json.loads(saved.read_text())
    names = {d["identifier"] for d in diagnostics if d["construct"] == "setup"}
    assert names == set(expected)
    assert str(tmp_path) not in page.read_text(encoding="utf-8")


def test_worlds_that_differ_only_in_the_address_are_named_in_full(write, write_main):
    """The address is left out otherwise."""
    setups = (
        setup("T", "W0x7f01") + setup("U", "two0x7f03") + setup("Default", "W0x7f02")
    )
    volumes = {"one": "W0x7f01", "two": "two0x7f03", "last": "W0x7f02"}
    for name, external in (("main", False), ("part", True)):
        path = write(setups, name)
        text = path.read_text(encoding="utf-8")
        for old, new in volumes.items():
            text = text.replace(f'volume name="{old}"', f'volume name="{new}"')
        path.write_text(text, encoding="utf-8")
        if external:
            path = write_main()
        (diagnostic,) = Geometry.load(path, backend="python").diagnostics
        assert "using 'W0x7f02' from setup 'Default'" in diagnostic.message
        assert "Not used: 'W0x7f01' from 'T', 'two' from 'U'." in diagnostic.message


# --- Exports ---


def exported_world(mode, path, out):
    if mode == "--gltf":
        assert cli.main([mode, str(path), *BUILD, "--out", str(out / "v.gltf")]) == 0
        return json.loads((out / "v.gltf").read_text())["nodes"][0]["name"]
    report = out / "report.json"
    options = ["--report", str(report), "--report-format", "full"]
    args = [mode] if mode else []
    args += [str(path), *BUILD, "--out", str(out / "v.html"), *options]
    assert cli.main(args) == 0
    codes = [d["code"] for d in json.loads(report.read_text())["diagnostics"]]
    assert codes == ["several-worlds"]
    if mode:
        return lazy.read_existing_manifest(out / "v.html")["world"]
    page = (out / "v.html").read_text(encoding="utf-8")
    (world,) = re.findall(r'"world": ?"(\w+)"', page)
    return world


@pytest.mark.parametrize("mode", ["", "--lazy", "--gltf"])
def test_every_export_uses_the_default_setup(write, tmp_path, capsys, mode):
    assert exported_world(mode, write(TEST + DEFAULT), tmp_path) == "one"
    assert "using 'one' from setup 'Default'" in capsys.readouterr().out


OTHERS = "; other worlds in <setup>: 'two' from 'Test'"
MISSING = {
    "unknown": (
        TEST + setup("Default", "nowhere"),
        f"World volume 'nowhere' of setup 'Default' was not found{OTHERS}",
    ),
    "empty": (
        TEST + setup("Default", ""),
        f"Setup 'Default' does not say which volume is the world{OTHERS}",
    ),
    "only": (setup("A", "zzz"), "World volume 'zzz' of setup 'A' was not found"),
}


@pytest.mark.parametrize("setups, message", MISSING.values(), ids=MISSING)
@pytest.mark.parametrize("mode", ["", "--lazy", "--gltf", "--validate-only", "--diff"])
def test_a_world_that_does_not_exist_stops_every_mode(
    write, tmp_path, capsys, mode, setups, message
):
    """As in Geant4. The other setup is not taken instead."""
    path = str(write(setups))
    out = tmp_path / ("v.glb" if mode == "--gltf" else "v.html")
    args = [mode] if mode else []
    args += [path, path] if mode == "--diff" else [path, *BUILD, "--out", str(out)]
    assert cli.main(args) == (2 if mode == "--diff" else 1)
    assert capsys.readouterr().err.strip() == f"gdml-inspector: {message}."
    assert not out.exists()


@pytest.mark.parametrize("setups, message", MISSING.values(), ids=MISSING)
def test_a_world_of_an_external_file_that_does_not_exist(
    write, write_main, setups, message
):
    write(setups, "part")
    diagnostics = Geometry.load(write_main(), backend="python").diagnostics
    # Not also the warning that a world is used.
    (diagnostic,) = diagnostics
    assert diagnostic.code == "external-file"
    assert diagnostic.message.endswith(f": {message}")


@pytest.fixture
def write_files(write_main):
    """main.gdml, or another file, that places these files without a name."""

    def write_files(*names, main="main.gdml"):
        path = write_main()
        text = path.read_text(encoding="utf-8")
        placed = "".join(f'<physvol><file name="{n}"/></physvol>' for n in names)
        text = re.sub("<physvol.*</physvol>", lambda _: placed, text)
        path = path.parent / main
        path.write_text(text, encoding="utf-8")
        return path

    return write_files


def test_errors_name_external_files_by_their_path(write, write_files, tmp_path):
    write(setup("A", "x"), "a/part")
    write(setup("A", "y"), "b/part")
    (tmp_path / "c").mkdir()
    names = ["a/part.gdml", "b/part.gdml", "c/part.gdml"]
    # Folders that are not in the input directory are not shown.
    names += ["../part.gdml", str(tmp_path.parent / "part.gdml")]
    names += ["file:///home/private/part.gdml", "C:\\private\\part.gdml", "."]
    diagnostics = Geometry.load(write_files(*names), backend="python").diagnostics
    assert [(d.identifier, d.count) for d in diagnostics] == [
        ("world/a/part.gdml", 1),
        ("world/b/part.gdml", 1),
        ("world/c/part.gdml", 1),
        ("world/part.gdml", 4),
        ("world/", 1),
    ]
    assert "private" not in str(diagnostics)
    assert str(tmp_path.parent) not in str(diagnostics)
    for diagnostic, reason in zip(
        diagnostics,
        ("'x'", "'y'", "missing file", "a relative file", "missing file"),
        strict=True,
    ):
        assert reason in diagnostic.message
        file = diagnostic.identifier.removeprefix("world/")
        assert f"Cannot expand file {file!r} in" in diagnostic.message


def test_a_linked_main_file_with_the_name_of_an_external_file(
    write, write_files, tmp_path
):
    write(TEST + DEFAULT, "real/part")
    main = write_files("part.gdml", main="real/main.gdml")
    text = main.read_text(encoding="utf-8")
    main.write_text(text.replace("<setup", f"{TEST}<setup"), encoding="utf-8")
    link = tmp_path / "part.gdml"
    try:
        link.symlink_to(main)
    except OSError:
        pytest.skip("no symbolic links")
    diagnostics = Geometry.load(link, backend="python").diagnostics
    messages = [d.message for d in diagnostics if d.construct == "setup"]
    assert len(messages) == 2
    assert messages[0].startswith("part.gdml names several worlds")
    assert "using 'world' from" in messages[0]
    assert messages[1].startswith("part.gdml (external file) names several worlds")
    assert "using 'one' from" in messages[1]


def test_a_setup_with_an_empty_world_is_not_another_world(write, write_main):
    empty = setup("Test", "")
    for setups in (empty + DEFAULT, setup("Default", "", "one")):
        check(write(setups), "one", None, "main.gdml")
        write(setups, "part")
        check(write_main(), "one", None, "part.gdml")
    # Geant4 still counts it as a second setup.
    path = write(setup("A", "one") + empty)
    (diagnostic,) = Geometry.load(path, backend="python").diagnostics
    assert diagnostic.message == (
        "main.gdml has several setups, but none is named 'Default'; using 'one' from "
        "setup 'A'. Geant4 finds no world in this file by default."
    )


@pytest.mark.parametrize("default", ["one", "nowhere"])
def test_messages_about_many_setups_take_little_work(
    write, write_files, monkeypatch, default
):
    """The names are looked at once per file, not for each setup or placement."""
    setups = "".join(setup(f"S{i}", f"w{i}") for i in range(300))
    write(setups + setup("Default", default), "part")
    path = write_files(*["part.gdml"] * 20)
    calls = 0
    semantic_name = geometry.semantic_name

    def counted(name):
        nonlocal calls
        calls += 1
        return semantic_name(name)

    monkeypatch.setattr(geometry, "semantic_name", counted)
    diagnostics = Geometry.load(path, backend="python").diagnostics
    assert "295 more" in diagnostics[0].message
    assert calls < 1000


def test_the_pyg4ometry_backend_reads_the_same_setup(write):
    pytest.importorskip("pyg4ometry")
    # Its reader fails on a first setup without a world and on an unknown world.
    for other in (TEST, setup("Test"), setup("Test", "nowhere")):
        geometry = Geometry.load(write(other + DEFAULT), backend="pyg4ometry")
        assert geometry.bounds.max == pytest.approx((0.5,) * 3)
        codes = {d.code for d in geometry.diagnostics}
        assert "pyg4ometry-fallback" not in codes


# --- Comparisons ---


def compare(a, b):
    return diff.build_report(build_model(a), build_model(b))


def test_a_comparison_uses_the_default_setup_and_names_it(write, tmp_path, capsys):
    several, single = write(TEST + DEFAULT, "a"), write(DEFAULT, "b")
    report = compare(several, single)
    assert report["summary"]["unchanged"] == 1
    assert report["complete"] is True
    (text,) = [t for t in report["limitations"] if "setup" in t]
    assert text.startswith("Source A: a.gdml names several worlds in <setup>; using")
    assert cli.main(["--diff", str(several), str(single)]) == 0
    assert text in capsys.readouterr().out
    page = tmp_path / "v.html"
    args = ["--compare", str(several), str(single), *BUILD, "--out", str(page)]
    assert cli.main(args) == 0
    assert "using 'one' from setup 'Default'" in capsys.readouterr().out
    assert "a.gdml names several worlds in" in page.read_text(encoding="utf-8")


def test_another_default_world_is_a_difference(write):
    before = write(TEST + DEFAULT, "a")
    after = write(TEST + setup("Default", "two"), "b")
    report = compare(before, after)
    assert [o["path"] for o in report["removed"]] == ["one"]
    assert [o["path"] for o in report["added"]] == ["two"]


def test_a_comparison_without_a_default_setup_is_incomplete(write):
    path = write(TEST + setup("B", "one"))
    report = compare(path, path)
    assert report["complete"] is False
    assert "none is named 'Default'" in report["incompleteReasons"][0]
