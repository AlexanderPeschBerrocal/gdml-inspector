"""Exports hold no text from other local files, and no local paths with
--redact-paths (issue #206)."""

import json
import shutil
import sys
import types
import zipfile

import pytest

from gdml_inspector import cli, lazy, pyg4ometry_backend
from gdml_inspector.api import Geometry
from gdml_inspector.viewstate import load_view_state

from .helpers import DEFAULT_OPTIONS

BUILD = ["--backend", "python", "--quality", "fast"]
SECRET = "PRIVATE-TEXT"

MAIN = """<?xml version="1.0"?>
<!DOCTYPE gdml [<!ENTITY part SYSTEM "{system}">{more}]>
<gdml><define>{define}</define><materials/>
<solids><box name="big" x="100" y="100" z="100"/><box name="s" x="10" y="10" z="10"/></solids>
<structure><volume name="leaf"><materialref ref="G4_Si"/><solidref ref="s"/></volume>
<volume name="W"><materialref ref="G4_AIR"/><solidref ref="big"/>
<physvol name="a"><volumeref ref="leaf"/></physvol>{daughters}</volume>
</structure><setup name="Default" version="1.0"><world ref="W"/></setup></gdml>"""


def write_main(
    directory, system="part.xml", define="", daughters="", more="", name="main.gdml"
):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(
        MAIN.format(system=system, define=define, daughters=daughters, more=more),
        encoding="utf-8",
    )
    return path


def view(**sections):
    return {
        "format": "gdml-inspector-view",
        "version": 1,
        "viewer": "standalone",
        **sections,
    }


def write_view(path, state):
    path.write_text(json.dumps(state), encoding="utf-8")
    return path


# --- Files named by XML entities ---


@pytest.mark.parametrize(
    "file, system, reason",
    [
        (".folder/file", ".folder/file", "hidden"),
        (".folder/file.xml", ".folder/file.xml", "hidden"),
        (".folder/file.xml", "%2Efolder/file.xml", "hidden"),
        (".folder/file.xml", "sub/../.folder/file.xml", "hidden"),
        ("sub/.file.xml", "sub/.file.xml", "hidden"),
        ("notes.txt", "notes.txt", ".xml or .gdml"),
        ("notes.xml.bak", "notes.xml.bak", ".xml or .gdml"),
        ("id_key", "id_key", ".xml or .gdml"),
    ],
)
@pytest.mark.parametrize("exists", [True, False])
def test_an_entity_cannot_read_hidden_or_other_files(
    tmp_path, file, system, reason, exists
):
    path = write_main(tmp_path, system, '<constant name="c">&part;</constant>')
    (tmp_path / "sub").mkdir()
    (tmp_path / file).parent.mkdir(exist_ok=True)
    if exists:
        (tmp_path / file).write_text(SECRET, encoding="utf-8")
    geometry = Geometry.load(path, backend="python")
    messages = [d.message for d in geometry.diagnostics]
    assert any("Cannot read" in m and reason in m for m in messages)
    assert SECRET not in str(geometry.diagnostics)


@pytest.mark.parametrize(
    "link, target, reason",
    [
        ("part.xml", ".hidden/part.xml", "hidden"),
        ("part.xml", ".part.xml", "hidden"),
        ("part.xml", "notes.txt", ".xml or .gdml"),
        ("part.xml", "../outside.xml", "relative file within"),
        ("notes.txt", "real.xml", ".xml or .gdml"),
        (".part.xml", "real.xml", "hidden"),
    ],
)
def test_a_link_is_checked_by_its_name_and_its_target(tmp_path, link, target, reason):
    directory = tmp_path / "input"
    path = write_main(directory, link, '<constant name="c">&part;</constant>')
    file = directory / target
    file.parent.mkdir(exist_ok=True)
    file.write_text(SECRET, encoding="utf-8")
    try:
        (directory / link).symlink_to(target)
    except OSError:
        pytest.skip("cannot make symbolic links here")
    geometry = Geometry.load(path, backend="python")
    assert any(reason in d.message for d in geometry.diagnostics)
    assert SECRET not in str(geometry.diagnostics)


def test_a_link_to_a_hidden_folder_is_refused(tmp_path):
    path = write_main(
        tmp_path, "parts/part.xml", '<constant name="c">&part;</constant>'
    )
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "part.xml").write_text(SECRET, encoding="utf-8")
    try:
        (tmp_path / "parts").symlink_to(".hidden", target_is_directory=True)
    except OSError:
        pytest.skip("cannot make symbolic links here")
    geometry = Geometry.load(path, backend="python")
    assert any("hidden" in d.message for d in geometry.diagnostics)
    assert SECRET not in str(geometry.diagnostics)


@pytest.mark.parametrize(
    "file, system",
    [
        ("part.xml", "part.xml"),
        ("part.XML", "part.XML"),
        ("part.gdml", "./part.gdml"),
        ("sub/part.v2.xml", "sub/part.v2.xml"),
        ("sub/part.xml", "sub/../sub/part.xml"),
        ("part.xml", "../.project/part.xml"),
    ],
)
def test_ordinary_parts_load_also_below_a_hidden_folder(tmp_path, file, system):
    directory = tmp_path / ".cache" / ".project"
    path = write_main(directory, system, daughters="&part;")
    (directory / "sub").mkdir()
    (directory / file).write_text(
        '<physvol name="b"><volumeref ref="leaf"/></physvol>', encoding="utf-8"
    )
    geometry = Geometry.load(path, backend="python")
    assert [p.path for p in geometry.placements] == ["W/a", "W/b"]
    assert not geometry.diagnostics


# --- Values quoted in messages ---

LONG = "word " * 40 + SECRET


@pytest.mark.parametrize(
    "define, daughters",
    [
        ('<constant name="c">&part;</constant>', ""),
        ('<variable name="c">&part;</variable>', ""),
        (f'<constant name="c" value="{LONG}"/>', ""),
        (f'<quantity name="c" value="1" unit="{LONG}"/>', ""),
        (f'<position name="c" x="{LONG}"/>', ""),
        (f'<position name="c" x="1" unit="{LONG}"/>', ""),
        ("", f'<loop for="{LONG}" to="2" step="1"/>'),
        (
            '<variable name="i" value="1"/>',
            f'<loop for="i" to="{LONG}" step="1"/>',
        ),
        (
            "",
            '<replicavol number="2"><volumeref ref="leaf"/><replicate_along_axis>'
            f'<direction x="{LONG}"/></replicate_along_axis></replicavol>',
        ),
    ],
)
def test_messages_quote_only_the_start_of_a_long_value(tmp_path, define, daughters):
    path = write_main(tmp_path, define=define, daughters=daughters)
    (tmp_path / "part.xml").write_text(LONG, encoding="utf-8")
    out, report = tmp_path / "v.html", tmp_path / "report.json"
    assert (
        cli.main([str(path), *BUILD, "--out", str(out), "--report", str(report)]) == 0
    )
    diagnostics = json.loads(report.read_text(encoding="utf-8"))
    assert any("word word" in d["message"] for d in diagnostics)
    assert SECRET not in report.read_text(encoding="utf-8")
    assert SECRET not in out.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", [f"C:\\{SECRET}\\x.gdml", f"/home/{SECRET}/x.gdml"])
def test_messages_name_a_file_without_its_folders(tmp_path, name):
    path = write_main(
        tmp_path,
        name,
        define='<constant name="c">&part;</constant>',
        daughters=f'<physvol><file name="{name}"/></physvol>',
    )
    diagnostics = str(Geometry.load(path, backend="python").diagnostics)
    assert "Cannot read 'x.gdml'" in diagnostics
    assert "Cannot expand file 'x.gdml'" in diagnostics
    assert SECRET not in diagnostics


def test_an_ordinary_bad_expression_is_quoted_whole(tmp_path):
    expression = "2*(inner_radius + layer_thickness*3) - unknown_name/2"
    path = write_main(tmp_path, define=f'<constant name="c" value="{expression}"/>')
    (diagnostic,) = Geometry.load(path, backend="python").diagnostics
    assert repr(expression) in diagnostic.message


# --- Saved views ---

FULL_VIEW = view(
    savedFor={"schemaVersion": 2, "inputSha256": "a" * 64, "sourceFile": "d.gdml"},
    camera={
        "yaw": 0.5,
        "pitch": 0,
        "dist": 900,
        "pan": [0, 1.5],
        "up": [0, 1, 0],
        "viewCenter": [1, 2, 3],
    },
    projection={"type": "orthographic", "fovDeg": 45},
    display={
        "background": {"mode": "custom", "color": "#A0b1c2"},
        "fill": True,
        "preset": "custom",
        "oit": False,
        "shading": True,
        "opacity": 80,
        "wireframe": False,
        "wireframeMode": "feature",
        "axes": True,
        "etaLines": False,
        "theme": "dark",
        "releaseHidden": True,
    },
    appearance={
        "palette": "accessible",
        "materials": [{"name": "G4_Si", "color": "#010203", "opacity": 0.5}],
        "placements": [{"path": "W/a", "opacity": 1}],
    },
    clipping={
        "version": 1,
        "unit": "mm",
        "phi": {"enabled": True, "startDeg": -45, "widthDeg": 90, "mode": "keep"},
        "planes": [
            {"id": "x-min", "enabled": True, "value": 3},
            {"id": "custom", "enabled": False, "normal": [0, 0, 1], "offset": 0.5},
        ],
    },
    filters={
        "search": "a",
        "exclude": "",
        "solidType": "box",
        "disabledMaterials": ["G4_AIR"],
        "invert": False,
    },
    hierarchy={
        "hiddenPaths": ["W/a"],
        "expandedPaths": ["W"],
        "isolatedPath": None,
        "selectedPath": "W/a",
        "search": "",
    },
    layers={"selected": [{"subsystem": "Other", "layer": "leaf"}]},
)


def with_notes(value):
    """The same view with an unknown entry in every object."""
    if isinstance(value, dict):
        return {k: with_notes(v) for k, v in value.items()} | {"note": SECRET}
    if isinstance(value, list):
        return [with_notes(v) for v in value]
    return value


def test_unknown_entries_are_left_out_at_every_level(tmp_path, capsys):
    path = write_view(tmp_path / "v.json", with_notes(FULL_VIEW))
    assert load_view_state(path) == FULL_VIEW
    error = capsys.readouterr().err
    assert "note, savedFor.note" in error and SECRET not in error


def test_a_known_view_loads_without_a_warning(tmp_path, capsys):
    assert load_view_state(write_view(tmp_path / "v.json", FULL_VIEW)) == FULL_VIEW
    assert capsys.readouterr().err == ""


APPEARANCE = FULL_VIEW["appearance"]

OLDER_VIEWS = [
    {},
    {"projection": {"type": "perspective", "fovDeg": 45}},
    {"display": {"opacity": 100, "wireframe": False, "axes": True}},
    {"filters": {"disabledMaterials": [], "solidType": "", "search": ""}},
    {"filters": {"disabledMaterials": None}},
    {"hierarchy": {"hiddenPaths": None, "selectedPath": None}},
    {"clipping": {}},
]


@pytest.mark.parametrize("sections", OLDER_VIEWS)
def test_views_of_older_viewers_stay_as_they_are(tmp_path, sections):
    state = view(**sections)
    assert load_view_state(write_view(tmp_path / "v.json", state)) == state


IMPOSSIBLE_VIEWS = [
    ({"camera": SECRET}, "camera"),
    (
        {
            "camera": {
                "yaw": SECRET,
                "pitch": 0,
                "dist": 1,
                "pan": [0, 0],
                "up": [0, 1, 0],
            }
        },
        "camera.yaw",
    ),
    ({"camera": {"yaw": 1}}, "camera.pitch"),
    ({"camera": FULL_VIEW["camera"] | {"dist": 0}}, "camera.dist"),
    ({"camera": FULL_VIEW["camera"] | {"pan": [1]}}, "camera.pan"),
    ({"projection": {"type": SECRET, "fovDeg": 45}}, "projection.type"),
    ({"display": {"axes": 1}}, "display.axes"),
    ({"display": {"opacity": True}}, "display.opacity"),
    (
        {"display": {"background": {"mode": "custom", "color": SECRET}}},
        "display.background.color",
    ),
    ({"filters": {"search": None}}, "filters.search"),
    (
        {"appearance": APPEARANCE | {"materials": [{"name": "Si"}, {"name": "Si"}]}},
        "appearance.materials",
    ),
    (
        {
            "appearance": APPEARANCE
            | {"placements": [{"path": "W", "opacity": o} for o in (0, 1)]}
        },
        "appearance.placements",
    ),
    ({"hierarchy": {"hiddenPaths": [{"note": SECRET}]}}, "hierarchy.hiddenPaths"),
    ({"layers": {"selected": [{"layer": "x"}]}}, "layers.selected.subsystem"),
    ({"clipping": SECRET}, "clipping"),
]


@pytest.mark.parametrize("sections, name", IMPOSSIBLE_VIEWS)
def test_a_known_entry_with_an_impossible_value_is_refused(tmp_path, sections, name):
    path = write_view(tmp_path / "v.json", view(**sections))
    with pytest.raises(ValueError, match=f'"{name}" ') as error:
        load_view_state(path)
    assert SECRET not in str(error.value)


def test_values_the_viewer_replaces_by_defaults_are_left_out(tmp_path):
    clipping = {
        "unit": SECRET,
        "phi": {"enabled": SECRET, "startDeg": "12.5 deg", "mode": SECRET},
        "planes": [
            {"id": "x-min", "enabled": True, "value": SECRET},
            {"id": SECRET, "value": 1},
            {"id": "custom", "normal": [0, SECRET, 1]},
            SECRET,
        ],
    }
    state = view(
        clipping=clipping,
        savedFor={"inputSha256": 7, "sourceFile": f"/home/{SECRET}/d.gdml"},
    )
    loaded = load_view_state(write_view(tmp_path / "v.json", state))
    assert loaded["clipping"] == {
        "phi": {"startDeg": 12.5},
        "planes": [{"id": "x-min", "enabled": True}, {"id": "custom"}],
    }
    assert loaded["savedFor"] == {"sourceFile": "d.gdml"}


# --- Every export with --redact-paths ---


@pytest.fixture
def private(tmp_path):
    """A GDML file with both kinds of dependency in a folder whose name must
    not appear in any export."""
    directory = tmp_path / SECRET
    path = write_main(
        directory,
        define=f'<constant name="c" value="{"1+" * 60}{SECRET}"/>',
        daughters='&part;<physvol name="f"><file name="sub.gdml"/></physvol>'
        '<physvol name="g"><file name="absent.gdml"/></physvol>&gone;',
        more='<!ENTITY gone SYSTEM "gone.xml">',
    )
    (directory / "part.xml").write_text(
        '<physvol name="b"><volumeref ref="leaf"/></physvol>', encoding="utf-8"
    )
    write_main(directory, name="sub.gdml")
    return path


def assert_nothing_private(directory):
    files = [p for p in directory.rglob("*") if p.is_file()]
    assert files
    for path in files:
        contents = [path.read_bytes()]
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                contents = [archive.read(name) for name in archive.namelist()]
        for data in contents:
            assert SECRET.encode() not in data, path


@pytest.mark.parametrize(
    "mode, name, extra",
    [
        ([], "v.html", ["--report-format", "full", "--view-state"]),
        (["--lazy"], "v.html", ["--report-format", "full", "--view-state"]),
        (["--gltf"], "v.glb", []),
        (["--gltf"], "v.gltf", []),
        (["--compare"], "v.html", []),
    ],
)
def test_no_export_holds_private_text(private, tmp_path, mode, name, extra):
    out = tmp_path / "out"
    out.mkdir()
    args = [*mode, str(private), *BUILD, "--redact-paths", "--out", str(out / name)]
    if mode == ["--compare"]:
        args.insert(1, str(private))
    else:
        args += ["--report", str(out / "report.json")]
    if extra:
        saved = write_view(tmp_path / "saved.json", with_notes(FULL_VIEW))
        args += [*extra, str(saved)]
    if mode == ["--lazy"]:
        args += ["--bundle", str(out / "bundle.zip")]
    assert cli.main(args) == 0
    assert_nothing_private(out)


@pytest.fixture
def reused(tmp_path, example_gdml):
    """Reuse a lazy export with this embedded view, as earlier versions wrote it."""
    source = tmp_path / SECRET / "detector.gdml"
    source.parent.mkdir()
    shutil.copy(example_gdml, source)
    out = tmp_path / "out" / "v.html"
    args = ["--lazy", str(source), *BUILD, "--out", str(out)]
    assert cli.main(args) == 0

    def reuse(state, *extra):
        manifest = lazy.read_existing_manifest(out)
        lazy.write_html(manifest | {"viewState": state}, out)
        assert cli.main([*args, "--reuse-assets", *extra]) == 0
        return out

    return reuse


def test_reuse_leaves_out_unknown_entries_of_the_embedded_view(reused, tmp_path):
    bundle = str(tmp_path / "out" / "bundle.zip")
    out = reused(with_notes(FULL_VIEW), "--redact-paths", "--bundle", bundle)
    assert lazy.read_existing_manifest(out)["viewState"] == FULL_VIEW
    assert_nothing_private(out.parent)


def test_reuse_redacts_messages_of_earlier_versions(reused):
    out = reused(None)
    manifest = lazy.read_existing_manifest(out)
    error = f"(OSError: '/home/{SECRET} x/d.gdml'; using y)"
    manifest["diagnostics"] = [
        {
            "code": "pyg4ometry-fallback",
            "identifier": name,
            "message": message,
        }
        for name, message in (
            (
                "detector.gdml",
                f"pyg4ometry could not read detector.gdml {error}; using the "
                "Python solid mesher for every solid. A hint.",
            ),
            (
                "box",
                f"pyg4ometry mesh failed for box: {error}; using the Python mesher.",
            ),
            (
                "tube",
                "pyg4ometry missing solid reference: tube; using the Python mesher.",
            ),
        )
    ]
    messages = [d["message"] for d in manifest["diagnostics"]]
    manifest["warnings"] = [messages[0], f"{messages[1]} (x3)", messages[2], "Other"]
    lazy.write_html(manifest, out)
    args = ["--lazy", str(out.parents[1] / SECRET / "detector.gdml"), "--out", str(out)]
    assert cli.main([*args, "--reuse-assets", "--redact-paths"]) == 0
    assert_nothing_private(out.parent)
    manifest = lazy.read_existing_manifest(out)
    assert manifest["warnings"] == [
        "pyg4ometry could not read detector.gdml; using the Python solid mesher "
        "for every solid. A hint.",
        "pyg4ometry mesh failed for box; using the Python mesher. (x3)",
        messages[2],
        "Other",
    ]
    assert [d["message"] for d in manifest["diagnostics"]][2] == messages[2]


def test_reuse_removes_an_embedded_view_that_the_viewer_refuses(reused, capsys):
    out = reused(view(camera=SECRET))
    assert "viewState" not in lazy.read_existing_manifest(out)
    assert '"camera"' in capsys.readouterr().err


@pytest.mark.parametrize("raised", ["message", "os-error"])
def test_pyg4ometry_errors_do_not_name_folders(tmp_path, monkeypatch, raised):
    """Needs no pyg4ometry: its reader is replaced by one that fails."""
    directory = tmp_path / SECRET / "with space"
    path = write_main(directory)

    def reader(name, **options):
        if raised == "os-error":
            open(directory / "absent.dat")
        raise RuntimeError(f"cannot load {name} using '/opt/{SECRET}/lib/x.so'")

    gdml = types.ModuleType("pyg4ometry.gdml")
    gdml.Reader = reader
    config = types.ModuleType("pyg4ometry.config")
    config.SolidDefaults = type("SolidDefaults", (), {})
    package = types.ModuleType("pyg4ometry")
    package.gdml, package.config = gdml, config
    for module in (package, gdml, config):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    meta = pyg4ometry_backend.Pyg4ometrySceneBuilder(path, **DEFAULT_OPTIONS).build()[
        "meta"
    ]
    (message,) = [w for w in meta["warnings"] if "pyg4ometry could not read" in w]
    assert SECRET not in message
    if raised == "message":
        assert "RuntimeError: cannot load main.gdml using 'x.so'" in message
    else:
        assert "No such file or directory" in message


def test_shared_example_is_not_changed_by_gltf_redaction(example_gdml, tmp_path):
    outputs = []
    for name, extra in (("a", []), ("b", ["--redact-paths"])):
        folder = tmp_path / name
        folder.mkdir()
        source = shutil.copy(example_gdml, folder / "d.gdml")
        out = folder / "d.glb"
        assert cli.main(["--gltf", str(source), *BUILD, *extra, "--out", str(out)]) == 0
        outputs.append(out.read_bytes())
    assert outputs[0] == outputs[1]
