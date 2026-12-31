"""Files with several sections of a kind, all of which Geant4 reads in order.

The expected bounds and positions were checked with Geant4 11.4.0, which also loads
every file here except those marked as rejected.
"""

import re

import pytest

from gdml_inspector.api import Geometry
from gdml_inspector.diff import build_report
from gdml_inspector.semantic import build_model

from .helpers import gltf_document, lazy_builder

VACUUM = (
    '<material name="Vacuum" Z="1"><D value="1e-25"/><atom value="1.01"/></material>'
)
WORLD_BOX = '<box name="world_box" x="70" y="70" z="70"/>'
BOX = '<box name="shape" x="4" y="4" z="4"/>'
SETUP = '<setup name="Default" version="1.0"><world ref="world"/></setup>'
LOOP = '<loop for="i" from="1" to="3" step="1">{}</loop>'
VARIABLE = '<variable name="i" value="1"/>'
AT_P = '<positionref ref="p"/>'


def section(tag, *parts):
    return f"<{tag}>{''.join(parts)}</{tag}>"


def define(*parts):
    return section("define", *parts)


def materials(*parts):
    return section("materials", *parts)


def solids(*parts):
    return section("solids", *parts)


def structure(*parts):
    return section("structure", *parts)


def position(x):
    return f'<position name="p" x="{x}"/>'


def volume(name, solid, *daughters, material="Vacuum"):
    placed = "".join(
        f'<physvol name="{ref}_{i}"><volumeref ref="{ref}"/>{transform}</physvol>'
        for i, (ref, transform) in enumerate(daughters)
    )
    return (
        f'<volume name="{name}"><materialref ref="{material}"/>'
        f'<solidref ref="{solid}"/>{placed}</volume>'
    )


LEAF = volume("leaf", "shape")
SPLIT = (
    define('<constant name="a" value="4"/>'),
    materials(VACUUM),
    solids(WORLD_BOX),
    define('<constant name="b" value="2*a"/>', position("b")),
    solids('<box name="shape" x="b" y="a" z="4"/>'),
    structure(LEAF),
    structure(volume("world", "world_box", ("leaf", AT_P))),
    SETUP,
)


@pytest.fixture
def write(tmp_path):
    def write(*sections, name="main.gdml"):
        path = tmp_path / name
        path.write_text(f"<gdml>{''.join(sections)}</gdml>", encoding="utf-8")
        return path

    return write


def merged(sections):
    """The same contents with one section of each kind."""
    text = "".join(sections)
    kinds = ("define", "materials", "solids", "structure")
    return [
        section(tag, *re.findall(f"<{tag}>(.*?)</{tag}>", text)) for tag in kinds
    ] + [SETUP]


def load(path, backend="python"):
    geometry = Geometry.load(path, backend=backend)
    bounds = [*geometry.bounds.min, *geometry.bounds.max]
    return bounds, [(d.code, d.identifier) for d in geometry.diagnostics]


P_TWICE = [("duplicate-definition", "p")]
PLACED = structure(LEAF, volume("world", "world_box", ("leaf", "")))
PLACED_AT_P = structure(LEAF, volume("world", "world_box", ("leaf", AT_P)))


@pytest.mark.parametrize(
    "sections, bounds, diagnostics",
    [
        pytest.param(SPLIT, [4, -2, -2, 12, 2, 2], [], id="every section twice"),
        pytest.param(
            [define(), materials(), solids(), structure(), *SPLIT],
            [4, -2, -2, 12, 2, 2],
            [],
            id="empty first sections",
        ),
        pytest.param(
            [
                define(),
                materials(VACUUM, define('<constant name="k" value="6"/>')),
                solids(define(position("k")), WORLD_BOX, BOX),
                PLACED_AT_P,
                SETUP,
            ],
            [4, -2, -2, 8, 2, 2],
            [],
            id="define inside materials and solids",
        ),
        pytest.param(
            [
                materials(VACUUM),
                solids(
                    define('<quantity name="q" value="2" unit="g/cm3"/>'),
                    WORLD_BOX,
                    BOX,
                ),
                PLACED,
                SETUP,
            ],
            [-2, -2, -2, 2, 2, 2],
            [],
            id="a density is not a length",
        ),
        pytest.param(
            [
                define(position(5)),
                materials(VACUUM),
                solids(WORLD_BOX, BOX),
                structure(LEAF, volume("middle", "shape", ("leaf", AT_P))),
                define(position(-10)),
                structure(volume("world", "world_box", ("middle", AT_P))),
                SETUP,
            ],
            [-7, -2, -2, -3, 2, 2],
            P_TWICE,
            id="position redefined between structures",
        ),
        pytest.param(
            [
                define(position(5)),
                materials(VACUUM),
                solids(
                    WORLD_BOX,
                    '<box name="part" x="4" y="4" z="4"/><union name="shape">'
                    f'<first ref="part"/><second ref="part"/>{AT_P}</union>',
                ),
                define(position(9)),
                PLACED_AT_P,
                SETUP,
            ],
            [7, -2, -2, 16, 2, 2],
            P_TWICE,
            id="position redefined after a Boolean",
        ),
        pytest.param(
            [
                define(
                    *(
                        f'<position name="v{i}" {at}/>'
                        for i, at in enumerate(("", 'x="10"', 'y="10"', 'z="10"'), 1)
                    )
                ),
                materials(VACUUM),
                solids(
                    WORLD_BOX,
                    '<tet name="shape" vertex1="v1" vertex2="v2" vertex3="v3" '
                    'vertex4="v4"/>',
                ),
                define('<position name="v4" z="30"/>'),
                PLACED,
                SETUP,
            ],
            [0, 0, 0, 10, 10, 10],
            [("duplicate-definition", "v4")],
            id="vertex redefined after a tet",
        ),
        pytest.param(
            [
                define(VARIABLE),
                materials(VACUUM),
                solids(WORLD_BOX, LOOP.format('<box name="q[i]" x="i" y="1" z="1"/>')),
                define('<constant name="n" value="2*i"/>', position("5*i")),
                solids('<box name="shape" x="n" y="2" z="2"/>'),
                PLACED_AT_P,
                SETUP,
            ],
            [12, -1, -1, 18, 1, 1],
            [],
            id="define after a loop",
        ),
        pytest.param(
            [
                define(VARIABLE),
                materials(VACUUM),
                solids(
                    WORLD_BOX,
                    '<box name="part" x="4" y="4" z="4"/>',
                    LOOP.format(
                        define(position("5*i"), '<position name="r[i]" x="-i"/>')
                        + '<union name="u[i]"><first ref="part"/>'
                        f'<second ref="part"/>{AT_P}</union>'
                    ),
                ),
                structure(
                    volume("leaf", "u_0"),
                    volume("world", "world_box", ("leaf", '<positionref ref="r_2"/>')),
                ),
                SETUP,
            ],
            [-5, -2, -2, 4, 2, 2],
            P_TWICE,
            id="define inside a loop",
        ),
        pytest.param(
            [
                define(),
                materials(VACUUM),
                solids(WORLD_BOX, BOX),
                solids(BOX.replace('"4"', '"8"')),
                PLACED,
                SETUP,
            ],
            [-2, -2, -2, 2, 2, 2],
            [("duplicate-definition", "shape")],
            id="first solid",
        ),
        pytest.param(
            [
                define(),
                materials(VACUUM),
                solids(WORLD_BOX, BOX, '<box name="large" x="8" y="8" z="8"/>'),
                structure(LEAF),
                structure(
                    volume("leaf", "large"), volume("world", "world_box", ("leaf", ""))
                ),
                SETUP,
            ],
            [-2, -2, -2, 2, 2, 2],
            [("duplicate-definition", "leaf")],
            id="first volume",
        ),
        pytest.param(
            [
                SETUP.replace('"world"', '"leaf"'),
                define(),
                materials(VACUUM),
                solids(WORLD_BOX, BOX),
                structure(LEAF),
                SETUP,
                structure(volume("world", "world_box", ("leaf", ""))),
            ],
            [-2, -2, -2, 2, 2, 2],
            [("several-worlds", "main.gdml")],
            id="last setup",
        ),
    ],
)
def test_sections_are_read_in_order(write, sections, bounds, diagnostics):
    result = load(write(*sections))
    assert result[0] == pytest.approx(bounds)
    assert result[1] == diagnostics


def test_the_message_says_which_position_is_used(write):
    parts = [materials(VACUUM), solids(WORLD_BOX, BOX), PLACED_AT_P, SETUP]
    path = write(define(position(1)), define(position(2)), *parts)
    geometry = Geometry.load(path, backend="python")
    assert geometry.placements[0].matrix[0][3] == 2
    assert [d.message for d in geometry.diagnostics] == [
        "Duplicate GDML position definition: p "
        "(each reference uses the last one before it)"
    ]


def test_other_exports_read_all_sections(write):
    path = write(*SPLIT)
    builder = lazy_builder(path)
    builder.build()
    assert builder.global_bbox_min == [4, -2, -2]
    assert builder.global_bbox_max == [12, 2, 2]
    document, _, _ = gltf_document(path)
    assert len(document["meshes"]) == 1


def test_a_material_defined_after_its_use(write):
    """Rejected by Geant4."""
    path = write(define(), solids(WORLD_BOX, BOX), PLACED, materials(VACUUM), SETUP)
    (diagnostic,) = Geometry.load(path, backend="python").diagnostics
    assert diagnostic.code == "undefined-material"
    assert diagnostic.message == (
        "Material 'Vacuum' is used before it is defined; Geant4 cannot load this file. "
        "Move its <materials> before the <structure> that uses it."
    )


def test_sections_that_come_too_late_are_drawn(write):
    """Rejected by Geant4, but drawn as before if every section exists once."""
    parts = [materials(VACUUM), PLACED_AT_P, solids(WORLD_BOX, BOX.replace("4", "n"))]
    late = define('<constant name="n" value="6"/>', position("n"))
    assert load(write(*parts, late, SETUP)) == ([3, -3, -3, 9, 3, 3], [])


def test_external_files_are_read_between_the_sections_of_the_main_file(write):
    """Solid names are shared by all files: the first one read is that of sub.gdml."""
    write(
        define(),
        solids(BOX),
        structure(volume("sub_leaf", "shape")),
        solids('<box name="sub_box" x="12" y="12" z="12"/>'),
        structure(volume("sub_world", "sub_box", ("sub_leaf", ""))),
        SETUP.replace('"world"', '"sub_world"'),
        name="sub.gdml",
    )
    external = '<physvol name="sub"><file name="sub.gdml"/></physvol>'
    mother = volume("mother", "world_box").replace("</volume>", f"{external}</volume>")
    path = write(
        define(),
        materials(VACUUM),
        solids(WORLD_BOX),
        structure(mother),
        solids(BOX.replace('"4"', '"20"')),
        structure(volume("leaf", "shape"), volume("world", "world_box", ("leaf", ""))),
        SETUP,
    )
    bounds, diagnostics = load(path)
    assert bounds == [-2, -2, -2, 2, 2, 2]
    assert diagnostics == [("duplicate-definition", "shape")]
    path.write_text(path.read_text().replace('ref="leaf"', 'ref="mother"'))
    assert load(path)[0] == [-2, -2, -2, 2, 2, 2]  # sub_leaf, from the second section


def compare(a, b):
    report = build_report(build_model(a), build_model(b), 1e-6)
    return report["summary"]["changed"], report["summary"]["unchanged"], report


def test_diff_ignores_how_the_sections_are_split(write):
    element = '<element name="E" Z="14"><atom value="28"/></element>'
    mixture = '<material name="M"><D value="d"/><fraction n="1" ref="E"/></material>'
    note = '<userinfo><auxiliary auxtype="{0}" auxvalue="1"/></userinfo>'
    sections = [
        define('<constant name="d" value="2"/>'),
        materials(element),
        *SPLIT[:3],
        materials(mixture),
        *SPLIT[3:5],
        structure(volume("leaf", "shape", material="M")),
        *SPLIT[6:],
    ]
    split = write(*sections, note.format("a"), note.format("b"), name="split.gdml")
    notes = (note.format("a") + note.format("b")).replace("</userinfo><userinfo>", "")
    single = write(*merged(sections), notes, name="single.gdml")
    changed, unchanged, report = compare(split, single)
    assert (changed, unchanged) == (0, 2)
    assert report["complete"]
    # The later sections are compared.
    text = split.read_text()
    other = write(name="other.gdml")
    other.write_text(text.replace('Z="14"', 'Z="13"'))
    assert compare(single, other)[0] == 1
    other.write_text(text.replace('auxtype="b"', 'auxtype="c"'))
    assert build_model(other).userinfo != build_model(single).userinfo


def test_diff_uses_the_material_that_geant4_finds_at_each_volume(write):
    """The first leaf makes Geant4 create its own G4_Si, which the second keeps."""
    own = '<material name="G4_Si" Z="14"><D value="9"/><atom value="28"/></material>'
    leaves = [
        structure(volume(name, "shape", material="G4_Si")) for name in ("leaf", "late")
    ]
    world = structure(volume("world", "world_box", ("leaf", ""), ("late", "")))
    start = (define(), materials(VACUUM), solids(WORLD_BOX, BOX))
    later = build_model(
        write(*start, leaves[0], materials(own), leaves[1], world, SETUP)
    )
    before = build_model(write(*start, materials(own), *leaves, world, SETUP))
    keys = [
        {key for m in model.materials.values() for key in m.values}
        for model in (later, before)
    ]
    assert "firstDefinition.type" in keys[0]
    assert "firstDefinition.type" not in keys[1]


@pytest.mark.parametrize("where", ["structure", "volume"])
def test_a_define_in_another_section_is_ignored(write, where):
    # Geant4 stops with a ReadError.
    misplaced = define(position(9))
    world = volume("world", "world_box", ("leaf", AT_P))
    if where == "volume":
        world = world.replace("</volume>", f"{misplaced}</volume>")
    else:
        world = misplaced + world
    sections = [materials(VACUUM), solids(WORLD_BOX, BOX), structure(LEAF, world)]
    with pytest.raises(ValueError, match="Missing GDML position reference: p"):
        load(write(*sections, SETUP))
    path = write(define(position(5)), *sections, SETUP)
    ignored = ("ignored-define", "structure")
    assert load(path) == ([3, -2, -2, 7, 2, 2], [ignored])
    assert not build_report(build_model(path), build_model(path), 1e-6)["complete"]
