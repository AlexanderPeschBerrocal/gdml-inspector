"""``--diff`` compares optical surfaces and what they belong to (#245).

What Geant4 makes of each file here was checked with Geant4 11.4.0: the surface tables
after reading it, and the surfaces of every placed volume.
"""

import json

import pytest

from gdml_inspector import diff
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
        (p.path, p.matrix[11]): [(b.first, b.other) for b in p.borders]
        for p in b.placements
    }
    assert borders == {
        ("world", 0): [],
        ("world/a", -5): [(True, "world/c"), (False, "world/S")],
        ("world/a", 5): [],
        ("world/S", 15): [(True, "world/a")],
        ("world/c", 0): [(False, "world/a")],
    }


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
    assert [(b.other, b.surface.name) for b in built["world/a"].borders] == [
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
