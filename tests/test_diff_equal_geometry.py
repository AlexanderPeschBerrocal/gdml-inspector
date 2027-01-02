"""``--diff`` finds no difference between two ways to write one geometry (#248, #214).

Each equal pair was read with Geant4 11.4.0, which gives both the same names, solids
and materials. Next to each pair is a real change, which must still be found.
"""

import pytest

from gdml_inspector import compare, diff
from gdml_inspector import geometry as geometry_module
from gdml_inspector.semantic import build_model

BOXES = """<box name="shape" x="2" y="4" z="6" lunit="mm"/>
<box name="wide" x="8" y="4" z="6" lunit="mm"/>
<box name="mother_box" x="40" y="40" z="40" lunit="mm"/>"""
OPTICAL = '<opticalsurface name="o" model="1" finish="0" type="0" value="0.5"/>'
NONE = {"added": 0, "removed": 0, "changed": 0, "ambiguous": 0, "uncomparable": 0}
MIRROR = '<scale name="s" x="1" y="1" z="-1"/>'


def volume(name, daughters="", *, solid="shape", ref="G4_Si"):
    return (
        f'<volume name="{name}"><materialref ref="{ref}"/><solidref ref="{solid}"/>'
        f"{daughters}</volume>"
    )


def place(name, x, ref="leaf", extra=""):
    label = "" if name is None else f'name="{name}"'
    return (
        f'<physvol {label}><volumeref ref="{ref}"/>'
        f'<position name="pos" x="{x}" unit="mm"/>{extra}</physvol>'
    )


def border(first, second):
    return (
        f'<bordersurface name="b{first}{second}" surfaceproperty="o">'
        f'<physvolref ref="{first}"/><physvolref ref="{second}"/></bordersurface>'
    )


@pytest.fixture
def geometry(write_gdml):
    def write(placed, *, volumes=None, surfaces="", solids="", define="", materials=""):
        return write_gdml(
            define=define,
            materials=materials,
            solids=BOXES + OPTICAL + solids,
            structure=(volume("leaf") if volumes is None else volumes)
            + volume("world", placed, solid="world_box")
            + surfaces,
        )

    return write


def report(path_a, path_b):
    return diff.build_report(build_model(path_a), build_model(path_b))


def assert_equal(path_a, path_b):
    for pair in (path_a, path_b), (path_b, path_a):
        result = report(*pair)
        assert {key: result["summary"][key] for key in NONE} == NONE
        assert result["complete"] is True


def changed(path_a, path_b):
    """The raw paths and what changed, the same in both directions."""
    found = []
    for pair in (path_a, path_b), (path_b, path_a):
        result = report(*pair)
        entries = result["changed"]
        others = {key: n for key, n in result["summary"].items() if key in NONE}
        assert entries and others == NONE | {"changed": len(entries)}
        skip = {"pathA", "pathB", "semanticPath"}
        found.append(
            {(e["pathA"], e["pathB"], *sorted(set(e) - skip)) for e in entries}
        )
    assert found[0] == {(a, b, *rest) for b, a, *rest in found[1]}
    return found[0]


# --- Addresses in front of the number of a copy (#248) -------------------------

REPLICA = """<replicavol number="4"><volumeref ref="{ref}"/><replicate_along_axis>
<direction x="1"/><width value="10" unit="mm"/><offset value="0" unit="mm"/>
</replicate_along_axis></replicavol>"""
DIVISION = """<divisionvol axis="kXAxis" number="4" width="10" offset="0" unit="mm">
<volumeref ref="{ref}"/></divisionvol>"""
PARAMETERS = "".join(
    f'<parameters number="{i}"><position name="q" x="{9 * i}"/>'
    f'<box_dimensions x="{i}" y="2" z="3" lunit="mm"/></parameters>'
    for i in (1, 2)
)
PARAMETERISED = f"""<paramvol ncopies="2"><volumeref ref="{{ref}}"/>
<parameterised_position_size>{PARAMETERS}</parameterised_position_size></paramvol>"""


def test_names_without_the_address_of_a_numbered_copy():
    for name, expected in {
        "Cube0x78f900[0]": "Cube[0]",
        "Cube0x78f900": "Cube",
        "Cube0x78f900[i]": "Cube0x78f900[i]",
        "Cube0x1_left": "Cube0x1_left",
        "a0x1/b": "a0x1/b",  # the address ends the name of a path, not of this one
    }.items():
        assert geometry_module.semantic_name(name) == expected
    path = geometry_module.semantic_path("W0x1/M0x2/Cube0x78f900[12]")
    assert path == "W/M/Cube[12]"


@pytest.mark.parametrize("copies", [REPLICA, DIVISION, PARAMETERISED])
def test_new_addresses_of_numbered_copies(geometry, copies):
    def write(cube, mother, ref="G4_Si"):
        return geometry(
            place("m", 0, mother),
            solids='<box name="slice" x="10" y="40" z="40" lunit="mm"/>',
            volumes=volume(cube, solid="slice", ref=ref)
            + volume(mother, copies.format(ref=cube), solid="mother_box"),
        )

    a = write("Cube0x78f900", "M0x10000")
    assert_equal(a, write("Cube0x6a10", "M0x2f"))
    assert_equal(a, write("Cube", "M"))
    found = changed(a, write("Cube0x6a10", "M0x2f", "Galactic"))
    assert {entry[2:] for entry in found} == {("material",)}
    assert ("world/m/Cube0x78f900[1]", "world/m/Cube0x6a10[1]", "material") in found


# --- Unnamed placements (#248) -------------------------------------------------


def test_an_unnamed_placement_has_the_name_that_geant4_gives_it(geometry):
    unnamed = geometry(place(None, 0) + place(None, 20) + place(None, 40, extra=MIRROR))
    # As Geant4 writes it.
    named = place("leaf_PV0x10", 0) + place("leaf_PV0x20", 20)
    written = geometry(named + place("leaf_refl_PV0x30", 40, extra=MIRROR))
    assert_equal(unnamed, written)
    assert report(unnamed, written)["summary"]["unchanged"] == 4
    moved = geometry(named + place("leaf_refl_PV0x30", 41, extra=MIRROR))
    assert changed(unnamed, moved) == {
        ("world/leaf", "world/leaf_refl_PV0x30", "translation")
    }


def test_an_unnamed_placement_keeps_the_name_of_its_volume(geometry):
    """Both ways to call it worked before, so the file decides between them."""
    unnamed = geometry(place(None, 0))
    assert_equal(unnamed, geometry(place(None, 0)))
    assert_equal(unnamed, geometry(place("leaf", 0)))
    other = report(unnamed, geometry(place("leaf_pv", 0)))
    assert (other["summary"]["added"], other["summary"]["removed"]) == (1, 1)
    # Geant4 cuts a name at the address, so here it takes only the name of the volume.
    address = geometry(place(None, 0, "leaf0x1"), volumes=volume("leaf0x1"))
    assert_equal(address, geometry(place("leaf0x20", 0)))
    assert_equal(address, unnamed)


def test_a_renamed_neighbour_of_an_unnamed_placement_is_found(geometry):
    a = geometry(place(None, 0) + place("leaf_PV", 20))
    b = geometry(place(None, 0) + place("leaf", 20))
    for pair in (a, b), (b, a):
        summary = report(*pair)["summary"]
        assert summary["added"] + summary["removed"] + summary["ambiguous"] > 0


def test_paths_and_surfaces_below_unnamed_placements(geometry):
    def write(module, cell, surface=True):
        volumes = volume("leaf") + volume(
            "M", place(cell, 0) + place("w", 20), solid="mother_box"
        )
        return geometry(
            place(module, 0, "M") + place(module, 100, "M"),
            volumes=volumes,
            surfaces=border("leaf_PV", "w") if surface else "",
        )

    a, b = write(None, None), write("M_PV", "leaf_PV")
    assert_equal(a, b)
    found = changed(a, write("M_PV", "leaf_PV", surface=False))
    assert {entry[1:] for entry in found} == {
        ("world/M_PV/leaf_PV", "borderSurfaces"),
        ("world/M_PV/w", "borderSurfaces"),
    }
    # The viewers show the names of the file, so the report has both.
    (entry, *_) = report(a, write("M_PV", "leaf_PV", surface=False))["changed"]
    assert entry["pathA"] == "world/M/leaf"
    assert entry["semanticPath"] == "world/M_PV/leaf_PV"


def test_unnamed_placements_in_a_loop(geometry):
    loop = (
        '<loop for="i" from="0" to="2" step="1"><physvol><volumeref ref="leaf"/>'
        '<position name="q" x="i*20" unit="mm"/></physvol></loop>'
    )
    a = geometry(loop, define='<variable name="i" value="0"/>')
    written = [place(f"leaf_PV0x{i + 1}", 20 * i) for i in range(3)]
    assert_equal(a, geometry("".join(written)))


# --- Addresses that occur in both files (#214) ---------------------------------


def copies(positions, first, **options):
    return "".join(
        place(f"c0x{first + 0x40 * i:x}", x, **options) for i, x in enumerate(positions)
    )


def test_addresses_that_are_shifted_by_one_place(geometry):
    a = geometry(copies([0, 10, 20], 0x10000))
    assert_equal(a, geometry(copies([0, 10, 20], 0x10040)))
    assert_equal(a, geometry(copies([20, 0, 10], 0x10000)))
    # One copy moved: only this one is reported, whatever its address is.
    assert changed(a, geometry(copies([0, 10, 25], 0x10040))) == {
        ("world/c0x10080", "world/c0x100c0", "translation")
    }
    # All of them have another material: nothing else changed.
    other = geometry(
        copies([0, 10, 20], 0x10040), volumes=volume("leaf", ref="Galactic")
    )
    assert {entry[2:] for entry in changed(a, other)} == {("material",)}


def test_equal_addresses_still_pair_copies_that_moved(geometry):
    a = geometry(copies([0, 10, 20, 30], 0x10000))
    b = geometry(copies([0, 10, 25, 36], 0x10000))
    assert changed(a, b) == {
        (f"world/{name}", f"world/{name}", "translation")
        for name in ("c0x10080", "c0x100c0")
    }


def test_names_without_address_are_never_exchanged(geometry):
    a = geometry(place("c[0]", 0) + place("c[1]", 10) + place("d", 20))
    b = geometry(place("c[0]", 10) + place("c[1]", 0) + place("d", 20))
    assert {entry[0] for entry in changed(a, b)} == {"world/c[0]", "world/c[1]"}


@pytest.mark.parametrize("names", [("px0x0", "px0x1"), ("cell10x10", "cell10x20")])
@pytest.mark.parametrize("mothers", [("M", "M"), ("M0x78f900", "M0x6a1000")])
def test_an_index_that_looks_like_an_address(geometry, names, mothers):
    """Geant4 reads both names as px, but the copies can be told apart."""

    def write(mother, *placed):
        inner = "".join(place(name, x) for name, x in placed)
        volumes = volume("leaf") + volume(mother, inner, solid="mother_box")
        return geometry(place(mother, 0, mother), volumes=volumes)

    (first, second), (old, new) = names, mothers
    a = write(old, (first, 0), (second, 10))
    assert_equal(a, write(new, (second, 10), (first, 0)))
    assert changed(a, write(new, (first, 10), (second, 0))) == {
        (f"world/{old}/{name}", f"world/{new}/{name}", "translation") for name in names
    }
    # Another index for a copy that stays in place, as with a new address.
    assert_equal(a, write(new, (first, 0), (f"{second}7", 10)))


def test_copies_that_root_numbers_again(geometry):
    """ROOT exports cells as cell_1, cell_10x1, cell_10x2, in the order of the file."""

    def write(*positions, names=("cell_1", "cell_10x1", "cell_10x2", "cell_10x3")):
        placed = zip(names, positions, strict=False)
        return geometry("".join(place(name, x) for name, x in placed))

    a = write(0, 10, 20, 30)
    for b in write(10, 20, 30), write(0, 20, 30):
        for pair, count in ((a, b), "removed"), ((b, a), "added"):
            summary = report(*pair)["summary"]
            assert summary[count] + summary["ambiguous"] == 1
            assert summary["changed"] == 0


def test_a_name_without_index_is_not_an_index(geometry):
    """One cell removed, and the other one written again by Geant4."""
    a = geometry(place("cell_1", 0) + place("cell_10x1", 100))
    b = geometry(place("cell_10xb1f320", 100))
    for pair in (a, b), (b, a):
        assert report(*pair)["summary"]["changed"] == 0


def test_copies_that_exchange_their_numbers(geometry):
    def write(first, second):
        placed = copies([0], 0x10000) + copies([10], 0x10040)
        placed = placed.replace("<physvol", f'<physvol copynumber="{first}"', 1)
        place_2 = placed.rindex("<physvol ")
        number = f'<physvol copynumber="{second}" '
        return geometry(placed[:place_2] + number + placed[place_2 + 9 :])

    found = changed(write(1, 2), write(2, 1))
    assert {entry[2:] for entry in found} == {("copynumber",)} and len(found) == 2


def test_daughters_that_change_their_mother(geometry):
    """All placements stay where they are, but each daughter is in the other mother."""

    def write(first, second):
        volumes = volume("leaf") + "".join(
            volume(name, place("c", x), solid="mother_box")
            for name, x in (("M0x1", first), ("M0x2", second))
        )
        placed = place("m0x10", 0, "M0x1") + place("m0x20", 10, "M0x2")
        return geometry(placed, volumes=volumes)

    found = changed(write(5, 5), write(15, -5))
    assert {entry[2:] for entry in found} == {("translation",)}


def test_copies_that_exchange_their_places_but_not_their_surfaces(geometry):
    """c0x1 goes to the place of c0x2. The surfaces still name the same placements, so
    they are now between others."""

    def write(first, second):
        placed = place("c0x1", first) + place("c0x2", second)
        return geometry(
            placed + place("w0x1", 30) + place("w0x2", 40),
            surfaces=border("c0x1", "w0x1") + border("c0x2", "w0x2"),
        )

    found = changed(write(0, 10), write(10, 0))
    assert found == {
        (f"world/{name}", f"world/{name}", "translation") for name in ("c0x1", "c0x2")
    }


def surfaces_between(geometry, pairs, start=10001):
    def name(kind, i):
        return f"{kind}0x{start + i}"

    places = [
        (kind, i, x + 10 * i) for i in range(2) for kind, x in (("c", 0), ("w", 50))
    ]
    placed = "".join(place(name(kind, i), x) for kind, i, x in places)
    surfaces = "".join(border(name("c", i), name("w", j)) for i, j in pairs)
    return geometry(placed, surfaces=surfaces)


@pytest.mark.parametrize("start", [10001, 10002, 70000])
def test_surfaces_that_lead_to_another_copy(geometry, start):
    """The paths of the partners differ only in the address, so this is no change of a
    placement, but the comparison must not say that the files are equal."""
    a = surfaces_between(geometry, [(0, 0), (1, 1)])
    assert_equal(a, surfaces_between(geometry, [(0, 0), (1, 1)], start))
    b = surfaces_between(geometry, [(0, 1), (1, 0)], start)
    for pair in (a, b), (b, a):
        result = report(*pair)
        assert result["complete"] is False
        (reason,) = result["incompleteReasons"]
        assert reason.startswith("The border surfaces of world/")
        assert "lead to other copies" in reason
        assert reason in result["limitations"]


def test_surfaces_that_are_exchanged_between_copies(geometry):
    """Each placement has one surface of both kinds, before and after."""

    def write(*surfaces):
        pairs = [(c, w) for c in ("c0x1", "c0x2") for w in ("w0x1", "w0x2")]
        other = OPTICAL.replace('name="o"', 'name="p"').replace("0.5", "0.7")
        return geometry(
            place("c0x1", 0)
            + place("c0x2", 10)
            + place("w0x1", 50)
            + place("w0x2", 60),
            solids=other,
            surfaces="".join(
                border(*pair).replace('"o"', f'"{surface}"')
                for pair, surface in zip(pairs, surfaces, strict=True)
            ),
        )

    a = write(*"oppo")
    assert_equal(a, write(*"oppo"))
    result = report(a, write(*"poop"))
    assert result["complete"] is False
    assert "lead to other copies" in result["incompleteReasons"][0]


def test_compare_shows_the_same_pairs(geometry, tmp_path, capsys):
    a = geometry(place(None, 0) + copies([0, 10, 20], 0x10000))
    b = geometry(place("leaf_PV0x7", 0) + copies([0, 10, 25], 0x10040))
    for second, count in ((b, 1), (a, 0)):
        out = tmp_path / "compare.html"
        assert compare.main([str(a), str(second), "--out", str(out)]) == 0
        assert (
            f"Changes: 0 added, 0 removed, {count} changed, 0 ambiguous, 0 uncomparable\n"
            in capsys.readouterr().out
        )
    (item,) = compare.change_items(report(a, b), {}, {})
    assert (item["pathsA"], item["pathsB"]) == (["world/c0x10080"], ["world/c0x100c0"])
