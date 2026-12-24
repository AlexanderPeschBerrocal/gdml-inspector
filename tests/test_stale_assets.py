"""Exporting a lazy viewer again removes what only the previous export used."""

import shutil
import zipfile

import pytest

from gdml_inspector import cli, lazy


@pytest.fixture
def export(example_gdml, tmp_path):
    def run(*options, name="d.html"):
        out = tmp_path / name
        code = cli.main(["--lazy", str(example_gdml), "--out", str(out), *options])
        return code, out

    return run


def files(out):
    folder = out.parent / f"{out.stem}.assets"
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def edit_manifest(out, change):
    manifest = lazy.read_existing_manifest(out)
    change(manifest)
    lazy.write_html(manifest, out)


def test_a_second_export_leaves_the_same_files_as_a_first_one(export, capsys):
    _, out = export("--grouping", "material")
    first = files(out)
    capsys.readouterr()

    assert export()[0] == 0
    printed = capsys.readouterr().out
    removed = first.keys() - files(out).keys()
    assert len(removed) > 1
    assert f"Removed {len(removed)} unused file(s) of the previous export" in printed

    _, fresh = export(name="fresh.html")
    assert files(out) == files(fresh)


def test_the_same_export_again_removes_nothing(export, capsys):
    _, out = export()
    before = files(out)
    capsys.readouterr()
    assert export()[0] == 0
    assert files(out) == before
    assert "Removed" not in capsys.readouterr().out


def test_other_files_stay(export):
    _, out = export("--grouping", "material")
    folder = out.parent / "d.assets"
    (folder / "notes.txt").write_text("mine", encoding="utf-8")
    replaced = next(folder.glob("G4_*.bin"))
    replaced.write_bytes(b"mine too")

    export()
    left = files(out)
    assert left["notes.txt"] == b"mine"
    assert left[replaced.name] == b"mine too"
    assert len([name for name in left if name.startswith("G4_")]) == 1


@pytest.mark.parametrize(
    "url", ["../d.txt", "d.assets/../d.txt", "d.assets/sub/d.txt", "d.txt", "/d.txt"]
)
def test_a_manifest_cannot_name_files_elsewhere(export, tmp_path, url):
    _, out = export("--grouping", "material")
    (tmp_path / "d.assets" / "sub").mkdir()
    outside = [tmp_path / "d.txt", tmp_path / "d.assets" / "sub" / "d.txt"]
    for path in outside:
        path.write_bytes(b"1234")

    def change(manifest):
        manifest["chunks"][0].update(url=url, bytes=4)

    edit_manifest(out, change)
    assert export()[0] == 0
    assert all(path.read_bytes() == b"1234" for path in outside)


def test_a_renamed_viewer_does_not_clear_the_folder_it_came_with(export, tmp_path):
    _, out = export("--grouping", "material")
    before = files(out)
    shutil.copy(out, tmp_path / "copy.html")
    # A file that the copy did not record, as it belongs to another folder.
    name = next(name for name in before if name.startswith("G4_"))
    (tmp_path / "copy.assets").mkdir()
    (tmp_path / "copy.assets" / name).write_bytes(bytes(len(before[name])))

    _, copy = export(name="copy.html")
    assert files(out) == before
    assert files(copy)[name] == bytes(len(before[name]))


def test_names_that_differ_only_in_case_stay(export, tmp_path):
    """On a file system that ignores case they are one file: the new one."""
    _, out = export()
    name = next(name for name in files(out) if name.endswith(".bin"))
    upper = tmp_path / "d.assets" / name.upper()
    upper.write_bytes(b"1234")

    def change(manifest):
        manifest["chunks"][0].update(url=f"d.assets/{name.upper()}", bytes=4)

    edit_manifest(out, change)
    assert export()[0] == 0
    assert upper.is_file()


@pytest.mark.parametrize("content", [b"<html>other page</html>", b"\xff\xfe"])
def test_a_page_that_is_not_a_viewer_is_replaced_without_removing_files(
    export, tmp_path, content
):
    (tmp_path / "d.assets").mkdir()
    (tmp_path / "d.assets" / "x.bin").write_bytes(b"1")
    (tmp_path / "d.html").write_bytes(content)
    code, out = export()
    assert code == 0
    assert files(out)["x.bin"] == b"1"


@pytest.mark.parametrize("when", ["validate", "fail"])
def test_nothing_is_removed_unless_a_new_viewer_is_written(export, monkeypatch, when):
    _, out = export("--grouping", "material")
    before = files(out)
    page = out.read_bytes()
    if when == "validate":
        assert export("--validate-only")[0] == 0
    else:

        def fail(*args):
            raise OSError("disk full")

        monkeypatch.setattr(lazy, "write_html", fail)
        assert export()[0] == 1
    assert before.keys() <= files(out).keys()
    assert out.read_bytes() == page


def test_a_file_that_cannot_be_removed_gives_a_warning(export, monkeypatch, capsys):
    export("--grouping", "material")

    def refuse(self, missing_ok=False):
        raise PermissionError(f"in use: {self.name}")

    monkeypatch.setattr(lazy.Path, "unlink", refuse)
    assert export()[0] == 0
    assert "could not remove a file of the previous export" in capsys.readouterr().err


def test_the_bundle_matches_the_folder(export, tmp_path):
    export("--grouping", "material")
    archive = tmp_path / "d.zip"
    _, out = export("--bundle", str(archive))
    names = {name.partition("/")[2] for name in zipfile.ZipFile(archive).namelist()}
    assert names - {""} == files(out).keys()
