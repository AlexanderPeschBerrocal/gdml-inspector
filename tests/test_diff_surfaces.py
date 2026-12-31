"""``--diff`` compares optical surfaces and what they belong to (#245).

What Geant4 makes of each file here was checked with Geant4 11.4.0: the surface tables
after reading it, and the surfaces of every placed volume.
"""

import json
from collections import Counter

import pytest

from gdml_inspector import compare, diff
from gdml_inspector.semantic import build_model

SAME = {"added": 0, "removed": 0, "changed": 0, "ambiguous": 0, "uncomparable": 0}
METAL = 'model="unified" finish="polished" type="dielectric_metal" value="0.8"'
SOLIDS = """<box name="shape" x="2" y="2" z="2" lunit="mm"/>
<box name="mother_box" x="20" y="20" z="20" lunit="mm"/>"""
TABLE = '<matrix name="r" coldim="2" values="1 0.1 2 0.2 3 0.3"/>'


def optical(name="o", attributes=METAL, properties=""):
    return f'<opticalsurface name="{name}" {attributes}>{properties}</opticalsurface>'


def prop(name, ref):
    return f'<property name="{name}" ref="{ref}"/>'


def skin(surface="o", volume="S", name="k"):
    return (
        f'<skinsurface name="{name}" surfaceproperty="{surface}">'
        f'<volumeref ref="{volume}"/></skinsurface>'
    )


def border(first, second, surface="o", name="b"):
    return (
        f'<bordersurface name="{name}" surfaceproperty="{surface}">'
        f'<physvolref ref="{first}"/><physvolref ref="{second}"/></bordersurface>'
    )


def volume(name, daughters="", solid="shape"):
    return (
        f'<volume name="{name}"><materialref ref="G4_Si"/><solidref ref="{solid}"/>'
        f"{daughters}</volume>"
    )


def place(name, z, ref="S", extra=""):
    label = f'name="{name}"' if name else ""
    return (
        f'<physvol {label}><volumeref ref="{ref}"/>'
        f'<position z="{z}" unit="mm"/>{extra}</physvol>'
    )


PAIR = place("a", -5) + place("c", 5)


@pytest.fixture
def model(write_gdml):
    def build(
        surfaces="", *, opticals=None, volumes=None, placed=PAIR, solids="", define=""
    ):
        world = volume("world", placed, "world_box")
        path = write_gdml(
            define=define,
            solids=SOLIDS + (optical() if opticals is None else opticals) + solids,
            structure=(volume("S") if volumes is None else volumes) + world + surfaces,
        )
        return build_model(path)

    return build


def assert_same(a, b):
    report = diff.build_report(a, b)
    assert {key: report["summary"][key] for key in SAME} == SAME
    assert report["complete"] is True


def changes(a, b, complete=True):
    report = diff.build_report(a, b)
    assert report["complete"] is complete
    skip = {"pathA", "pathB", "semanticPath"}
    return {
        entry["semanticPath"]: {k: v for k, v in entry.items() if k not in skip}
        for entry in report["changed"]
    }


def partners(placement):
    """The closest second placement of each border surface that starts here."""
    borders = [border for border in placement.borders if border.first]
    return [border.partners.closest(placement.path)[0] for border in borders]


# --- What an optical surface is ------------------------------------------------


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (METAL, 'model="1" finish="0" type="0" value="2*0.4"'),
        (
            'model="LUT" finish="etchedvm2000glue" type="dielectric_LUT"',
            'model="2" finish="21" type="2"',
        ),
        (
            'model="DAVIS" finish="Detector_LUT" type="dielectric_LUTDAVIS"',
            'model="3" finish="38" type="3"',
        ),
        # Geant4 takes any text that it does not know for the last enumerator.
        (
            'model="glisur" finish="Polished" type="foo" value="0"',
            'model="0" finish="Detector_LUT" type="x_ray" value=""',
        ),
    ],
)
def test_other_ways_to_write_a_surface_are_equal(model, old, new):
    a = model(skin(), opticals=optical(attributes=old))
    assert_same(a, model(skin(), opticals=optical(attributes=new)))


@pytest.mark.parametrize(
    ("old", "new", "key", "values"),
    [
        ('value="0.8"', 'value="0.1"', "value", (0.8, 0.1)),
        ("polished", "ground", "finish", ("polished", "ground")),
        ("unified", "glisur", "model", ("unified", "glisur")),
        ("dielectric_metal", "5", "type", ("dielectric_metal", "firsov")),
        # The default differs between reading with and without validation.
        ('model="unified"', "", "model", ("unified", None)),
    ],
)
def test_a_changed_surface_is_reported_for_its_volume(model, old, new, key, values):
    a = model(skin())
    b = model(skin(), opticals=optical(attributes=METAL.replace(old, new)))
    change = {"from": values[0], "to": values[1], "unit": ""}
    entry = {"volume": "S", "from": "o", "to": "o", "properties": {key: change}}
    expected = {"skinSurface": entry}
    assert changes(a, b) == {"world/a": expected, "world/c": expected}


def test_names_do_not_matter(model):
    a = model(skin() + border("a", "c"))
    renamed = skin("other", name="k2") + border("a", "c", "other", name="b2")
    assert_same(a, model(renamed, opticals=optical("other")))
    # Also of the volume, which is matched by its placements.
    placed = PAIR.replace('"S"', '"T"')
    b = model(skin(volume="T") + border("a", "c"), volumes=volume("T"), placed=placed)
    assert_same(a, b)


def test_property_tables_are_compared_as_geant4_reads_them(model):
    a = model(skin(), define=TABLE, opticals=optical(properties=prop("R", "r")))
    # In another order, with a third column and an address in the name.
    values = '<matrix name="m" coldim="3" values="3 0.3 9 1 0.1 9 2 0.2 9"/>'
    properties = prop("R0x12", "m")
    b = model(skin(), define=values, opticals=optical(properties=properties))
    assert_same(a, b)

    b = model(
        skin(),
        define=TABLE.replace("0.2", "0.5"),
        opticals=optical(properties=prop("R", "r")),
    )
    assert changes(a, b)["world/a"]["skinSurface"]["properties"] == {
        "property[R]": {
            "from": [3, 2],
            "to": [3, 2],
            "unit": "",
            "changedValues": 1,
            "firstChanges": [{"row": 2, "column": 2, "from": 0.2, "to": 0.5}],
        }
    }


def test_constant_properties(model):
    def build(values, extra=""):
        define = TABLE + f'<matrix name="k" coldim="1" values="{values}"/>'
        properties = extra + prop("R", "k")
        return model(skin(), define=define, opticals=optical(properties=properties))

    # Geant4 only reads the first value.
    assert_same(build("0.7"), build("0.7 0.8"))
    found = changes(build("0.7"), build("0.6"))["world/a"]["skinSurface"]
    change = {"from": 0.7, "to": 0.6, "unit": ""}
    assert found["properties"] == {"constantProperty[R]": change}
    # A constant does not replace a table of the same name.
    found = changes(build("0.7", prop("R", "r")), build("0.7"))["world/a"]
    assert list(found["skinSurface"]["properties"]) == ["property[R]"]


# --- What a surface belongs to -------------------------------------------------


def test_added_and_removed_surfaces(model):
    a, b = model(), model(skin() + border("a", "c"))
    found = changes(a, b)
    assert found["world/a"]["skinSurface"]["from"] is None
    assert found["world/a"]["skinSurface"]["to"] == "o"
    for path in ("world/a", "world/c"):
        (entry,) = found[path]["borderSurfaces"]
        assert (entry["first"], entry["second"]) == ("world/a", "world/c")
        assert (entry["from"], entry["to"]) == (None, "o")
    (entry,) = changes(b, a)["world/c"]["borderSurfaces"]
    assert (entry["from"], entry["to"]) == ("o", None)


def test_the_direction_of_a_border_surface_matters(model):
    a, b = model(border("a", "c")), model(border("c", "a"))
    pairs = [
        (entry["first"], entry["second"], entry["from"], entry["to"])
        for entry in changes(a, b)["world/a"]["borderSurfaces"]
    ]
    assert pairs == [
        ("world/c", "world/a", None, "o"),
        ("world/a", "world/c", "o", None),
    ]


def test_the_first_definition_counts(model):
    a = model(skin() + border("a", "c"))
    ground = METAL.replace("polished", "ground")
    b = model(
        skin()
        + skin("p", name="k2")
        + border("a", "c")
        + border("a", "c", "p", name="b2"),
        opticals=optical() + optical(attributes=ground) + optical("p", ground),
    )
    assert_same(a, b)


def test_surfaces_without_effect_do_not_count(model):
    a = model()
    unused = volume("S") + volume("unused", place("u", 0), "mother_box")
    b = model(skin(volume="unused") + border("a", "u"), volumes=unused)
    assert_same(a, b)
    assert_same(a, model(opticals=optical() + optical("p")))


def test_placement_names_as_in_geant4(model):
    # The first of a name counts, and one without a name is called after its volume.
    placed = place("a", -5) + place("a", 5) + place("", 15) + place("c", 0)
    b = model(border("a", "c") + border("S_PV", "a", name="b2"), placed=placed)
    borders = {
        (p.path, p.matrix[11]): [
            (b.first, b.partners.closest(p.path)[0]) for b in p.borders
        ]
        for p in b.placements
    }
    assert borders == {
        ("world", 0): [],
        ("world/a", -5): [(True, "world/c"), (False, "world/S")],
        ("world/a", 5): [],
        ("world/S", 15): [(True, "world/a")],
        ("world/c", 0): [(False, "world/a")],
    }


MIRROR = '<scale x="1" y="1" z="-1"/>'


def test_names_with_brackets_outside_loops(model):
    # Geant4 names the placements a_0, a_1, a_2_4b, S_1_PV and a.
    placed = (
        place("a[1]", 5) + place("a[2]", 10) + place("a[q,5]b", 15) + place("", 20, "T")
    )
    b = model(
        border("a_0", "a_1")
        + border("a_2_4b", "a", name="b2")
        + border("S_1_PV", "a_0", name="b3"),
        define='<constant name="q" value="3"/>',
        volumes=volume("S") + volume("S[2]"),
        placed=placed.replace('"T"', '"S[2]"') + place("a", 25),
    )
    assert not b.lost_surfaces
    found = {p.path: partners(p) for p in b.placements}
    assert found == {
        "world": [],
        "world/a[1]": ["world/a[2]"],
        "world/a[2]": [],
        "world/a[q,5]b": ["world/a"],
        "world/S[2]": ["world/a[1]"],
        "world/a": [],
    }
    # In a reference outside a loop, Geant4 does not solve the brackets.
    lost = model(border("a[1]", "a"), placed=placed.replace('"T"', '"S"'))
    assert lost.lost_surfaces == {"bordersurface": ["bordersurface 'b'"]}


def test_spaces_in_the_brackets_of_names(model):
    # Geant4 names the placements a_0_2, a_1, b_0_2 and b_1_2.
    options = {"define": '<constant name="q" value="3"/><variable name="i" value="1"/>'}
    loop = '<loop for="i" from="1" to="2" step="1">{}</loop>'
    b = model(
        border("a_0_2", "a_1") + loop.format(border("b[ i, q ]", "a_1")),
        placed=place("a[1, q]", 5)
        + place("a[ 2 ]", 10)
        + loop.format(place("b[i, q]", "20*i")),
        **options,
    )
    assert not b.lost_surfaces and not b.diagnostics
    found = {p.path: partners(p) for p in b.placements}
    assert found == {
        "world": [],
        "world/a[1, q]": ["world/a[ 2 ]"],
        "world/a[ 2 ]": [],
        "world/b_0_2": ["world/a[ 2 ]"],
        "world/b_1_2": ["world/a[ 2 ]"],
    }
    # Geant4 cannot evaluate an index of spaces.
    b = model(placed=loop.format(place("a[ ]", 5)), **options)
    assert [d["code"] for d in b.diagnostics] == ["unsupported-loop"]


def test_names_with_brackets_next_to_loops(model):
    loop = '<loop for="i" from="1" to="2" step="1">{}</loop>'
    # The variable is 1 before the loop and 2 after it: a_0, p, p, S_PV, S_PV, a_1.
    b = model(
        border("a_0", "p") + border("S_PV", "a_1", name="b2"),
        define='<variable name="i" value="1"/>',
        placed=place("a[i]", 5)
        + loop.format(place("p", "10*i") + place("", "100*i"))
        + place("a[i]", 50),
    )
    found = {p.matrix[11]: (p.path, partners(p)) for p in b.placements}
    assert found == {
        0: ("world", []),
        5: ("world/a[i]", ["world/p[0]"]),
        10: ("world/p[0]", []),
        20: ("world/p[1]", []),
        100: ("world/S[0]", ["world/a[i]"]),
        200: ("world/S[1]", []),
        50: ("world/a[i]", []),
    }


def test_names_with_brackets_in_external_files(write_gdml, tmp_path):
    part = write_gdml(
        define='<constant name="q" value="3"/>',
        solids=SOLIDS.replace("shape", "part_shape").replace("mother", "part"),
        structure=volume("P", solid="part_shape")
        + volume("part", place("l[q]", -3, "P"), "part_box"),
        world="part",
    )
    part.rename(tmp_path / "part.gdml")
    file = '<physvol name="f[2]"><file name="part.gdml"/></physvol>'
    main = write_gdml(
        solids=SOLIDS + optical(),
        structure=volume("S")
        + volume("world", place("a", -50) + file, "world_box")
        + border("f_1", "l_2"),
    )
    built = {p.path: p for p in build_model(main).placements}
    assert partners(built["world/f[2]"]) == ["world/f[2]/l[q]"]


def test_an_unnamed_external_file_whose_world_has_brackets(write_gdml, tmp_path):
    part = write_gdml(
        solids=SOLIDS.replace("shape", "part_shape").replace("mother", "part"),
        structure=volume("K[2]", solid="part_shape"),
        world="K[2]",
    )
    part.rename(tmp_path / "part.gdml")
    main = write_gdml(
        solids=SOLIDS + optical(),
        structure=volume("S")
        + volume(
            "world",
            place("a", -50) + '<physvol><file name="part.gdml"/></physvol>',
            "world_box",
        )
        + border("a", "K_1_PV"),
    )
    built = build_model(main)
    assert not built.lost_surfaces
    assert [len(p.borders) for p in built.placements] == [0, 1, 1]


def test_an_unnamed_mirrored_placement(model):
    placed = place("", 5, extra=MIRROR) + place("", 10) + place("a", 0)
    b = model(border("a", "S_refl_PV") + border("a", "S_PV", name="b2"), placed=placed)
    assert not b.lost_surfaces
    found = {p.matrix[11]: len(p.borders) for p in b.placements}
    assert found == {0: 2, 5: 1, 10: 1}
    assert model(border("a", "S_PV"), placed=place("", 5, extra=MIRROR)).lost_surfaces


@pytest.mark.parametrize("name", ["/dd/World", "//w", "/", "a//b/"])
def test_names_with_slashes(write_gdml, tmp_path, name):
    """These ran forever if the first name of a path begins with a slash."""

    def build(surfaces):
        placed = place("/a/b", -5) + place("c/", 5)
        structure = volume("S") + volume(name, placed, "world_box") + surfaces
        return write_gdml(solids=SOLIDS + optical(), structure=structure, world=name)

    a, b = build(border("/a/b", "c/")), build(border("c/", "/a/b"))
    assert diff.main([str(a), str(a)]) == 0
    assert diff.main([str(a), str(b)]) == 1
    output = tmp_path / "compare.html"
    options = ["--backend", "python", "--out", str(output)]
    assert compare.main([str(a), str(b), *options]) == 0
    assert output.exists()


@pytest.mark.parametrize("reverse", [False, True])
def test_copies_of_the_mother_of_the_other_placement(model, reverse):
    places = {"m1": 50, "m2": 100, "m0": 150, "x": 50, "y": 100}

    def build(copies, surface="o", daughter="l1", mother="M"):
        ends = [daughter, "w"] if reverse else ["w", daughter]
        ground = METAL.replace("polished", "ground")
        return model(
            border(*ends, surface) if surface else "",
            opticals=optical() + optical("p", ground),
            volumes=volume("S")
            + volume(mother, place("l1", -5) + place("l2", 5), "mother_box"),
            placed=place("w", 0)
            + "".join(place(copy, places[copy], mother) for copy in copies),
        )

    def pairs(b):
        entries = changes(a, b)["world/w"]["borderSurfaces"]
        assert all(
            entry["first" if not reverse else "second"] == "world/w"
            for entry in entries
        )
        other = "second" if not reverse else "first"
        return {(entry[other], entry["from"], entry["to"]) for entry in entries}

    a = build(["m1", "m2"])
    added = ["m1", "m2", "m0"]
    for copies in (added, ["m2"], ["x", "m2"], ["x", "y"]):
        report = diff.build_report(a, build(copies))
        assert report["summary"]["changed"] == 0 and report["complete"]
    assert_same(a, build(["m1", "m2"], mother="N"))
    # A real change is found, also if a copy is added at the same time.
    assert pairs(build(added, "p")) == {("world/m1/l1", "o", "p")}
    assert pairs(build(added, "")) == {("world/m1/l1", "o", None)}
    assert pairs(build(added, daughter="l2")) == {
        ("world/m1/l1", "o", None),
        ("world/m1/l2", None, "o"),
    }


def module(name, address="", shift=0):
    parts = place(f"c{address}", shift) + place(f"w{address}", 5)
    return volume(name, parts, "mother_box")


def modules(*names):
    return "".join(place(f"m{i}", 50 * i, name) for i, name in enumerate(names))


@pytest.fixture
def shared(model):
    """Three copies of one volume, with a surface between its two parts."""
    return model(
        border("c", "w"),
        volumes=volume("S") + module("M"),
        placed=modules("M", "M", "M"),
    )


@pytest.mark.parametrize("position", [0, 1, 2])
def test_a_copy_that_is_replaced_by_a_variant(model, shared, position):
    names = ["M", "M", "M"]
    names[position] = "V"

    def build(surfaces, shift=0):
        return model(
            border("c", "w") + surfaces,
            volumes=volume("S") + module("M") + module("V", "0x1", shift),
            placed=modules(*names),
            opticals=optical() + optical("p", METAL.replace("0.8", "0.1")),
        )

    # Only what moved, and not the surfaces, which are the same in each copy.
    moved = build(border("c0x1", "w0x1"), 1)
    for a, b in ((shared, moved), (moved, shared)):
        (entry,) = changes(a, b).items()
        assert entry[0] == f"world/m{position}/c"
        assert "borderSurfaces" not in entry[1]
        # Between the variant and the other copies, Geant4 has no surface any more.
        (text,) = diff.build_report(a, b)["limitations"]
        assert text.startswith("The border surfaces of 6 placement(s) changed only")
    pair = {"first": f"world/m{position}/c", "second": f"world/m{position}/w"}
    for surfaces, new in (("", None), (border("c0x1", "w0x1", "p"), "p")):
        found = changes(shared, build(surfaces))
        assert set(found) == set(pair.values())
        for change in found.values():
            (entry,) = change["borderSurfaces"]
            assert entry.items() >= {**pair, "from": "o", "to": new}.items()
            assert "count" not in entry


def test_a_shared_volume_written_as_separate_volumes(model, shared):
    ends = ["", "0x1", "0x2"]
    volumes = volume("S") + "".join(module(f"M{end}", end) for end in ends)
    placed = modules(*(f"M{end}" for end in ends))
    pairs = [border(f"c{i}", f"w{j}") for i in ends for j in ends]
    separate = model("".join(pairs), volumes=volumes, placed=placed)
    assert_same(shared, separate)
    assert_same(separate, shared)

    # Without the pairs between different copies, these are the only change. It is
    # listed, with one example for each placement.
    own = model("".join(pairs[::4]), volumes=volumes, placed=placed)
    for a, b in ((shared, own), (own, shared)):
        report = diff.build_report(a, b)
        assert report["summary"]["changed"] == 6
        assert not report["limitations"]
        for entry in report["changed"]:
            (surface,) = entry["borderSurfaces"]
            first, second = surface["first"], surface["second"]
            assert entry["semanticPath"] in (first, second)
            assert first.rpartition("/")[0] != second.rpartition("/")[0]
            assert {surface["from"], surface["to"]} == {"o", None}
    assert diff.main([str(shared.source), str(own.source)]) == 1


def test_equally_close_copies_are_counted(model):
    def build(surface):
        return model(
            border("p", "w", surface),
            opticals=optical() + optical("q", METAL.replace("0.8", "0.1")),
            volumes=volume("S") + module("M"),
            placed=place("p", 0) + modules("M", "M", "M"),
        )

    found = changes(build("o"), build("q"))
    assert set(found) == {"world/p", "world/m0/w", "world/m1/w", "world/m2/w"}
    (entry,) = found["world/p"]["borderSurfaces"]
    assert (entry["second"], entry["count"]) == ("world/m0/w", 3)
    assert "count" not in found["world/m1/w"]["borderSurfaces"][0]


def test_copies_with_the_same_path_written_as_separate_volumes(model):
    def build(names, surfaces, volumes):
        placed = place("p", 0) + place("m0x1", 50, names[0])
        placed += place("m0x2", 100, names[1])
        return model(surfaces, volumes=volume("S") + volumes, placed=placed)

    a = build("MM", border("p", "w"), module("M"))
    surfaces = border("p", "w") + border("p", "w0x1", name="b2")
    b = build("MN", surfaces, module("M") + module("N", "0x1"))
    assert_same(a, b)
    assert_same(b, a)


def test_a_surface_that_moves_to_another_mother(model):
    # Geant4 takes the l1 of the volume that is defined first.
    mothers = [volume(name, place("l1", 0), "mother_box") for name in "MN"]
    placed = place("w", 0) + place("m", 50, "M") + place("n", 90, "N")
    a, b = (
        model(border("w", "l1"), volumes=volume("S") + "".join(order), placed=placed)
        for order in (mothers, mothers[::-1])
    )
    entries = changes(a, b)["world/w"]["borderSurfaces"]
    assert [(e["second"], e["from"], e["to"]) for e in entries] == [
        ("world/m/l1", "o", None),
        ("world/n/l1", None, "o"),
    ]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (
            ("M0x11", "M0x12"),
            ("M0x11", "M0x12"),
        ),  # the same name except for the address
        (("M1", "M2"), ("M1", "M2")),
        (("M1", "M2"), ("N1", "N2")),
    ],
)
def test_partners_swapped_between_similar_modules(model, old, new):
    def build(names, borders):
        parts = (("crystal0x1", "wrap0x2"), ("crystal0x3", "wrap0x4"))
        volumes = "".join(
            volume(name, place(crystal, -5) + place(wrap, 5), "mother_box")
            for name, (crystal, wrap) in zip(names, parts, strict=True)
        )
        placed = place("mod1", -50, names[0]) + place("mod2", 50, names[1])
        return model(borders, volumes=volume("S") + volumes, placed=placed)

    straight = border("crystal0x1", "wrap0x2") + border("crystal0x3", "wrap0x4")
    crossed = border("crystal0x1", "wrap0x4") + border("crystal0x3", "wrap0x2")
    a, b = build(old, straight), build(new, crossed)
    assert_same(a, build(new, straight))
    for first, second in ((a, b), (b, a)):
        found = changes(first, second)
        ends = {f"world/mod{i}/{part}" for i in (1, 2) for part in ("crystal", "wrap")}
        assert set(found) == ends
        assert all(len(entry["borderSurfaces"]) == 2 for entry in found.values())
    # If only one of them moves, both of its ends are listed as well.
    found = changes(
        build(old, border("crystal0x1", "wrap0x2")),
        build(new, border("crystal0x1", "wrap0x4")),
    )
    assert set(found) == {"world/mod1/crystal", "world/mod1/wrap", "world/mod2/wrap"}


def test_the_order_of_the_files_does_not_matter_with_a_loose_tolerance(model):
    def build(*values):
        return model(
            border("w", "c0x1", "o1") + border("w", "c0x2", "o2"),
            opticals="".join(
                optical(f"o{i}", METAL.replace("0.8", value))
                for i, value in enumerate(values, 1)
            ),
            placed=place("w", 0) + place("c0x1", 5) + place("c0x2", 9),
        )

    # 0.505 is close to both others, but 0.5 only to 0.5025.
    a, b = build("0.505", "0.5"), build("0.509", "0.5025")
    for first, second in ((a, b), (b, a)):
        report = diff.build_report(first, second, relative_tolerance=0.01)
        assert report["summary"]["changed"] == 0


def test_many_different_surfaces_are_compared_in_pairs_of_similar_ones(
    model, monkeypatch
):
    count = 100

    def build(shift):
        cells = [f"cell0x{i + 16:x}" for i in range(count)]
        values = [f"{0.1 + 0.001 * i + shift}" for i in range(count)]
        return model(
            "".join(border("w", cell, f"o{i}") for i, cell in enumerate(cells)),
            opticals="".join(
                optical(f"o{i}", METAL.replace("0.8", value))
                for i, value in enumerate(values)
            ),
            placed=place("w", 0) + "".join(place(cell, 5) for cell in cells),
        )

    calls = []
    original = diff.compare_values
    monkeypatch.setattr(
        diff, "compare_values", lambda *args: calls.append(1) or original(*args)
    )
    a = build(0)
    # Within the tolerance they are equal, although the numbers are not.
    assert_same(a, build(1e-12))
    calls.clear()
    assert len(changes(a, build(0.0005))["world/w"]["borderSurfaces"]) == count
    assert len(calls) < 5 * count


def test_tables_with_exchanged_numbers_are_compared_in_few_pairs(model, monkeypatch):
    count = 100

    def build(shift):
        # All tables have the same sum.
        tables = [f"1 {i + shift} 2 {count - i - shift}" for i in range(count)]
        return model(
            "".join(border("w", f"c0x{i}", f"o{i}") for i in range(count)),
            define="".join(
                f'<matrix name="m{i}" coldim="2" values="{table}"/>'
                for i, table in enumerate(tables)
            ),
            opticals="".join(
                optical(f"o{i}", properties=prop("R", f"m{i}")) for i in range(count)
            ),
            placed=place("w", 0) + "".join(place(f"c0x{i}", 5) for i in range(count)),
        )

    calls = []
    original = diff.compare_values
    monkeypatch.setattr(
        diff, "compare_values", lambda *args: calls.append(1) or original(*args)
    )
    assert len(changes(build(0.1), build(0.6))["world/w"]["borderSurfaces"]) == count
    assert len(calls) < 5 * count


def test_a_surface_that_moves_to_a_copy_with_the_same_name(model):
    placed = (place("a", -5), place("a", 5), place("c", 0))
    a = model(border("c", "a"), placed="".join(placed))
    b = model(border("c", "a"), placed=placed[1] + placed[0] + placed[2])
    report = diff.build_report(a, b)
    assert report["summary"]["changed"] == 2
    assert {entry["semanticPath"] for entry in report["changed"]} == {"world/a"}


def test_many_surfaces_to_placements_that_differ_in_their_address(model):
    def build(value, count=50):
        cells = [f"cell0x{i + 16:x}" for i in range(count)]
        placed = place("water", 0) + "".join(
            place(cell, 5 * i) for i, cell in enumerate(cells, 1)
        )
        surfaces = "".join(border("water", cell) for cell in cells)
        metal = METAL.replace("0.8", value)
        return model(surfaces, placed=placed, opticals=optical(attributes=metal))

    assert_same(build("0.8"), build("0.8"))
    (entry,) = changes(build("0.8"), build("0.1"))["world/water"]["borderSurfaces"]
    assert entry["count"] == 50
    assert entry["properties"]["value"]["to"] == 0.1


class CountingSurfaces(list):
    """Counts the surfaces that are compared."""

    def __init__(self, monkeypatch):
        original = diff._Comparator._surface_changes

        def counted(comparator, a, b):
            self.append(len(a) + len(b))
            return original(comparator, a, b)

        monkeypatch.setattr(diff._Comparator, "_surface_changes", counted)


def test_many_pairs_that_differ_in_their_address(model, monkeypatch):
    count = 100
    compared = CountingSurfaces(monkeypatch)
    looked_up = []

    class Kind(Counter):
        def __iter__(self):
            looked_up.append(len(self))
            return super().__iter__()

    def build(value, start):
        names = [f"0x{i:x}" for i in range(start, start + count)]
        return model(
            "".join(border(f"c{n}", f"w{n}", name=f"b{n}") for n in names),
            placed="".join(
                place(f"c{n}", 5 * i) + place(f"w{n}", 5 * i + 1)
                for i, n in enumerate(names)
            ),
            opticals=optical(attributes=METAL.replace("0.8", value)),
        )

    monkeypatch.setattr(diff, "Counter", Kind)
    a = build("0.8", 16)
    assert_same(a, build("0.8", 5000))
    report = diff.build_report(a, build("0.1", 5000))
    assert report["summary"]["changed"] == 2 * count
    # Each placement has one surface, so nothing goes through those of all others.
    assert sum(compared) <= 10 * count
    assert count not in looked_up


def test_many_copies_that_differ_in_their_address(model, monkeypatch):
    count = 100
    compared = CountingSurfaces(monkeypatch)

    def build(value, start):
        return model(
            border("c", "w"),
            volumes=volume("S") + module("M"),
            placed="".join(place(f"m0x{start + i}", 50 * i, "M") for i in range(count)),
            opticals=optical(attributes=METAL.replace("0.8", value)),
        )

    a, b = build("0.8", 1000), build("0.1", 5000)
    borders = next(p.borders for p in a.placements if p.volume == "S")
    assert borders[0].partners.closest("world/m/c") == ["world/m/w"]
    report = diff.build_report(a, b)
    assert report["summary"]["changed"] == 2 * count
    assert all(
        entry["borderSurfaces"][0]["count"] == count for entry in report["changed"]
    )
    assert len(compared) <= 4  # all copies share their surfaces


def test_a_surface_of_a_placement_with_itself_is_listed_once(model):
    def build(surface, *ends):
        return model(
            border(*ends, surface),
            opticals=optical() + optical("q", METAL.replace("0.8", "0.1")),
            volumes=volume("S") + module("M"),
            placed=modules("M", "M"),
        )

    found = changes(build("o", "c", "c"), build("q", "c", "c"))
    assert set(found) == {"world/m0/c", "world/m1/c"}
    (entry,) = found["world/m0/c"]["borderSurfaces"]
    assert (entry["first"], entry["second"]) == ("world/m0/c", "world/m0/c")


@pytest.mark.parametrize("both", [False, True])
def test_surfaces_between_two_placements_with_the_same_path(model, both):
    def build(surface):
        back = border("c0x2", "c0x1", surface, name="b2") if both else ""
        return model(
            border("c0x1", "c0x2", surface) + back,
            opticals=optical() + optical("q", METAL.replace("0.8", "0.1")),
            placed=place("c0x1", 0) + place("c0x2", 5),
        )

    # These are different placements, so nothing is left out as a double.
    report = diff.build_report(build("o"), build("q"))
    listed = [len(entry["borderSurfaces"]) for entry in report["changed"]]
    assert listed == ([2, 2] if both else [1, 1])


def test_mirrored_copies_have_no_surfaces(model):
    mother = volume("L") + volume(
        "S", place("l1", -5, "L") + place("l2", 5, "L"), "mother_box"
    )
    mirror = '<scale x="1" y="1" z="-1"/>'
    placed = place("a", -15) + place("m", 15, extra=mirror)
    surfaces = skin(volume="L") + border("l1", "l2") + border("m", "a", name="b2")
    built = model(surfaces, volumes=mother, placed=placed)
    found = {p.path: (p.skin is not None, len(p.borders)) for p in built.placements}
    assert found == {
        "world": (False, 0),
        "world/a": (False, 1),
        "world/a/l1": (True, 1),
        "world/a/l2": (True, 1),
        "world/m": (False, 1),  # the placement itself is an ordinary one
        "world/m/l1": (False, 0),
        "world/m/l2": (False, 0),
    }


@pytest.mark.parametrize(
    ("daughter", "name"),
    [
        (
            '<replicavol name="rr" number="2"><volumeref ref="L"/><replicate_along_axis>'
            '<direction z="1"/><width value="10" unit="mm"/><offset value="0" unit="mm"/>'
            "</replicate_along_axis></replicavol>",
            "L_PV",
        ),
        (
            '<divisionvol name="dd" axis="kZAxis" number="2" width="10" offset="0" '
            'unit="mm"><volumeref ref="L"/></divisionvol>',
            "dd",
        ),
    ],
)
def test_border_surfaces_of_replicas_and_divisions(model, daughter, name):
    volumes = volume("L", solid="slice") + volume("S", daughter, "mother_box")
    options = {
        "volumes": volumes,
        "solids": '<box name="slice" x="20" y="20" z="10" lunit="mm"/>',
        "placed": place("a", -15) + place("c", 15),
    }
    a = model(border("a", name), **options)
    ground = optical(attributes=METAL.replace("polished", "ground"))
    b = model(border("a", name), opticals=ground, **options)
    found = changes(a, b)
    # In Geant4, the copies in both placements of S are one placement.
    copies = [entry for entry in found if "[" in entry]
    assert len(copies) == 4 and len(found) == 5
    assert all("borderSurfaces" in entry for entry in found.values())


def test_loops(model):
    def build(value):
        loop = '<loop for="i" from="1" to="2" step="1">{}</loop>'
        return model(
            define='<variable name="i" value="1"/>',
            opticals=loop.format(optical("o[i]", f'type="0" value="{value}"')),
            volumes=loop.format(volume("S[i]") + skin("o[i]", "S[i]", "k[i]")),
            placed=place("a", -5, "S_0") + place("c", 5, "S_1"),
        )

    values = [p.skin.description.values["value"] for p in build("i/10").placements[1:]]
    assert values == [("number", 0.1), ("number", 0.2)]
    found = changes(build("i/10"), build("i*i/10"))
    assert list(found) == ["world/c"]
    assert found["world/c"]["skinSurface"]["volume"] == "S_1"


def test_external_files_share_all_names(write_gdml, tmp_path):
    part = write_gdml(
        solids=SOLIDS.replace("shape", "part_shape").replace("mother", "part")
        + optical(attributes=METAL.replace("0.8", "0.1"))
        + optical("p"),
        structure=volume("S", solid="part_shape")
        + volume("part", place("e", 3) + place("n", -3), "part_box")
        + skin()
        + border("e", "n", "p"),
        world="part",
    )
    part.rename(tmp_path / "part.gdml")
    file = '<physvol name="f"><file name="part.gdml"/></physvol>'
    main = write_gdml(
        solids=SOLIDS + optical() + optical("m"),
        structure=volume("S")
        + volume("world", place("a", -50) + file + place("e", 50), "world_box")
        + border("a", "e", "m")
        + skin("p"),
    )
    built = {p.path: p for p in build_model(main).placements}
    # The part is read before the end of the world volume. Its skin surface finds the
    # main file's volume S and optical surface o, and its placement e is the first.
    for path in ("world/a", "world/e", "world/f/e", "world/f/n"):
        assert built[path].skin.name == "o"
        assert built[path].skin.description.values["value"] == ("number", 0.8)
    assert [(*b.partners.paths, b.surface.name) for b in built["world/a"].borders] == [
        ("world/f/e", "m")
    ]
    assert not built["world/e"].borders


# --- What cannot be compared ---------------------------------------------------


@pytest.mark.parametrize(
    ("surfaces", "options", "reason"),
    [
        (skin("nowhere"), {}, "opticalsurface 'nowhere' is not defined"),
        (
            skin(),
            {"opticals": optical(properties=prop("R", "nowhere"))},
            "matrix 'nowhere' is not defined",
        ),
        (skin(), {"opticals": optical(attributes='value="x+1"')}, "is not a number"),
        (
            "",
            {"volumes": skin() + volume("S")},
            "is used before all that it names is defined",
        ),
    ],
)
def test_placements_with_a_broken_surface_are_uncomparable(
    model, surfaces, options, reason
):
    report = diff.build_report(model(surfaces, **options), model(surfaces, **options))
    assert report["complete"] is False
    assert report["summary"]["uncomparable"] == 2
    assert reason in report["uncomparable"][0]["reasons"][0]


@pytest.mark.parametrize(
    ("surface", "kind"),
    [(skin(volume="nowhere"), "a volume"), (border("a", "nowhere"), "a placement")],
)
def test_a_surface_of_something_unknown_makes_the_report_incomplete(
    model, surface, kind
):
    report = diff.build_report(model(surface), model(surface))
    assert report["complete"] is False
    assert f"1 {surface[1:].split()[0]} element(s) name {kind}" in str(
        report["incompleteReasons"]
    )


def test_a_placement_of_an_assembly_is_not_compared(model):
    volumes = volume("S") + f'<assembly name="A">{place("x", 0)}</assembly>'
    placed = place("as", 9, "A") + place("a", -9)
    built = model(border("a", "av_1_impr_1_S_pv_0"), volumes=volumes, placed=placed)
    report = diff.build_report(built, built)
    assert report["complete"] is False
    assert "the placements of an assembly" in report["incompleteReasons"][0]


# --- The command ---------------------------------------------------------------


def test_exit_code_and_text(model, tmp_path, capsys):
    surfaces = skin() + border("a", "c")
    a = model(surfaces).source
    b = model(surfaces, opticals=optical(attributes=METAL.replace("0.8", "0.1"))).source
    output = tmp_path / "report.json"
    assert diff.main([str(a), str(b), "--report", str(output)]) == 1
    text = capsys.readouterr().out
    assert (
        "world/a: skinSurface of volume S, borderSurfaces world/a -> world/c\n" in text
    )
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["complete"] is True
    assert report["coverage"]["A"]["skinSurfaces"] == 2
    assert report["coverage"]["A"]["borderSurfaces"] == 1
    assert diff.main([str(a), str(a)]) == 0
