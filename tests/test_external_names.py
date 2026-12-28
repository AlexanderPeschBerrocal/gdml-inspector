"""Solid and volume names shared by a main file and its external files.

Geant4 looks both up in global stores, so the first definition it reads is used
in every file. The expected results were checked with Geant4 11.4's reader.
"""

import pytest

from gdml_inspector.api import Geometry

SI = '<materialref ref="G4_Si"/>'


def box(name, size):
    return f'<box name="{name}" x="{size}" y="{size}" z="{size}" lunit="mm"/>'


def volume(name, solid, daughters=""):
    return f'<volume name="{name}">{SI}<solidref ref="{solid}"/>{daughters}</volume>'


def place(name, ref):
    return f'<physvol name="{name}"><volumeref ref="{ref}"/></physvol>'


def place_file(name, file, volname=""):
    volname = f' volname="{volname}"' if volname else ""
    return f'<physvol name="{name}"><file name="{file}.gdml"{volname}/></physvol>'


@pytest.fixture
def load(write_gdml, tmp_path):
    """Load a main file and its external files, each (solids, structure, world)."""

    def load(main, **files):
        for name, (solids, structure, world) in files.items():
            path = write_gdml(solids=solids, structure=structure, world=world)
            path.rename(tmp_path / f"{name}.gdml")
        solids, structure, world = main
        path = write_gdml(solids=solids, structure=structure, world=world)
        geometry = Geometry.load(
            path.rename(tmp_path / "main.gdml"),
            backend="python",
            include_containers=True,
            include_world=True,
        )
        sizes = {}
        for placement in geometry.placements:
            xs = [p[0] for t in geometry.solids[placement.solid].triangles for p in t]
            sizes[placement.path] = max(xs) - min(xs)
        return sizes, [(d.severity, d.message) for d in geometry.diagnostics]

    return load


# A 10 mm box "s" in volume "leaf", inside volume "part".
PART = (
    box("s", 10) + box("part_box", 100),
    volume("leaf", "s") + volume("part", "part_box", place("in", "leaf")),
    "part",
)


def duplicate(kind, name, file, first):
    message = f"Duplicate GDML {kind} definition: {name} in {file}.gdml"
    return ("warning", f"{message} (using the first, from {first}.gdml)")


def test_an_external_file_uses_a_solid_of_the_main_file(load):
    main = volume("main", "world_box", place_file("f", "part"))
    sizes, diagnostics = load((box("s", 50), main, "main"), part=PART)
    assert sizes == {"main": 1000, "main/f": 100, "main/f/in": 50}
    assert diagnostics == [duplicate("solid", "s", "part", "main")]


def test_external_file_and_its_solids_in_later_sections(load):
    main = (
        volume("unused", "world_box")
        + "</structure><structure>"
        + volume("main", "world_box", place_file("f", "part"))
    )
    part = ("</solids><solids>" + box("s", 10), volume("part", "s"), "part")
    sizes, diagnostics = load(("", main, "main"), part=part)
    assert sizes == {"main": 1000, "main/f": 10}
    assert diagnostics == []


def test_an_external_file_uses_a_volume_of_the_main_file(load):
    main = volume("leaf", "q") + volume("main", "world_box", place_file("f", "part"))
    sizes, diagnostics = load((box("q", 50), main, "main"), part=PART)
    assert sizes["main/f/in"] == 50
    assert diagnostics == [duplicate("volume", "leaf", "part", "main")]


def test_volname_can_name_a_volume_of_the_main_file(load):
    main = volume("leaf", "q") + volume(
        "main", "world_box", place_file("f", "part", "leaf")
    )
    sizes, _ = load((box("q", 50), main, "main"), part=PART)
    assert sizes == {"main": 1000, "main/f": 50}


def test_the_main_file_uses_a_volume_of_a_file_read_earlier(load):
    main = (
        volume("a", "world_box", place_file("f", "part"))
        + volume("leaf", "q")
        + volume("main", "world_box", place("a", "a") + place("l", "leaf"))
    )
    sizes, diagnostics = load((box("q", 50), main, "main"), part=PART)
    assert sizes["main/l"] == 10
    assert diagnostics == [duplicate("volume", "leaf", "main", "part")]


def test_the_main_world_can_come_from_an_external_file(load):
    main = volume("a", "world_box", place_file("f", "part")) + volume(
        "part", "world_box", place("a", "a")
    )
    sizes, diagnostics = load(("", main, "part"), part=PART)
    assert sorted(sizes.values()) == [10, 100]
    assert diagnostics == [duplicate("volume", "part", "main", "part")]


def test_the_first_of_two_external_files_is_used(load):
    other = (
        box("s", 30) + box("other_box", 100),
        volume("leaf", "s") + volume("other", "other_box", place("in", "leaf")),
        "other",
    )
    main = volume(
        "main", "world_box", place_file("f", "part") + place_file("g", "other")
    )
    sizes, diagnostics = load(("", main, "main"), part=PART, other=other)
    assert (sizes["main/f/in"], sizes["main/g/in"]) == (10, 10)
    # The solid of the unused volume is reported as well.
    assert duplicate("volume", "leaf", "other", "part") in diagnostics
    assert {severity for severity, _ in diagnostics} == {"warning"}


def test_a_nested_file_uses_the_solids_of_the_file_that_places_it(load):
    middle = (
        box("s", 20) + box("middle_box", 200),
        volume("middle", "middle_box", place_file("n", "part")),
        "middle",
    )
    main = volume(
        "main", "world_box", place_file("f", "middle") + place_file("g", "part")
    )
    sizes, diagnostics = load(("", main, "main"), middle=middle, part=PART)
    assert (sizes["main/f/n/in"], sizes["main/g/in"]) == (20, 20)
    assert diagnostics == [duplicate("solid", "s", "part", "middle")]


def test_a_boolean_uses_an_operand_of_the_main_file(load):
    part = (
        box("s", 10) + '<union name="u"><first ref="s"/><second ref="s"/></union>',
        volume("part", "u"),
        "part",
    )
    main = volume("main", "world_box", place_file("f", "part"))
    sizes, _ = load((box("s", 50), main, "main"), part=part)
    assert sizes["main/f"] == 50


def test_the_main_file_can_place_a_volume_only_an_external_file_defines(load):
    main = volume("main", "world_box", place_file("f", "part") + place("u", "leaf"))
    sizes, diagnostics = load(("", main, "main"), part=PART)
    assert sizes["main/u"] == 10
    assert not diagnostics


def test_assemblies_stay_separate_per_file(load):
    def group(ref):
        return f'<assembly name="group">{place("i", ref)}</assembly>'

    part = (
        box("s", 10),
        volume("leaf", "s") + group("leaf") + volume("part", "s", place("g", "group")),
        "part",
    )
    main = (
        volume("big", "q")
        + group("big")
        + volume("main", "world_box", place_file("f", "part") + place("g", "group"))
    )
    sizes, diagnostics = load((box("q", 50), main, "main"), part=part)
    assert (sizes["main/f/g/i"], sizes["main/g/i"]) == (10, 50)
    assert not diagnostics


def test_identical_solids_are_not_reported(load):
    main = volume("main", "world_box", place_file("f", "part"))
    _, diagnostics = load((box("s", 10), main, "main"), part=PART)
    assert not diagnostics


@pytest.mark.parametrize("nested", [False, True])
def test_a_volume_placed_inside_its_namesake_is_an_error_but_drawn(load, nested):
    middle = ("", volume("middle", "world_box", place_file("n", "part")), "middle")
    main = volume("part", "world_box", place_file("f", "middle" if nested else "part"))
    sizes, ((severity, message),) = load(("", main, "part"), middle=middle, part=PART)
    prefix = "part/f/n" if nested else "part/f"
    assert (sizes[prefix], sizes[f"{prefix}/in"]) == (100, 10)
    assert severity == "error"
    assert (
        "part.gdml places its volume 'part' inside the volume 'part' of main" in message
    )


def test_the_unused_world_of_a_part_file_may_share_the_main_worlds_name(load):
    main = volume("part", "world_box", place_file("f", "part", "leaf"))
    sizes, diagnostics = load(("", main, "part"), part=PART)
    assert sizes == {"part": 1000, "part/f": 10}
    assert not diagnostics
