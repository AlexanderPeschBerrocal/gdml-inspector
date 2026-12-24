"""Undefined materials and a missing <setup>, which Geant4 does not accept.

The expected results were checked with Geant4 11.4's reader.
"""

import pytest

from gdml_inspector.api import Geometry

SILICON = (
    '<material name="Silicon" Z="14"><D value="2.3"/><atom value="28"/></material>'
)
# Spelled as Geant4 writes it, with the material's address.
WRITTEN = SILICON.replace('"Silicon"', '"Silicon0x55d0c0ffee"')
CHILD = '<physvol name="{0}"><file name="{0}.gdml"/></physvol>'


@pytest.fixture
def load(tmp_path):
    """Diagnostics of main.gdml, given (materials, material, extra) per file.

    Each file has one box volume "<file>_world" of that material."""

    def write(name, materials="", material="Silicon", daughters="", setup=None):
        if setup is None:
            setup = f'<setup name="Default" version="1.0"><world ref="{name}_world"/></setup>'
        path = tmp_path / f"{name}.gdml"
        path.write_text(
            f"""<gdml><define/><materials>{materials}</materials>
<solids><box name="{name}_box" x="10" y="10" z="10"/></solids>
<structure><volume name="{name}_world"><materialref ref="{material}"/>
<solidref ref="{name}_box"/>{daughters}</volume></structure>{setup}</gdml>""",
            encoding="utf-8",
        )
        return path

    def load(main, **files):
        for name, options in files.items():
            write(name, **options)
        geometry = Geometry.load(write("main", **main), backend="python")
        return [(d.code, d.severity, d.identifier) for d in geometry.diagnostics]

    return load


UNDEFINED = [("undefined-material", "warning", "Silicon")]


@pytest.mark.parametrize(
    "main, expected",
    [
        ({"materials": SILICON}, []),
        ({"materials": WRITTEN}, []),
        ({"materials": SILICON, "material": "Silicon0x7f00"}, []),
        ({"material": "G4_Si"}, []),
        ({}, UNDEFINED),
        # An element is not a material.
        (
            {"materials": SILICON.replace("material", "element")},
            UNDEFINED,
        ),
    ],
)
def test_a_material_must_be_defined_or_in_the_geant4_database(load, main, expected):
    assert load(main) == expected


def test_volumes_that_are_never_placed_are_checked_too(load):
    main = {"materials": SILICON}
    main["setup"] = (
        '<setup name="Default" version="1.0"><world ref="main_world"/></setup>'
    )
    assert load(main) == []
    unused = (
        '</volume><volume name="unused"><materialref ref="Nope"/>'
        '<solidref ref="main_box"/>'
    )
    assert load({**main, "daughters": unused}) == [
        ("undefined-material", "warning", "Nope")
    ]


def test_files_share_the_materials_read_before(load):
    both = CHILD.format("a") + CHILD.format("b")
    defines, uses = {"materials": SILICON}, {}
    # The main file's materials, and those of a file read earlier.
    assert load({**defines, "daughters": CHILD.format("a")}, a=uses) == []
    assert load({"material": "G4_AIR", "daughters": both}, a=defines, b=uses) == []
    # Not those of a file read later.
    assert (
        load({"material": "G4_AIR", "daughters": both}, a=uses, b=defines) == UNDEFINED
    )
    assert load({"daughters": CHILD.format("a")}, a=defines) == UNDEFINED


@pytest.mark.parametrize("setup", ["", '<setup name="Default" version="1.0"/>'])
def test_a_file_without_a_world_in_setup(load, setup):
    missing = ("missing-setup", "warning")
    assert load({"materials": SILICON, "setup": setup}) == [(*missing, "main.gdml")]
    child = {"setup": setup}
    whole = {"materials": SILICON, "daughters": CHILD.format("a")}
    assert load(whole, a=child) == [(*missing, "a.gdml")]
    # A named volume needs no world.
    named = whole["daughters"].replace('.gdml"', '.gdml" volname="a_world"')
    assert load({**whole, "daughters": named}, a=child) == []


def test_the_messages_name_the_file_and_the_plain_volume(load, tmp_path):
    load({"materials": SILICON, "daughters": CHILD.format("a")}, a={"setup": ""})
    (diagnostic,) = Geometry.load(tmp_path / "main.gdml", backend="python").diagnostics
    assert diagnostic.message.startswith("a.gdml has no <setup>")
    assert "'a_world'" in diagnostic.message
