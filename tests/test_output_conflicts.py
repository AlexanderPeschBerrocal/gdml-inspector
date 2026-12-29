"""An export never writes over its own input or over another of its outputs."""

import json
import os
import shutil

import pytest

from gdml_inspector import cli, gltf

MAIN = """<?xml version="1.0"?>
<!DOCTYPE gdml [<!ENTITY parts SYSTEM "parts.xml">]>
<gdml><define/><materials/>
<solids><box name="big" x="100" y="100" z="100"/><box name="s" x="10" y="10" z="10"/></solids>
<structure><volume name="leaf"><materialref ref="G4_Si"/><solidref ref="s"/></volume>
<volume name="W"><materialref ref="G4_AIR"/><solidref ref="big"/>&parts;
<physvol name="b"><file name="broken.gdml"/></physvol></volume>
</structure><setup name="Default" version="1.0"><world ref="W"/></setup></gdml>"""
PARTS = (
    '<physvol name="a"><volumeref ref="leaf"/></physvol>'
    '<physvol name="p"><file name="sub/part.gdml"/></physvol>'
)
PART = """<gdml><define/><materials/><solids><box name="q" x="1" y="1" z="1"/></solids>
<structure><volume name="Q"><materialref ref="G4_Si"/><solidref ref="q"/></volume></structure>
<setup name="Default" version="1.0"><world ref="Q"/></setup></gdml>"""

VIEW = {"format": "gdml-inspector-view", "version": 1, "viewer": "lazy"}
RULES = {"version": 1, "rules": [{"match": {"name": "a"}, "subsystem": "A"}]}


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """The working directory, holding GDML files with every kind of dependency."""
    path = tmp_path / "work"
    (path / "sub").mkdir(parents=True)
    (path / "in.gdml").write_text(MAIN, encoding="utf-8")
    (path / "b.gdml").write_text(PART, encoding="utf-8")
    (path / "parts.xml").write_text(PARTS, encoding="utf-8")
    (path / "sub" / "part.gdml").write_text(PART, encoding="utf-8")
    (path / "broken.gdml").write_text("<gdml>", encoding="utf-8")
    (path / "view.json").write_text(json.dumps(VIEW), encoding="utf-8")
    (path / "rules.json").write_text(json.dumps(RULES), encoding="utf-8")
    monkeypatch.chdir(path)
    return path


def snapshot(folder):
    return {
        str(path.relative_to(folder)): path.read_bytes() if path.is_file() else None
        for path in folder.rglob("*")
    }


@pytest.fixture
def refused(folder, capsys):
    def check(command, *mentions):
        before = snapshot(folder)
        capsys.readouterr()
        assert cli.main(command.split()) == 2
        printed = capsys.readouterr()
        assert snapshot(folder) == before
        assert "Wrote" not in printed.out
        assert "nothing was written" in printed.err
        for text in mentions:
            assert text in printed.err

    return check


@pytest.mark.parametrize(
    "command",
    [
        "in.gdml --out {}",
        "in.gdml --out new/v.html --report {}",
        "in.gdml --validate-only --report {}",
        "--lazy in.gdml --out {}",
        "--lazy in.gdml --out new/v.html --report {}",
        "--lazy in.gdml --out new/v.html --bundle {}",
        "--lazy in.gdml --validate-only --report {}",
        "--diff in.gdml b.gdml --report {}",
        "--diff b.gdml in.gdml --report {}",
        "--compare in.gdml b.gdml --out {}",
        "--compare b.gdml in.gdml --out {}",
        "--gltf in.gdml --out new/g.glb --report {}",
        "--gltf in.gdml --out new/g.gltf --report {}",
    ],
)
@pytest.mark.parametrize(
    "file", ["in.gdml", "parts.xml", "sub/part.gdml", "broken.gdml"]
)
def test_an_output_cannot_replace_a_file_that_is_read(refused, command, file):
    refused(command.format(file), file)


@pytest.mark.parametrize(
    "command, file",
    [
        ("in.gdml --view-state view.json --out view.json", "--view-state"),
        ("--lazy in.gdml --view-state view.json --report view.json", "--view-state"),
        (
            "--lazy in.gdml --grouping-rules rules.json --out v.html --report rules.json",
            "--grouping-rules",
        ),
    ],
)
def test_option_files_are_inputs_too(refused, command, file):
    refused(command, file)


@pytest.mark.parametrize("name", ["./sub/../in.gdml", "absolute", "link", "hard"])
def test_other_names_of_the_input(refused, folder, name):
    if name == "absolute":
        name = str(folder / "in.gdml")
    elif name == "link":
        os.symlink("in.gdml", folder / name)
    elif name == "hard":
        os.link(folder / "in.gdml", folder / name)
    refused(f"in.gdml --out {name}", "in.gdml")


def test_the_input_given_as_a_link(refused, folder):
    os.symlink("in.gdml", folder / "link.gdml")
    refused("link.gdml --out in.gdml", "in.gdml")


@pytest.mark.parametrize(
    "command",
    [
        "in.gdml --out v.html --report v.html",
        "in.gdml --out new/v.html --report new/x/../v.html",
        "in.gdml --out linked/v.html --report sub/v.html",
        "--lazy in.gdml --out v.html --bundle v.html",
        "--lazy in.gdml --out v.html --report v.html",
        "--lazy in.gdml --out v.html --bundle x --report x",
        "--lazy in.gdml --out v.html --report v.assets/placements.json",
        "--lazy in.gdml --out v.html --bundle v.assets/G4_Si.part001.bin",
        "--lazy in.gdml --out v.html --report v.assets/.spill/x.json",
        "--lazy in.gdml --out v.html --report v.assets",
        "--lazy in.gdml --out v.assets",
        "--gltf in.gdml --out g.glb --report g.glb",
        "--gltf in.gdml --out g.gltf --report g.gltf",
        "--gltf in.gdml --out g.gltf --report g.bin",
    ],
)
def test_two_outputs_need_two_files(refused, folder, command):
    os.symlink("sub", folder / "linked")
    refused(command)


def test_the_bin_file_of_a_gltf_cannot_replace_the_input(refused, folder):
    shutil.copy(folder / "in.gdml", folder / "g.bin")
    refused("--gltf g.bin --out g.gltf", "g.bin")


@pytest.mark.parametrize("name", ["placements.json", "G4_Si.part001.bin"])
def test_lazy_assets_cannot_replace_the_input(refused, folder, name):
    (folder / "v.assets").mkdir()
    shutil.copy(folder / "b.gdml", folder / "v.assets" / name)
    refused(f"--lazy v.assets/{name} --out v.html", name)
    # The same with a link in the assets folder to an input elsewhere.
    (folder / "v.assets" / name).unlink()
    os.symlink("../b.gdml", folder / "v.assets" / name)
    refused("--lazy b.gdml --out v.html", "b.gdml")


def test_an_input_in_the_temporary_folder_of_the_export_stays(refused, folder):
    spill = folder / "v.assets" / ".spill"
    spill.mkdir(parents=True)
    shutil.copy(folder / "b.gdml", spill / "b.gdml")
    refused("--lazy v.assets/.spill/b.gdml --out v.html")


def test_other_files_in_the_assets_folder_are_allowed(folder):
    (folder / "v.assets").mkdir()
    shutil.copy(folder / "b.gdml", folder / "v.assets" / "b.gdml")
    command = "--lazy v.assets/b.gdml --out v.html --report v.assets/report.json"
    for _ in range(2):
        assert cli.main(command.split()) == 0
    assert (folder / "v.assets" / "b.gdml").read_text(encoding="utf-8") == PART
    assert json.loads((folder / "v.assets" / "report.json").read_text()) == []


def test_reused_assets(refused, folder):
    assert cli.main("--lazy b.gdml --out v.html".split()) == 0
    reuse = "--lazy b.gdml --reuse-assets --out"
    refused(f"{reuse} b.gdml", "b.gdml")
    refused(f"{reuse} v.html --bundle b.gdml", "b.gdml")
    refused(f"{reuse} v.html --bundle v.html", "v.html")
    refused(f"{reuse} v.html --bundle v.assets/placements.json", "placements.json")
    # A renamed page still uses the folder it was written with.
    (folder / "v.html").rename(folder / "w.html")
    refused(f"{reuse} w.html --bundle v.assets/placements.json", "placements.json")
    # --report has no effect here.
    assert cli.main(f"{reuse} w.html --bundle w.zip --report b.gdml".split()) == 0
    assert (folder / "b.gdml").read_text(encoding="utf-8") == PART


@pytest.mark.parametrize(
    "command",
    [
        "in.gdml --out new/v.html --report new/r.json",
        "--lazy in.gdml --out new/v.html --report new/r.json --bundle new/v.zip",
        "--compare in.gdml b.gdml --out new/v.html",
        "--compare b.gdml b.gdml --out new/v.html",
        "--diff b.gdml b.gdml --report new/r.json",
        "--gltf in.gdml --out new/g.glb --report new/r.json",
        "--gltf in.gdml --out new/g.gltf --report new/r.json",
        "--gltf in.gdml --out new/a&b.gltf",
    ],
)
def test_exporting_again_to_the_same_place(folder, command):
    assert cli.main(command.split()) == 0
    first = snapshot(folder)
    assert cli.main(command.split()) == 0
    assert snapshot(folder) == first


def test_outputs_that_are_not_used_are_not_checked(folder):
    command = "--lazy b.gdml --validate-only --out b.gdml --bundle b.gdml"
    assert cli.main(command.split()) == 0
    assert (folder / "b.gdml").read_text(encoding="utf-8") == PART


def test_discarded_outputs(folder):
    command = f"b.gdml --out {os.devnull} --report {os.devnull}"
    assert cli.main(command.split()) == 0


@pytest.mark.parametrize(
    "document",
    [
        None,
        "not JSON",
        "[]",
        '{"buffers": 1}',
        '{"buffers": [{"byteLength": 4}, {"uri": 3}, null]}',
        '{"buffers": [{"uri": "other.bin", "byteLength": 4}]}',
        '{"buffers": [{"uri": "g.bin"}]}',
        '{"buffers": [{"uri": "g.bin", "byteLength": 5}]}',
        '{"asset": {"extras": {"unusedBuffer": {"uri": "g.bin", "byteLength": 5}}}}',
        '{"asset": {"extras": []}}',
    ],
)
def test_an_unrelated_bin_file_is_kept(refused, folder, document):
    (folder / "g.bin").write_bytes(b"mine")
    if document is not None:
        (folder / "g.gltf").write_text(document, encoding="utf-8")
    refused("--gltf b.gdml --out g.gltf", "g.bin", "previous export")
    assert cli.main("--gltf b.gdml --out g.glb".split()) == 0
    assert (folder / "g.bin").read_bytes() == b"mine"
    # Also if this export would not need the file, so that the answer is quick.
    refused("--gltf b.gdml --max-objects 0 --out g.gltf", "g.bin", "previous export")


def test_the_bin_file_is_checked_before_meshing(refused, folder, monkeypatch):
    def mesh(*args):
        raise AssertionError("meshed a solid")

    monkeypatch.setattr(gltf.GltfGDMLSceneBuilder, "solid_mesh", mesh)
    (folder / "g.bin").write_bytes(b"mine")
    refused("--gltf b.gdml --out g.gltf", "g.bin")


@pytest.mark.parametrize("name", ["g", "a&b"])
def test_an_export_without_meshes_keeps_the_bin_file_of_the_previous_one(
    folder, name, capsys
):
    export = f"--gltf b.gdml --out {name}.gltf"
    empty = f"{export} --max-objects 0"
    assert cli.main(empty.split()) == 0
    assert "extras" not in json.loads((folder / f"{name}.gltf").read_text())["asset"]
    assert "no longer used" not in capsys.readouterr().out

    assert cli.main(export.split()) == 0
    first = snapshot(folder)
    for _ in range(2):
        assert cli.main(empty.split()) == 0
        assert f"{name}.bin is no longer used" in capsys.readouterr().out
        assert (folder / f"{name}.bin").read_bytes() == first[f"{name}.bin"]
        assert "buffers" not in json.loads((folder / f"{name}.gltf").read_text())
    assert cli.main(export.split()) == 0
    assert snapshot(folder) == first


@pytest.mark.parametrize("empty_between", [False, True])
def test_a_replaced_bin_file_is_kept(refused, folder, empty_between):
    export = "--gltf b.gdml --out g.gltf"
    empty = f"{export} --max-objects 0"
    assert cli.main(export.split()) == 0
    if empty_between:
        assert cli.main(empty.split()) == 0
    (folder / "g.bin").write_bytes(b"mine")
    refused(export, "g.bin", "previous export")
    refused(empty, "g.bin", "previous export")


@pytest.mark.parametrize("name", ["leaf.gdml", "leaf.GDML", "link.html"])
@pytest.mark.parametrize(
    "command",
    [
        "in.gdml --out {}",
        "in.gdml --out v.html --report {}",
        "--lazy in.gdml --out v.html --bundle {}",
        "--diff in.gdml b.gdml --report {}",
        "--compare in.gdml b.gdml --out {}",
        "--gltf in.gdml --out g.glb --report {}",
    ],
)
def test_no_gdml_file_is_replaced(refused, folder, command, name):
    """Files that only an unreadable file refers to are not known."""
    (folder / "broken.gdml").write_text('<gdml><file name="leaf.gdml"/>')
    real = "leaf.gdml" if name == "link.html" else name
    (folder / real).write_text(PART, encoding="utf-8")
    if name == "link.html":
        os.symlink(real, folder / name)
    refused(command.format(name), "would overwrite a GDML file")


def test_a_new_file_may_be_called_gdml(folder):
    assert cli.main("b.gdml --out new.gdml".split()) == 0


@pytest.mark.parametrize("name", ["v.assets", "v.assets/.spill"])
@pytest.mark.parametrize("broken_link", [False, True])
def test_a_file_at_the_path_of_the_assets_folder(refused, folder, name, broken_link):
    path = folder / name
    path.parent.mkdir(exist_ok=True)
    if broken_link:
        os.symlink("nowhere", path)
    else:
        path.write_text("mine", encoding="utf-8")
    refused("--lazy b.gdml --out v.html", name, "folder")


@pytest.mark.parametrize("name", ["", ".", "../v.assets"])
@pytest.mark.parametrize("entity", [False, True])
def test_a_reference_to_a_folder_is_not_a_file_that_is_read(folder, name, entity):
    """The GDML file is in the assets folder, which it names as ``name``."""
    assets = folder / "v.assets"
    assets.mkdir()
    text = PART.replace(
        "</volume>", '<physvol name="p"><file name="{}"/></physvol></volume>'
    )
    if entity:
        text = f'<!DOCTYPE gdml [<!ENTITY e SYSTEM "{name}">]>' + PART.replace(
            "</volume>", "&e;</volume>"
        )
    (assets / "in.gdml").write_text(text.replace("{}", name), encoding="utf-8")
    assert cli.main("--lazy v.assets/in.gdml --out v.html".split()) == 0


@pytest.mark.parametrize(
    "command",
    [
        "in.gdml --out new --report new/r.json",
        "in.gdml --out new/r/v.html --report new/r",
        "in.gdml --out linked/new --report sub/new/x/r.json",
        "--lazy in.gdml --out new --report new/r.json",
        "--lazy in.gdml --out new --bundle new/v.zip",
        "--lazy in.gdml --out new/v.html --bundle new",
        "--lazy in.gdml --out new/v.html --report new/v.assets/placements.json/r.json",
        "--gltf in.gdml --out new.glb --report new.glb/r.json",
        "--gltf in.gdml --out new.gltf --report new.bin/r.json",
        # Files and folders that exist already
        "in.gdml --out v.html --report in.gdml/r.json",
        "in.gdml --out v.html --report b.gdml/x/r.json",
        "in.gdml --out v.html --report sub",
        "--lazy in.gdml --out v.html --bundle sub",
        "--diff in.gdml b.gdml --report sub",
        "--compare in.gdml b.gdml --out sub",
        "--gltf in.gdml --out g.glb --report sub",
    ],
)
def test_a_file_cannot_be_a_folder(refused, folder, command):
    os.symlink("sub", folder / "linked")
    refused(command, "folder")


def test_other_outputs_in_a_new_assets_folder(folder):
    command = (
        "--lazy b.gdml --out v.html --report v.assets/r.json --bundle v.assets/x/v.zip"
    )
    assert cli.main(command.split()) == 0
    assert (folder / "v.assets" / "r.json").is_file()
    assert (folder / "v.assets" / "x" / "v.zip").is_file()
