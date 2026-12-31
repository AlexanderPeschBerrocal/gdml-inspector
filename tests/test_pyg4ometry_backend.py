"""Integration coverage for the optional pyg4ometry backend -- skipped
entirely when the package isn't installed (see .github/workflows/
pyg4ometry.yml for the dedicated CI job that installs it). This is a
different, additive layer to tests/test_diagnostics.py's own
`_diagnose_fallback()` shape test, which needs no real pyg4ometry at all:
here the real package actually meshes real GDML files."""

import errno
import json
import math
import os
import sys
import tempfile
import weakref
from pathlib import Path

import pytest

pytest.importorskip("pyg4ometry")

from gdml_inspector import cli, lazy, standalone
from gdml_inspector.geometry import QUALITY_SEGMENTS, signed_volume
from gdml_inspector.pyg4ometry_backend import Pyg4ometrySceneBuilder

from .helpers import DEFAULT_OPTIONS, scene_builder


def pyg4ometry_builder(path, **options):
    return Pyg4ometrySceneBuilder(path, **(DEFAULT_OPTIONS | options))


def test_pyg4ometry_backend_reports_identity_and_analytic_bounds(single_volume):
    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')
    scene = pyg4ometry_builder(path).build()
    meta = scene["meta"]
    assert meta["backend"] == "pyg4ometry"
    assert meta["objects"] == 1
    assert meta["vertices"] > 0
    assert meta["vertices"] % 3 == 0
    assert meta["bbox"] == pytest.approx([-1, -2, -3, 1, 2, 3])
    assert meta["warnings"] == []


SECRET = "PRIVATE-TEXT"
HIDDEN = '<!ENTITY k SYSTEM ".hidden/key">'
OUTSIDE = f'<!ENTITY k SYSTEM "../{SECRET}.xml">'


@pytest.fixture
def opened(tmp_path, monkeypatch):
    """The files that pyg4ometry's reader opens. Their folder must be private."""
    files = []

    def recording_open(name, *args, **kwargs):
        files.append(Path(name))
        assert Path(name).parent.stat().st_mode & 0o077 == 0
        return open(name, *args, **kwargs)

    module = sys.modules["pyg4ometry.gdml.Reader"]
    monkeypatch.setattr(module, "open", recording_open, raising=False)
    temporary = tmp_path / "temporary files"
    temporary.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    yield files
    assert list(temporary.iterdir()) == []


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "latin-1"])
@pytest.mark.parametrize(
    "before, inside, after",
    [
        (f"<!DOCTYPE gdml [{HIDDEN}]>\n", "", ""),
        (f"<!DOCTYPE gdml [{OUTSIDE}]>\n", "", ""),
        (f"<!DOCTYPE\n gdml\n [\n{HIDDEN}\n]\n>\n", "", ""),
        (f"<!DOCTYPE gdml [<!-- {HIDDEN} -->]>\n", "\n<!--\n&k;\n-->\n", ""),
        (f"<!-- <!DOCTYPE gdml [{HIDDEN}]> -->\n", "\n<!--\n&k;\n-->\n", ""),
        (f"<?note <!DOCTYPE gdml [{HIDDEN}]> ?>\n", "\n<![CDATA[\n&k;\n]]>\n", ""),
        (f"<!DOCTYPE gdml [{HIDDEN}]>\n", "\n<![CDATA[\n&k;\n]]>\n", ""),
        (f"<!DOCTYPE gdml [{HIDDEN}]><!--", "\n<!--\n&k;\n-->\n", " -->"),
        ("", f"<![CDATA[\n<!DOCTYPE gdml [{HIDDEN}]>\n&k;\n]]>", ""),
        ("", f"\n&lt;!DOCTYPE gdml [&lt;{HIDDEN[1:]}]>\n&amp;k;\n", ""),
        ('<!DOCTYPE gdml [<!ENTITY k "2">]>\n', "", ""),
    ],
)
def test_the_reader_opens_only_the_checked_copy(
    single_volume, tmp_path, capfd, opened, encoding, before, inside, after
):
    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')
    folder = path.parent / "input"
    (folder / ".hidden").mkdir(parents=True)
    (folder / ".hidden" / "key").write_text(f"{SECRET} <", encoding="utf-8")
    (path.parent / f"{SECRET}.xml").write_text(f"{SECRET} <", encoding="utf-8")
    text = path.read_text(encoding="utf-8")
    start = text.index("<gdml")
    gdml = text[start:].replace("</gdml>", f"{inside}</gdml>")
    if after:
        before += after + "\n"
    main = folder / "main.gdml"
    main.write_text(
        f'<?xml version="1.0" encoding="{encoding}"?>\n{before}{gdml}',
        encoding=encoding,
    )
    out, report = folder / "v.html", folder / "report.json"
    args = [str(main), "--backend", "pyg4ometry", "--redact-paths"]
    assert cli.main([*args, "--out", str(out), "--report", str(report)]) == 0
    assert json.loads(report.read_text(encoding="utf-8")) == []
    assert SECRET not in out.read_text(encoding="utf-8")
    assert SECRET not in "".join(capfd.readouterr())
    assert len(opened) == 1 and opened[0] != main


@pytest.mark.parametrize("place", ["physvol", "nested", "namespace"])
def test_the_reader_never_sees_a_file_reference(write_gdml, tmp_path, opened, place):
    secret = tmp_path / "other.gdml"
    secret.write_text(SECRET, encoding="utf-8")
    file = f'<file name="{secret}"/>'
    daughter, attribute = {
        "physvol": (f"<physvol>{file}</physvol>", ""),
        "nested": (f"<physvol><auxiliary>{file}</auxiliary></physvol>", ""),
        "namespace": (f"<physvol>{file.replace('<', '<x:')}</physvol>", ' xmlns:x="u"'),
    }[place]
    path = write_gdml(
        solids="",
        structure=f"""<volume name="world"{attribute}><materialref ref="Galactic"/>
        <solidref ref="world_box"/>{daughter}</volume>""",
    )
    meta = pyg4ometry_builder(path).build()["meta"]
    assert any("external files require" in w for w in meta["warnings"])
    assert SECRET not in str(meta["warnings"])
    assert opened == []


def test_entity_files_are_drawn_with_the_python_mesher(single_volume, opened):
    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')
    text = path.read_text(encoding="utf-8")
    solids = '<box name="shape" x="2" y="4" z="6" lunit="mm"/>'
    (path.parent / "part.xml").write_text(solids, encoding="utf-8")
    start = text.index("<gdml")
    path.write_text(
        '<!DOCTYPE gdml [<!ENTITY part SYSTEM "part.xml">]>\n'
        + text[start:].replace(solids, "&part;"),
        encoding="utf-8",
    )
    meta = pyg4ometry_builder(path).build()["meta"]
    assert meta["bbox"] == pytest.approx([-1, -2, -3, 1, 2, 3])
    (warning,) = meta["warnings"]
    assert "external files require" in warning
    assert opened == []
    # The debug option prints pyg4ometry's own mesh, from the checked tree.
    assert standalone.main([str(path), "--debug-pyg4ometry-mesh"]) == 0
    assert len(opened) == 1


def test_a_reader_error_does_not_name_the_temporary_file(
    single_volume, monkeypatch, opened
):
    import pyg4ometry.gdml

    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')

    def broken_reader(name, **options):
        raise RuntimeError(f"cannot load {name}")

    monkeypatch.setattr(pyg4ometry.gdml, "Reader", broken_reader)
    (warning,) = pyg4ometry_builder(path).build()["meta"]["warnings"]
    assert f"(RuntimeError: cannot load {path.name})" in warning


TWO_SOLIDS_WITH_ONE_NAME = '<box name="s" x="5" y="5" z="5"/>' * 2


def test_the_copy_is_closed_before_it_is_removed(single_volume, monkeypatch):
    """The reader leaves it open if it fails, and then a network file system or
    Windows cannot remove the folder."""
    files, closed = [], []

    def recording_open(*args, **kwargs):
        file = open(*args, **kwargs)
        files.append(weakref.ref(file))
        return file

    class Folder(tempfile.TemporaryDirectory):
        def cleanup(self):
            closed.extend(ref() is None or ref().closed for ref in files)
            super().cleanup()

    module = sys.modules["pyg4ometry.gdml.Reader"]
    monkeypatch.setattr(module, "open", recording_open, raising=False)
    monkeypatch.setattr(tempfile, "TemporaryDirectory", Folder)
    builder = pyg4ometry_builder(single_volume(TWO_SOLIDS_WITH_ONE_NAME))
    builder.parse()
    assert closed == [True]


def test_a_folder_that_stays_does_not_hide_the_reader_error(single_volume, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError(errno.ENOTEMPTY, "Directory not empty")

    builder = pyg4ometry_builder(single_volume(TWO_SOLIDS_WITH_ONE_NAME))
    monkeypatch.setattr(os, "rmdir", refuse)
    (message,) = [
        d["message"]
        for d in builder.build()["meta"]["diagnostics"]
        if d["code"] == "pyg4ometry-fallback"
    ]
    assert "IdenticalNameError" in message
    assert "Directory not empty" not in message


def test_the_copy_keeps_names_and_expressions(write_gdml):
    path = write_gdml(
        define="""<constant name="a" value="2"/>
        <!-- half --><expression name="b">
          a * 2
        </expression>""",
        solids='<box name="größe &amp; &lt;x&gt;" x="b" y="a" z="6" lunit="mm"/>',
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="größe &amp; &lt;x&gt;"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol>
</volume>""",
    )
    meta = pyg4ometry_builder(path).build()["meta"]
    assert meta["warnings"] == []
    assert meta["bbox"] == pytest.approx([-2, -1, -3, 2, 1, 3])


def _scene_volume(scene):
    p = scene["positions"]
    tris = [
        (tuple(p[i : i + 3]), tuple(p[i + 3 : i + 6]), tuple(p[i + 6 : i + 9]))
        for i in range(0, len(p), 9)
    ]
    return signed_volume(tris)


def test_pyg4ometry_and_python_backends_agree_on_a_boolean_solid(single_volume):
    # An independent CSG implementation (pyg4ometry's) and csg.py must give
    # the same exact volume for a box with a cubic cavity: 48 - 1.
    path = single_volume("""
<box name="a" x="2" y="4" z="6" lunit="mm"/>
<box name="b" x="1" y="1" z="1" lunit="mm"/>
<subtraction name="shape"><first ref="a"/><second ref="b"/></subtraction>""")
    theirs = pyg4ometry_builder(path).build()
    ours = scene_builder(path).build()
    assert theirs["meta"]["backend"] == "pyg4ometry"
    assert theirs["meta"]["warnings"] == [] == ours["meta"]["warnings"]
    assert _scene_volume(theirs) == pytest.approx(47.0, rel=1e-5)
    assert _scene_volume(ours) == pytest.approx(47.0, rel=1e-12)


@pytest.mark.parametrize("quality", ["fast", "medium", "high"])
def test_quality_sets_the_number_of_segments(single_volume, quality):
    from pyg4ometry import config

    default = config.SolidDefaults.Tubs.nslice
    path = single_volume(
        '<tube name="shape" rmax="10" z="10" deltaphi="360" aunit="deg" lunit="mm"/>'
    )
    theirs = pyg4ometry_builder(path, quality=quality).build()
    assert theirs["meta"]["warnings"] == []
    n = QUALITY_SEGMENTS[quality]
    polygon = n / 2 * 10**2 * math.sin(2 * math.pi / n)
    assert _scene_volume(theirs) == pytest.approx(polygon * 10, rel=1e-5)
    ours = scene_builder(path, quality=quality).build()
    assert _scene_volume(theirs) == pytest.approx(_scene_volume(ours), rel=1e-5)
    assert config.SolidDefaults.Tubs.nslice == default


@pytest.mark.parametrize(
    "transform",
    [
        '<firstposition name="p" x="10" unit="mm"/>',
        '<firstrotation name="r" z="90" unit="deg"/>',
        '<firstpositionref ref="shift"/>',
    ],
)
@pytest.mark.parametrize("nested", [False, True])
def test_a_transformed_first_operand_uses_the_python_mesher(
    single_volume, transform, nested
):
    name = "moved" if nested else "shape"
    solids = f"""
<box name="a" x="2" y="4" z="6" lunit="mm"/>
<box name="b" x="1" y="1" z="8" lunit="mm"/>
<union name="{name}"><first ref="a"/><second ref="b"/>{transform}</union>"""
    if nested:
        solids += '<union name="shape"><first ref="b"/><second ref="moved"/></union>'
    path = single_volume(solids, define='<position name="shift" x="10" unit="mm"/>')
    theirs = pyg4ometry_builder(path).build()
    ours = scene_builder(path).build()
    assert theirs["meta"]["bbox"] == pytest.approx(ours["meta"]["bbox"])
    assert _scene_volume(theirs) == pytest.approx(_scene_volume(ours))
    warnings = theirs["meta"]["warnings"]
    assert len(warnings) == (2 if nested else 1)  # one per affected solid
    assert "ignores the first operand's transform in shape" in warnings[-1]


def test_pyg4ometry_reader_failure_names_the_dangling_reference(write_gdml):
    # cms2018.gdml's union MBSLPhiGas names a physvol as its second operand:
    # pyg4ometry cannot read the file at all, and the reason must be clear.
    path = write_gdml(
        solids="""
<box name="a" x="2" y="2" z="2" lunit="mm"/>
<union name="broken"><first ref="a"/><second ref="not_a_solid"/></union>""",
        structure="""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="broken"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol>
</volume>""",
    )
    meta = pyg4ometry_builder(path).build()["meta"]
    codes = {d["code"] for d in meta["diagnostics"]}
    assert {"missing-solid-reference", "pyg4ometry-fallback"} <= codes
    fallback = next(
        d for d in meta["diagnostics"] if d["code"] == "pyg4ometry-fallback"
    )
    assert "1 dangling solid reference" in fallback["message"]
    assert meta["objects"] == 1  # drawn from the remaining operand


def test_pyg4ometry_reader_failure_falls_back_to_python_with_reason(
    single_volume, monkeypatch
):
    import pyg4ometry.gdml

    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')

    def broken_reader(*args, **kwargs):
        raise KeyError("dangling Boolean operand")

    monkeypatch.setattr(pyg4ometry.gdml, "Reader", broken_reader)
    scene = pyg4ometry_builder(path).build()
    assert scene["meta"]["backend"] == "pyg4ometry"
    assert scene["meta"]["objects"] == 1
    assert scene["meta"]["bbox"] == pytest.approx([-1, -2, -3, 1, 2, 3])
    assert any(
        "KeyError: 'dangling Boolean operand'" in warning
        and "using the Python solid mesher" in warning
        for warning in scene["meta"]["warnings"]
    )


def test_standalone_cli_actually_selects_the_pyg4ometry_backend(single_volume, capsys):
    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')
    exit_code = standalone.main(
        [str(path), "--backend", "pyg4ometry", "--validate-only"]
    )
    assert exit_code == 0
    assert "Using pyg4ometry backend" in capsys.readouterr().out


def test_lazy_cli_actually_selects_the_pyg4ometry_backend(single_volume, capsys):
    path = single_volume('<box name="shape" x="2" y="4" z="6" lunit="mm"/>')
    exit_code = lazy.main([str(path), "--backend", "pyg4ometry", "--validate-only"])
    assert exit_code == 0
    assert "Using pyg4ometry backend" in capsys.readouterr().out


@pytest.mark.parametrize(
    "daughter",
    [
        """<replicavol number="4"><volumeref ref="layer"/>
    <replicate_along_axis><direction x="1"/><width value="250" unit="mm"/>
    <offset value="0" unit="mm"/></replicate_along_axis></replicavol>""",
        '<divisionvol axis="kXAxis" number="4" width="250" offset="0" unit="mm"><volumeref ref="layer"/></divisionvol>',
        """<paramvol ncopies="1"><volumeref ref="layer"/>
    <parameterised_position_size><parameters number="1"><position x="5"/>
    <box_dimensions x="2" y="4" z="6" lunit="mm"/></parameters></parameterised_position_size></paramvol>""",
    ],
)
def test_expanded_daughters_match_python(write_gdml, daughter):
    path = write_gdml(
        solids='<box name="slice" x="250" y="1000" z="1000"/>',
        structure=f"""<volume name="layer"><materialref ref="G4_Si"/><solidref ref="slice"/></volume>
        <volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>{daughter}</volume>""",
    )
    ours = scene_builder(path).build()
    theirs = pyg4ometry_builder(path).build()
    assert theirs["meta"]["completeness"] == ours["meta"]["completeness"]
    assert theirs["meta"]["bbox"] == pytest.approx(ours["meta"]["bbox"])
    assert [o["path"] for o in theirs["objects"]] == [
        o["path"] for o in ours["objects"]
    ]


@pytest.mark.parametrize(
    "solid, objects, codes",
    [
        ('<box name="shape" x="-2" y="4" z="6"/>', 0, {"invalid-solid"}),
        (
            '<box name="a" x="2" y="4" z="6"/>'
            '<tube name="b" rmin="3" rmax="1" z="1" deltaphi="7"/>'
            '<union name="shape"><first ref="a"/><second ref="b"/></union>',
            1,
            {"invalid-solid", "boolean-approximated"},
        ),
        (
            '<box name="a" x="2" y="4" z="6"/><box name="b" x="-2" y="4" z="6"/>'
            '<multiUnion name="shape"><multiUnionNode name="n1"><solid ref="a"/>'
            '</multiUnionNode><multiUnionNode name="n2"><solid ref="b"/>'
            '<position name="p" x="1"/></multiUnionNode></multiUnion>',
            0,
            {"invalid-solid", "unsupported-solid-type"},
        ),
        (
            '<box name="b" x="-2" y="4" z="6"/><scaledSolid name="shape">'
            '<solidref ref="b"/><scale name="s" x="1" y="1" z="2"/></scaledSolid>',
            0,
            {"invalid-solid", "unsupported-solid-type"},
        ),
    ],
)
def test_solids_geant4_rejects_are_errors(single_volume, solid, objects, codes):
    meta = pyg4ometry_builder(single_volume(solid)).build()["meta"]
    found = {d["code"] for d in meta["diagnostics"]} - {"pyg4ometry-fallback"}
    assert (meta["objects"], found) == (objects, codes)
    assert meta["completeness"]["placements"]["represented"] == 0


def test_solids_made_of_valid_ones_are_still_drawn(single_volume):
    path = single_volume(
        '<box name="a" x="2" y="4" z="6"/><box name="b" x="-2" y="4" z="6"/>'
        '<scaledSolid name="shape"><solidref ref="a"/>'
        '<scale name="s" x="1" y="1" z="2"/></scaledSolid>'
    )
    meta = pyg4ometry_builder(path).build()["meta"]
    assert meta["completeness"]["placements"]["represented"] == 1


@pytest.mark.parametrize("nested", [False, True])
def test_a_scale_with_a_unit_is_not_drawn_without_it(single_volume, nested):
    # Geant4 11.4.0 builds a box of 20 x 40 x 120 mm.
    name = "part" if nested else "shape"
    solids = f"""<box name="b" x="2" y="4" z="6"/>
<scaledSolid name="{name}"><solidref ref="b"/>
  <scale x="1" y="1" z="2" unit="cm"/></scaledSolid>"""
    if nested:
        solids += (
            '<union name="shape"><first ref="part"/><second ref="b"/>'
            '<position x="1"/></union>'
        )
    meta = pyg4ometry_builder(single_volume(solids)).build()["meta"]
    assert (
        "pyg4ometry ignores the unit of a scale in shape; using the Python mesher."
        in meta["warnings"]
    )
    same = solids.replace('unit="cm"', 'unit="mm"')
    meta = pyg4ometry_builder(single_volume(same)).build()["meta"]
    assert meta["warnings"] == []


def test_the_unit_of_a_facet_is_applied(single_volume):
    # Geant4 11.4.0 builds a tetrahedron with edges of 10 mm.
    define = "".join(
        f'<position name="{name}" x="{x}" y="{y}" z="{z}"/>'
        for name, x, y, z in (("a", 0, 0, 0), ("b", 1, 0, 0), ("c", 0, 1, 0))
    )
    define += '<position name="d" x="0" y="0" z="1"/>'
    facets = "".join(
        f'<triangular vertex1="{a}" vertex2="{b}" vertex3="{c}" lunit="cm"/>'
        for a, b, c in ("acb", "abd", "bcd", "adc")
    )
    solid = f'<tessellated name="shape">{facets}</tessellated>'
    meta = pyg4ometry_builder(single_volume(solid, define=define)).build()["meta"]
    assert meta["bbox"] == pytest.approx([0, 0, 0, 10, 10, 10])
    assert meta["warnings"] == [
        "pyg4ometry ignores the unit of a facet in shape; using the Python mesher."
    ]


@pytest.mark.parametrize("kind", ["polycone", "polyhedra"])
def test_the_unit_of_a_zplane_is_ignored_like_in_geant4(single_volume, kind):
    solid = (
        f'<{kind} name="shape" numsides="4" startphi="0" deltaphi="360" aunit="deg">'
        '<zplane rmin="0" rmax="1" z="0" lunit="cm"/>'
        f'<zplane rmin="0" rmax="1" z="5"/></{kind}>'
    )
    path = single_volume(solid)
    meta = pyg4ometry_builder(path).build()["meta"]
    expected = scene_builder(path).build()["meta"]["bbox"]
    assert meta["bbox"] == pytest.approx(expected, rel=1e-5)
    assert meta["bbox"][5] == pytest.approx(5)
    assert [d["code"] for d in meta["diagnostics"]] == ["ignored-unit"]
