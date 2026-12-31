"""The --compare page's change review (#86), driven in headless Chromium.

The fixture pair has one placement per kind of change: moved, rotated,
resized, material swapped, removed (A only) and added (B only), plus one
unchanged placement, all as small boxes side by side.
"""

import pytest

from gdml_inspector import compare

from .browser_helpers import VIEWPORT, next_frames

MATERIALS = '<material name="G4_Fe" Z="26"><D value="7.874" unit="g/cm3"/><atom value="55.845"/></material>'
SOLIDS = """<box name="cell_box" x="20" y="20" z="20"/>
<box name="plain_box" x="20" y="20" z="20"/><box name="big_box" x="20" y="30" z="20"/>"""


def structure(b):
    def pos(x, y=0):
        return f'<position x="{x}" y="{y}" z="0" unit="mm"/>'

    placements = [
        f'<physvol name="moved"><volumeref ref="cell"/>{pos(-45 if b else -60)}</physvol>',
        f'<physvol name="rotated"><volumeref ref="cell"/>{pos(-20)}'
        + ('<rotation x="0" y="0" z="30" unit="deg"/>' if b else "")
        + "</physvol>",
        f'<physvol name="resized"><volumeref ref="{"big" if b else "plain"}"/>{pos(20)}</physvol>',
        f'<physvol name="material"><volumeref ref="{"cell_fe" if b else "cell"}"/>{pos(60)}</physvol>',
        f'<physvol name="steady"><volumeref ref="cell"/>{pos(0, 40)}</physvol>',
        f'<physvol name="{"added" if b else "removed"}"><volumeref ref="cell"/>{pos(0, -40)}</physvol>',
    ]
    return f"""
<volume name="cell"><materialref ref="G4_Si"/><solidref ref="cell_box"/></volume>
<volume name="cell_fe"><materialref ref="G4_Fe"/><solidref ref="cell_box"/></volume>
<volume name="plain"><materialref ref="G4_Si"/><solidref ref="plain_box"/></volume>
<volume name="big"><materialref ref="G4_Si"/><solidref ref="big_box"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>{"".join(placements)}</volume>"""


def open_compare(page, tmp_path, path_a, path_b):
    output = tmp_path / "compare.html"
    args = [str(path_a), str(path_b), "--backend", "python", "--out", str(output)]
    assert compare.main(args) == 0
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_viewport_size(VIEWPORT)
    page.goto(output.resolve().as_uri())
    page.wait_for_function("latest.a !== null && latest.b !== null")
    settle(page)
    return errors


@pytest.fixture
def review(page, tmp_path, write_gdml):
    path_a = write_gdml(solids=SOLIDS, materials=MATERIALS, structure=structure(False))
    path_b = write_gdml(solids=SOLIDS, materials=MATERIALS, structure=structure(True))
    errors = open_compare(page, tmp_path, path_a, path_b)
    yield page
    assert errors == []


def pane(page, key):
    return page.query_selector(f"#pane{key.upper()}").content_frame()


def settle(page):
    for key in ("a", "b"):
        next_frames(pane(page, key), 3)
    next_frames(page, 2)


def object_id(page, key, path):
    return pane(page, key).evaluate(
        f"SCENE.objects.findIndex(o => o.path === {path!r})"
    )


def override(page, key, path):
    """The comparison colour a pane gives a placement, or None."""
    return pane(page, key).evaluate(
        f"""(() => {{ if (!colorOverride) return null;
          const id = SCENE.objects.findIndex(o => o.path === {path!r});
          return colorOverride.byId.get(id) || colorOverride.others; }})()"""
    )


def highlighted(page, key):
    return pane(page, key).evaluate(
        "[...new Set(ids.filter((id, i) => highlight[i] === 1))]"
        ".map(id => SCENE.objects[id].path)"
    )


def select(page, path):
    page.click(f'#changeList li:has(.path:text-is("{path}"))')
    settle(page)


def test_lists_every_kind_of_change(review):
    page = review
    rows = page.eval_on_selector_all(
        "#changeList li[data-status]",
        "rows => rows.map(r => [r.dataset.status, r.querySelector('.path').textContent])",
    )
    assert sorted(rows) == [
        ["added", "world/added"],
        ["changed", "world/material"],
        ["changed", "world/moved"],
        ["changed", "world/resized"],
        ["changed", "world/rotated"],
        ["removed", "world/removed"],
    ]
    aspects = page.eval_on_selector_all(
        "#changeList li[data-status=changed] .aspects",
        "els => els.map(e => e.textContent)",
    )
    assert sorted(aspects) == ["dimensions", "material", "orientation", "translation"]
    assert page.is_hidden("#limitations")


def test_panes_colour_placements_by_status(review):
    page = review
    green, red, amber = [22, 163, 74, 255], [220, 38, 38, 255], [217, 119, 6, 255]
    grey = [160, 166, 178, 40]
    assert override(page, "a", "world/removed") == red
    assert override(page, "b", "world/added") == green
    for key in ("a", "b"):
        assert override(page, key, "world/moved") == amber
        assert override(page, key, "world/steady") == grey
    page.uncheck("#highlightChanges")
    settle(page)
    assert override(page, "a", "world/removed") is None
    # Back to the material's own colour, not the comparison grey.
    material_alpha = pane(page, "a").evaluate("appearance.rgba('G4_Si', null, '')[3]")
    assert pane(page, "a").evaluate("colors[3]") * 255 == pytest.approx(material_alpha)


def test_selecting_a_change_highlights_and_frames_both_counterparts(review):
    page = review
    select(page, "world/moved")
    assert highlighted(page, "a") == ["world/moved"]
    assert highlighted(page, "b") == ["world/moved"]
    camera_a = pane(page, "a").evaluate("cameraState()")
    camera_b = pane(page, "b").evaluate("cameraState()")
    assert camera_a == camera_b
    # Framed on the union of the old (x=-60) and new (x=-45) boxes.
    assert camera_a["viewCenter"][0] == pytest.approx(-52.5)
    details = page.inner_text("#details")
    assert "Translation" in details and "Moved" in details and "15 mm" in details


def test_a_change_on_one_side_only_is_marked_in_the_other_pane(review):
    page = review
    select(page, "world/added")
    assert highlighted(page, "a") == []
    assert highlighted(page, "b") == ["world/added"]
    assert page.inner_text("#noteA") == "not in this geometry"
    assert page.inner_text("#noteB") == ""
    assert pane(page, "b").evaluate("cameraState().viewCenter")[1] == pytest.approx(-40)


def test_dimension_and_material_details_show_units(review):
    page = review
    select(page, "world/resized")
    table = page.inner_text("#details table")
    assert "y" in table and "20" in table and "30" in table and "mm" in table
    select(page, "world/material")
    details = page.inner_text("#details")
    assert "G4_Si" in details and "G4_Fe" in details and "g/cm3" in details


def test_picking_in_a_pane_selects_the_change(review):
    page = review
    pane(page, "b").evaluate(f"selectObject({object_id(page, 'b', 'world/rotated')})")
    settle(page)
    assert page.inner_text("#changeList li.selected .path") == "world/rotated"
    assert highlighted(page, "a") == ["world/rotated"]
    assert "Orientation" in page.inner_text("#details")
    # Picking an unchanged placement clears the list selection.
    pane(page, "a").evaluate(f"selectObject({object_id(page, 'a', 'world/steady')})")
    settle(page)
    assert page.query_selector("#changeList li.selected") is None


def test_search_and_status_filters(review):
    page = review
    page.fill("#changeSearch", "world/mov")
    assert page.eval_on_selector_all(
        "#changeList li[data-status] .path", "els => els.map(e => e.textContent)"
    ) == ["world/moved"]
    page.fill("#changeSearch", "")
    page.uncheck('#statusFilters input[data-status="changed"]')
    statuses = page.eval_on_selector_all(
        "#changeList li[data-status]", "rows => rows.map(r => r.dataset.status)"
    )
    assert sorted(statuses) == ["added", "removed"]


def test_viewer_filters_still_work_with_comparison_colours(review):
    page = review
    page.check("#showControls")
    settle(page)
    frame = pane(page, "a")
    frame.fill("#search", "path:world/moved")
    settle(page)
    shown = frame.evaluate(
        "SCENE.objects.filter((o, i) => objectVisible[i] === 1).map(o => o.path)"
    )
    assert shown == ["world/moved"]


def test_identical_files_show_the_no_difference_state(page, tmp_path, write_gdml):
    path = write_gdml(solids=SOLIDS, materials=MATERIALS, structure=structure(False))
    errors = open_compare(page, tmp_path, path, path)
    assert page.inner_text("#noDifferences") == "No differences in the compared fields."
    assert "No added, removed" in page.inner_text("#changeList")
    assert override(page, "a", "world/moved") == [160, 166, 178, 40]
    assert errors == []


def test_uncomparable_geometry_is_not_styled_unchanged(page, tmp_path, write_gdml):
    solids = """<box name="a" x="20" y="20" z="20"/>
<union name="shape"><first ref="a"/><second ref="nowhere"/></union>"""
    leaf = """
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="odd"><volumeref ref="leaf"/></physvol></volume>"""
    path = write_gdml(solids=solids, structure=leaf)
    open_compare(page, tmp_path, path, path)
    warning = page.inner_text("#limitations")
    assert "Comparison incomplete" in warning
    assert "1 placement(s) could not be fully compared" in warning
    assert page.query_selector("#noDifferences") is None
    (row,) = page.query_selector_all("#changeList li[data-status]")
    assert row.get_attribute("data-status") == "uncomparable"
    assert override(page, "a", "world/odd") == [124, 58, 237, 255]
    select(page, "world/odd")
    assert "not defined" in page.inner_text("#details")


def test_hide_unchanged_hides_only_unchanged_placements(review):
    page = review
    page.check("#hideUnchanged")
    settle(page)
    shown = pane(page, "a").evaluate(
        "SCENE.objects.filter((o, i) => objectVisible[i] === 1).map(o => o.path)"
    )
    assert "world/steady" not in shown
    assert {"world/moved", "world/removed"} <= set(shown)
    page.uncheck("#highlightChanges")
    settle(page)
    assert not page.is_checked("#hideUnchanged")
    assert pane(page, "a").evaluate("objectVisible.every(v => v === 1)")


def test_copy_numbers_and_auxiliary_entries_are_shown(page, tmp_path, write_gdml):
    def write(number, value):
        return write_gdml(
            solids='<box name="shape" x="20" y="20" z="20"/>',
            structure=f"""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/>
  <auxiliary auxtype="SensDet" auxvalue="{value}"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="cell" copynumber="{number}"><volumeref ref="leaf"/></physvol>
</volume>""",
        )

    errors = open_compare(page, tmp_path, write(0, "&lt;b&gt;"), write(7, "Calo"))
    (row,) = page.query_selector_all("#changeList li[data-status]")
    assert row.query_selector(".aspects").inner_text() == "copynumber, auxiliary"
    select(page, "world/cell")
    tables = page.eval_on_selector_all(
        "#details table", "tables => tables.map(t => [...t.rows].map(r => r.innerText))"
    )
    assert tables == [
        ["A\t0", "B\t7"],
        ["Field\tA\tB\tUnit", "SensDet\t<b>\tCalo\t"],
    ]
    assert errors == []


def test_a_missing_file_on_both_sides_is_not_shown_as_equal(page, tmp_path, write_gdml):
    path = write_gdml(
        solids=SOLIDS,
        structure="""
<volume name="cell"><materialref ref="G4_Si"/><solidref ref="cell_box"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="cell"><volumeref ref="cell"/></physvol>
  <physvol name="part"><file name="nowhere.gdml"/></physvol></volume>""",
    )
    open_compare(page, tmp_path, path, path)
    warning = page.inner_text("#limitations")
    assert "Comparison incomplete. No differences were found, but" in warning
    # Once for each file, although the limitations repeat the reasons.
    assert warning.count("nowhere.gdml") == 2
    assert page.query_selector("#noDifferences") is None
    assert "comparison is incomplete" in page.inner_text("#changeList")


def test_a_changed_property_table_is_summarised(page, tmp_path, write_gdml):
    def write(factor):
        values = " ".join(f"{row} {row * factor}" for row in range(1, 101))
        return write_gdml(
            define=f'<matrix name="table" coldim="2" values="{values}"/>',
            materials='<material name="Glass" Z="14"><property name="RINDEX" '
            'ref="table"/><D value="2"/><atom value="28"/></material>',
            solids='<box name="shape" x="20" y="20" z="20"/>',
            structure="""
<volume name="leaf"><materialref ref="Glass"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="cell"><volumeref ref="leaf"/></physvol></volume>""",
        )

    errors = open_compare(page, tmp_path, write(1), write(2))
    select(page, "world/cell")
    table = page.query_selector_all("#details table")[1]
    rows = [row.inner_text().split("\t") for row in table.query_selector_all("tr")]
    assert [cell.strip() for cell in rows[1]][:3] == [
        "property[RINDEX]",
        "100 × 2 values",
        "100 × 2 values",
    ]
    assert [cell.strip() for cell in rows[2]][:3] == ["row 1, column 2", "1", "2"]
    assert rows[-1] == ["97 more values differ"]
    assert errors == []


def test_changed_optical_surfaces_are_shown(page, tmp_path, write_gdml):
    def write(value):
        surfaces = (
            '<skinsurface name="k" surfaceproperty="foil"><volumeref ref="big"/>'
            '</skinsurface><bordersurface name="b" surfaceproperty="foil">'
            '<physvolref ref="steady"/><physvolref ref="moved"/></bordersurface>'
        )
        foil = f'<opticalsurface name="foil" model="unified" value="{value}"/>'
        return write_gdml(
            solids=SOLIDS + foil,
            materials=MATERIALS,
            structure=structure(True) + surfaces,
        )

    errors = open_compare(page, tmp_path, write("0.8"), write("0.1"))
    rows = page.eval_on_selector_all(
        "#changeList li", "rows => rows.map(r => r.innerText)"
    )
    assert len(rows) == 3
    page.click("#changeList li:has-text('world/resized')")
    assert "skin surface of volume big" in page.inner_text("#details").lower()
    assert page.inner_text("#details table:nth-of-type(2) tr:nth-child(2)").split() == [
        "value",
        "0.8",
        "0.1",
    ]
    page.click("#changeList li:has-text('world/steady')")
    assert "world/steady → world/moved" in page.inner_text("#details")
    assert "3 changed" in page.inner_text("#result")
    assert not page.query_selector("#noDifferences")
    assert errors == []
