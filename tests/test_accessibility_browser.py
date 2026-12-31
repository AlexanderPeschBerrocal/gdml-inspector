"""Using the viewers by keyboard, touch, screen reader and in small windows
(#132)."""

import pytest

from .browser_helpers import next_frames
from .test_camera_browser import Viewer
from .test_visual_diff_browser import MATERIALS, SOLIDS, open_compare, structure

CONTROLS = {"button", "checkbox", "combobox", "slider", "spinbutton", "textbox"}
CONTROLS |= {"ColorWell", "searchbox", "option", "treeitem", "application"}


@pytest.fixture(params=["standalone", "lazy"])
def viewer(request, watched_page, served, lazy_scene_dir, lazy_scene_standalone):
    v = Viewer(
        request.param, watched_page, served, lazy_scene_dir, lazy_scene_standalone
    )
    if v.kind == "lazy":
        v.page.click("#loadHierarchy")
        v.page.wait_for_selector("#hierarchyTree .tree-row")
    yield v
    watched_page.assert_clean()


def state(page):
    next_frames(page)
    return page.evaluate("({yaw, pitch, dist})")


def unnamed_controls(page):
    """Controls without an accessible name in Chromium's accessibility tree,
    which is what a screen reader gets."""
    session = page.context.new_cdp_session(page)
    nodes = session.send("Accessibility.getFullAXTree")["nodes"]
    controls = [
        n
        for n in nodes
        if not n["ignored"] and n.get("role", {}).get("value") in CONTROLS
    ]
    names = [n.get("name", {}).get("value", "").strip() for n in controls]
    unnamed = [n for n, name in zip(controls, names, strict=True) if not name]
    return len(controls), [
        session.send("DOM.describeNode", {"backendNodeId": n["backendDOMNodeId"]})[
            "node"
        ]["attributes"]
        for n in unnamed
    ]


def test_every_control_has_a_name(viewer):
    count, unnamed = unnamed_controls(viewer.page)
    assert count > 60
    assert unnamed == []


def test_arrow_keys_do_what_dragging_does(viewer):
    page = viewer.page
    start = state(page)
    page.focus("canvas")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowDown")
    turned = state(page)
    target = page.evaluate("cameraTarget(cameraState())")
    x, y = viewer.project(target)
    assert turned["yaw"] == pytest.approx(start["yaw"] + 20 * 0.006)
    assert turned["pitch"] == pytest.approx(start["pitch"] + 20 * 0.006)
    page.keyboard.press("Shift+ArrowLeft")
    page.keyboard.press("Shift+ArrowUp")
    moved = state(page)
    assert viewer.project(target) == pytest.approx([x - 20, y - 20], abs=0.05)
    assert moved["yaw"] == turned["yaw"]
    page.keyboard.press("+")
    assert state(page)["dist"] == pytest.approx(start["dist"] / 1.15)
    page.keyboard.press("-")
    assert state(page)["dist"] == pytest.approx(start["dist"])


def test_mouse_drag_rotates_and_shift_drag_pans(viewer):
    page = viewer.page
    start = state(page)
    page.mouse.move(700, 400)
    page.mouse.down()
    page.mouse.move(750, 400)
    # Leaving the canvas keeps the drag going.
    page.mouse.move(100, 400)
    page.mouse.up()
    page.mouse.move(500, 300)
    turned = state(page)
    assert turned["yaw"] == pytest.approx(start["yaw"] - 600 * 0.006)
    target = page.evaluate("cameraTarget(cameraState())")
    x, y = viewer.project(target)
    page.keyboard.down("Shift")
    page.mouse.down()
    page.mouse.move(590, 300)
    page.mouse.up()
    page.keyboard.up("Shift")
    moved = state(page)
    assert moved["yaw"] == turned["yaw"]
    assert viewer.project(target) == pytest.approx([x + 90, y], abs=0.05)


def test_one_finger_rotates_and_two_pan_and_zoom(viewer):
    page = viewer.page
    session = page.context.new_cdp_session(page)

    def touch(kind, *points):
        session.send(
            "Input.dispatchTouchEvent",
            {
                "type": kind,
                "touchPoints": [{"x": x, "y": y, "id": i} for i, x, y in points],
            },
        )

    start = state(page)
    touch("touchStart", (0, 700, 400))
    touch("touchMove", (0, 750, 420))
    touch("touchMove", (0, 800, 440))
    touch("touchEnd")
    turned = state(page)
    assert turned["yaw"] == pytest.approx(start["yaw"] + 100 * 0.006)
    assert turned["pitch"] == pytest.approx(start["pitch"] + 40 * 0.006)
    assert turned["dist"] == start["dist"]
    # Twice as far apart halves the distance; the middle stays at x = 700.
    touch("touchStart", (0, 650, 400), (1, 750, 400))
    touch("touchMove", (0, 600, 400), (1, 800, 400))
    touch("touchEnd")
    zoomed = state(page)
    assert zoomed["dist"] == pytest.approx(turned["dist"] / 2)
    assert zoomed["yaw"] == turned["yaw"]
    # Both fingers moving together pan.
    target = page.evaluate("cameraTarget(cameraState())")
    before = viewer.project(target)
    touch("touchStart", (0, 650, 400), (1, 750, 400))
    for y in range(405, 495, 5):
        touch("touchMove", (0, 650, y), (1, 750, y))
    touch("touchEnd")
    moved = state(page)
    assert moved["dist"] == pytest.approx(zoomed["dist"], rel=0.02)
    assert viewer.project(target) == pytest.approx([before[0], before[1] + 90], abs=2)
    assert moved["yaw"] == turned["yaw"]


def test_keys_on_a_row_button_act_on_the_button(viewer):
    page = viewer.page
    page.focus('[data-path="world/ecal_a"] .tree-action-btn:text-is("Isolate")')
    page.keyboard.press("Enter")
    assert page.evaluate("isolatedPath") == "world/ecal_a"
    assert page.evaluate("hierarchyHidden.size") == 0


def hint_covers_button(page):
    hint = page.locator("#hud, #overlay").bounding_box()
    button = page.locator("#togglePanel").bounding_box()
    return hint is not None and (
        hint["x"] < button["x"] + button["width"]
        and hint["y"] < button["y"] + button["height"]
    )


@pytest.mark.parametrize("width", [1280, 640, 320])
def test_the_panel_can_be_hidden_in_any_window(viewer, width):
    page = viewer.page
    page.set_viewport_size({"width": width, "height": 600})
    next_frames(page)
    canvas = "document.querySelector('canvas').getBoundingClientRect().width"
    assert page.evaluate(canvas) >= width * 0.34
    button = page.locator("#togglePanel")
    box = button.bounding_box()
    assert box["x"] + box["width"] <= width
    assert button.get_attribute("aria-expanded") == "true"
    assert not hint_covers_button(page)
    button.press("Enter")
    next_frames(page)
    assert page.evaluate(canvas) == width
    # The picture is drawn at the new size, not stretched.
    assert page.evaluate("document.querySelector('canvas').width") == width
    assert not page.is_visible("#controlPanel")
    assert not hint_covers_button(page)
    assert button.text_content() == "Show panel"
    assert button.get_attribute("aria-expanded") == "false"
    button.press("Enter")
    assert page.is_visible("#controlPanel")


@pytest.fixture
def review(page, tmp_path, write_gdml):
    paths = [
        write_gdml(solids=SOLIDS, materials=MATERIALS, structure=structure(changed))
        for changed in (False, True)
    ]
    errors = open_compare(page, tmp_path, *paths)
    yield page
    assert errors == []


def test_change_list_by_keyboard(review):
    page = review
    rows = "[...document.querySelectorAll('#changeList li')]"
    assert page.evaluate(f"{rows}.filter(r => r.tabIndex === 0).length") == 1
    page.focus("#changeSearch")
    for _ in range(20):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement.matches('#changeList li')"):
            break
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    assert page.evaluate(f"{rows}.indexOf(document.activeElement)") == 1
    assert page.evaluate("selected === CHANGES[1]")
    assert page.text_content("#details .path") == page.evaluate("CHANGES[1].path")
    page.keyboard.press("End")
    page.keyboard.press("ArrowDown")  # already at the end
    page.keyboard.press("Space")
    assert page.evaluate("selected === CHANGES[CHANGES.length - 1]")
    page.keyboard.press("Home")
    page.keyboard.press("ArrowUp")
    page.keyboard.press("Enter")
    assert page.evaluate("selected === CHANGES[0]")
    assert unnamed_controls(page)[1] == []


def test_panes_use_the_comparison_pages_own_switch(review):
    pane = review.query_selector("#paneA").content_frame()
    assert not pane.is_visible("#togglePanel")
    assert not pane.is_visible("#controlPanel")
    review.check("#showControls")
    pane.wait_for_selector("#controlPanel", state="visible")


@pytest.mark.parametrize("box", ["fillSurfaces", "invertFilter"])
def test_a_checkbox_is_not_stretched_away_from_its_label(
    watched_page, lazy_scene_standalone, box
):
    page = watched_page.page
    page.goto(lazy_scene_standalone.as_uri())
    # A browser draws the tick box in the middle of a wider element.
    assert page.locator(f"#{box}").bounding_box()["width"] < 25


def test_the_filter_options_have_the_same_text_size(
    watched_page, lazy_scene_standalone
):
    page = watched_page.page
    page.goto(lazy_scene_standalone.as_uri())
    sizes = page.eval_on_selector_all(
        "#filterPanel label", "labels => labels.map(l => getComputedStyle(l).fontSize)"
    )
    assert len(sizes) > 1 and len(set(sizes)) == 1
