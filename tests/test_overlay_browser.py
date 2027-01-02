"""The --compare page's overlay view (#86), driven in headless Chromium.

Uses the change-review fixture pair: one placement per kind of change
(moved, rotated, resized, material swapped, removed, added) and one
unchanged placement.
"""

import json

import pytest

from .browser_helpers import next_frames
from .test_visual_diff_browser import MATERIALS, SOLIDS, open_compare, structure

AMBER = [217, 119, 6, 255]
AMBER_BEFORE = [217, 119, 6, 90]
RED = [220, 38, 38, 255]
GREEN = [22, 163, 74, 255]
GREY = [160, 166, 178, 40]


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
    keys = ["a", "b"] + (["o"] if page.evaluate("latest.o !== null") else [])
    for key in keys:
        next_frames(pane(page, key), 3)
    next_frames(page, 2)


def show_overlay(page):
    page.select_option("#viewMode", "overlay")
    page.wait_for_function("latest.o !== null")
    settle(page)


def camera(page, key):
    return pane(page, key).evaluate("JSON.stringify(cameraState())")


def drawn(page, path):
    """The overlay's colour for a placement, 'material' for its material
    colour, or None when it is hidden."""
    return pane(page, "o").evaluate(
        f"""(() => {{ const o = SCENE.objects.find(o => o.path === {path!r});
          if (!objectVisible[o.id]) return null;
          const c = colorOverride && (colorOverride.byId.get(o.id) || colorOverride.others);
          return c || 'material'; }})()"""
    )


def test_overlay_is_built_only_when_shown(review):
    page = review
    assert page.evaluate("frames.o.srcdoc === '' && latest.o === null")
    assert page.is_hidden("#paneSectionO") and page.is_hidden("#showA")
    show_overlay(page)
    assert page.is_visible("#paneSectionO") and page.is_visible("#showA")
    assert page.is_hidden("#paneSectionA") and page.is_hidden("#paneSectionB")
    page.select_option("#viewMode", "side")
    assert page.is_visible("#paneSectionA") and page.is_hidden("#paneSectionO")


def test_overlay_scene_holds_both_geometries_under_side_roots(review):
    page = review
    show_overlay(page)
    paths = {
        key: pane(page, key).evaluate("SCENE.objects.map(o => o.path)") for key in "abo"
    }
    assert paths["o"] == [f"A/{p}" for p in paths["a"]] + [f"B/{p}" for p in paths["b"]]
    # Every object's vertices are its own, at the source pane's positions.
    for side, key in (("A", "a"), ("B", "b")):
        for path in paths[key]:
            source = pane(page, key).evaluate(
                f"""(() => {{ const o = SCENE.objects.find(o => o.path === {path!r});
                  return Array.from(positions.subarray(o.firstVertex * 3, (o.firstVertex + o.vertexCount) * 3)); }})()"""
            )
            mine = pane(page, "o").evaluate(
                f"""(() => {{ const o = SCENE.objects.find(o => o.path === {f"{side}/{path}"!r});
                  const owners = new Set(ids.subarray(o.firstVertex, o.firstVertex + o.vertexCount));
                  return {{owners: [...owners], id: o.id,
                    positions: Array.from(positions.subarray(o.firstVertex * 3, (o.firstVertex + o.vertexCount) * 3))}}; }})()"""
            )
            assert mine["owners"] == [mine["id"]]
            assert mine["positions"] == source
    roots = pane(page, "o").evaluate(
        "HIERARCHY.filter(n => n.parentPath === null).map(n => [n.path, n.name])"
    )
    assert [r[0] for r in roots] == ["A", "B"]
    assert roots[0][1].startswith("A: ") and roots[1][1].startswith("B: ")
    tree = pane(page, "o").evaluate(
        "Object.fromEntries(HIERARCHY.map(n => [n.path, n.parentPath]))"
    )
    assert tree["A/world"] == "A" and tree["B/world/added"] == "B/world"
    meta = pane(page, "o").evaluate("SCENE.meta")
    meta_a, meta_b = (pane(page, k).evaluate("SCENE.meta") for k in "ab")
    assert meta["objects"] == meta_a["objects"] + meta_b["objects"]
    assert meta["triangles"] == meta_a["triangles"] + meta_b["triangles"]
    assert meta["materials"]["G4_Fe"] == 1


def test_overlay_colours_each_side_and_draws_unchanged_once(review):
    page = review
    show_overlay(page)
    assert drawn(page, "A/world/removed") == RED
    assert drawn(page, "B/world/added") == GREEN
    for name in ("moved", "rotated", "resized", "material"):
        assert drawn(page, f"A/world/{name}") == AMBER_BEFORE
        assert drawn(page, f"B/world/{name}") == AMBER
    assert drawn(page, "A/world/steady") == GREY
    assert drawn(page, "B/world/steady") is None


def test_show_a_and_show_b_hide_one_side(review):
    page = review
    show_overlay(page)
    page.uncheck("#showA")
    settle(page)
    assert drawn(page, "A/world/moved") is None
    assert drawn(page, "A/world/steady") is None
    # With A hidden, B's own unchanged placement is drawn instead.
    assert drawn(page, "B/world/steady") == GREY
    assert drawn(page, "B/world/moved") == AMBER
    page.check("#showA")
    page.uncheck("#showB")
    settle(page)
    assert drawn(page, "B/world/added") is None
    assert drawn(page, "B/world/steady") is None
    assert drawn(page, "A/world/steady") == GREY


def test_overlay_in_material_colours_and_hide_unchanged(review):
    page = review
    show_overlay(page)
    page.uncheck("#highlightChanges")
    settle(page)
    assert drawn(page, "A/world/moved") == "material"
    assert drawn(page, "B/world/moved") == "material"
    assert drawn(page, "A/world/steady") == "material"
    assert drawn(page, "B/world/steady") is None
    page.check("#hideUnchanged")
    settle(page)
    assert drawn(page, "A/world/steady") is None
    assert drawn(page, "B/world/moved") == AMBER


def test_cameras_carry_over_and_stay_linked(review):
    page = review
    box = pane(page, "b").query_selector("#gl").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] / 2 + 70, box["y"] + box["height"] / 2)
    page.mouse.up()
    settle(page)
    view = camera(page, "b")
    show_overlay(page)
    assert camera(page, "o") == view
    assert page.evaluate("active") == "o"
    box = pane(page, "o").query_selector("#gl").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, 300)
    settle(page)
    moved = camera(page, "o")
    assert moved != view
    assert camera(page, "a") == camera(page, "b") == moved
    page.select_option("#viewMode", "side")
    settle(page)
    assert page.evaluate("active") == "b"
    assert camera(page, "b") == moved


def test_unlinked_overlay_still_opens_on_the_view_it_replaces(review):
    page = review
    page.uncheck("#linkCameras")
    page.evaluate("send('a', {...latest.a, yaw: latest.a.yaw + 0.5})")
    settle(page)
    show_overlay(page)
    assert camera(page, "o") == camera(page, "a")
    assert camera(page, "o") != camera(page, "b")


def is_dark(page, key):
    return pane(page, key).evaluate("document.body.classList.contains('dark')")


@pytest.mark.parametrize("dark", ["a", "b", "ab", ""])
def test_the_overlay_opens_with_the_theme_of_the_view_it_replaces(review, dark):
    page = review
    for key in dark:
        pane(page, key).evaluate("document.getElementById('darkMode').click()")
    settle(page)
    page.evaluate("setActive('b')")
    show_overlay(page)
    settle(page)
    assert is_dark(page, "o") == ("b" in dark)
    # From now on it has a theme of its own.
    pane(page, "o").evaluate("document.getElementById('darkMode').click()")
    page.select_option("#viewMode", "side")
    show_overlay(page)
    settle(page)
    assert is_dark(page, "o") != ("b" in dark)
    assert [is_dark(page, key) for key in "ab"] == ["a" in dark, "b" in dark]


def test_clipping_is_shared_with_the_overlay(review):
    page = review
    pane(page, "a").evaluate(
        "setClipState({planes: [{id: 'x-max', enabled: true, value: 5}]})"
    )
    settle(page)
    show_overlay(page)
    clip = json.loads(pane(page, "o").evaluate("JSON.stringify(getClipState())"))
    assert [(p["id"], p["value"]) for p in clip["planes"] if p["enabled"]] == [
        ("x-max", 5)
    ]
    pane(page, "o").evaluate("setClipState({phi: {enabled: true}})")
    settle(page)
    for key in "ab":
        state = json.loads(pane(page, key).evaluate("JSON.stringify(getClipState())"))
        assert state["phi"]["enabled"]
        assert not any(p["enabled"] for p in state["planes"])


def test_selection_and_picking_in_the_overlay(review):
    page = review
    show_overlay(page)
    page.click('#changeList li:has(.path:text-is("world/moved"))')
    settle(page)
    lit = pane(page, "o").evaluate(
        "[...new Set(ids.filter((id, i) => highlight[i] === 1))].map(id => SCENE.objects[id].path)"
    )
    assert sorted(lit) == ["A/world/moved", "B/world/moved"]
    assert page.text_content("#noteO") == ""
    picked = pane(page, "o").evaluate(
        "SCENE.objects.findIndex(o => o.path === 'B/world/added')"
    )
    pane(page, "o").evaluate(f"selectObject({picked})")
    settle(page)
    assert page.text_content("#changeList li.selected .path") == "world/added"
    assert page.text_content("#details h2") == "added"


@pytest.mark.parametrize("linked", [True, False])
@pytest.mark.parametrize("key", ["a", "b", "o"])
def test_dragging_in_a_pane_keeps_the_selected_change(review, key, linked):
    page = review
    if key == "o":
        show_overlay(page)
    if not linked:
        page.uncheck("#linkCameras")
    page.click('#changeList li:has(.path:text-is("world/moved"))')
    settle(page)
    details = page.inner_html("#details")
    assert "Translation" in details
    before = camera(page, key)
    box = pane(page, key).query_selector("#gl").bounding_box()
    # Near the right edge. Depending on the pane, the drag ends over another part
    # or over the background.
    x, y = box["x"] + box["width"] - 60, box["y"] + box["height"] * 0.7
    for modifier in (None, "Shift"):
        if modifier:
            page.keyboard.down(modifier)
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 40, y - 10, steps=4)
        page.mouse.up()
        if modifier:
            page.keyboard.up(modifier)
        settle(page)
        assert camera(page, key) != before
        before = camera(page, key)
        assert page.text_content("#changeList li.selected .path") == "world/moved"
        assert page.inner_html("#details") == details
    page.mouse.click(x, y)
    settle(page)
    assert page.query_selector("#changeList li.selected") is None


def test_a_selection_made_before_the_overlay_opens_is_shown(review):
    page = review
    page.click('#changeList li:has(.path:text-is("world/removed"))')
    settle(page)
    show_overlay(page)
    lit = pane(page, "o").evaluate(
        "[...new Set(ids.filter((id, i) => highlight[i] === 1))].map(id => SCENE.objects[id].path)"
    )
    assert lit == ["A/world/removed"]


def test_a_solid_redefined_in_b_keeps_each_sides_parameters(page, tmp_path, write_gdml):
    structure_ = """
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/></physvol></volume>"""
    path_a = write_gdml(
        solids='<box name="shape" x="20" y="20" z="20"/>', structure=structure_
    )
    path_b = write_gdml(
        solids='<box name="shape" x="30" y="20" z="20"/>', structure=structure_
    )
    errors = open_compare(page, tmp_path, path_a, path_b)
    show_overlay(page)
    solids = pane(page, "o").evaluate(
        "Object.fromEntries(SCENE.objects.map(o => [o.path, [o.solid, SOLIDS[o.solid].params.x]]))"
    )
    assert solids == {
        "A/world/placed": ["shape", 20],
        "B/world/placed": ["shape [B]", 30],
    }
    assert errors == []


def highlighted(page):
    """The highlighted placements of every running pane."""
    return {
        key: pane(page, key).evaluate(
            "[...new Set(ids.filter((id, i) => highlight[i] === 1))]"
            ".map(id => SCENE.objects[id].path).sort()"
        )
        for key in page.evaluate("running()")
    }


def click_background(page, key):
    box = pane(page, key).query_selector("#gl").bounding_box()
    page.mouse.click(box["x"] + box["width"] - 15, box["y"] + box["height"] * 0.7)
    settle(page)


def pick(page, key, path):
    pane(page, key).evaluate(
        "path => selectObject(SCENE.objects.findIndex(o => o.path === path))", path
    )
    settle(page)


def assert_no_change_selected(page):
    assert page.query_selector("#changeList li.selected") is None
    assert page.inner_html("#details") == ""
    assert [page.text_content(f"#note{key}") for key in "ABO"] == ["", "", ""]


@pytest.mark.parametrize("key", ["a", "b", "o"])
def test_clicking_the_background_clears_every_pane(review, key):
    page = review
    show_overlay(page)
    if key != "o":
        page.select_option("#viewMode", "side")
        settle(page)
    page.click('#changeList li:has(.path:text-is("world/moved"))')
    settle(page)
    both = ["A/world/moved", "B/world/moved"]
    assert highlighted(page) == {"a": ["world/moved"], "b": ["world/moved"], "o": both}
    page.evaluate(
        """() => { window.picks = 0;
        window.addEventListener('message', e => {
          if (e.data && e.data.type === 'gdml-inspector:picked') window.picks++;
        }); }"""
    )
    click_background(page, key)
    assert highlighted(page) == {"a": [], "b": [], "o": []}
    assert_no_change_selected(page)
    # The other panes adopt the empty selection without reporting it back.
    assert page.evaluate("window.picks") == 1


@pytest.mark.parametrize("source,other", [("a", "b"), ("b", "a")])
def test_clicking_an_unchanged_part_clears_the_other_pane(review, source, other):
    page = review
    page.click('#changeList li:has(.path:text-is("world/moved"))')
    settle(page)
    pick(page, source, "world/steady")
    assert highlighted(page) == {source: ["world/steady"], other: []}
    assert_no_change_selected(page)
    # No change is selected now, but the part is still highlighted.
    click_background(page, other)
    assert highlighted(page) == {"a": [], "b": []}


@pytest.mark.parametrize("source,other", [("a", "b"), ("b", "a")])
def test_a_background_click_wins_over_an_earlier_pick(review, source, other):
    """The click in the other pane comes before the answer to the one in the source."""
    page = review
    page.evaluate(
        """([source, other]) => {
          const index = frames[source].contentWindow.eval(
            "SCENE.objects.findIndex(o => o.path === 'world/moved')");
          frames[source].contentWindow.eval(`selectObject(${index})`);
          frames[other].contentWindow.eval("clearSelection(); reportPick(null)");
        }""",
        [source, other],
    )
    settle(page)
    assert highlighted(page) == {"a": [], "b": []}
    assert_no_change_selected(page)
