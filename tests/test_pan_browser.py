"""Panning moves the picture with the pointer in every view direction (#201)."""

import json

import pytest

from gdml_inspector.viewstate import load_view_state

from .browser_helpers import next_frames
from .png import read_png
from .test_camera_browser import SCREEN, VIEWS, Viewer
from .test_compare_browser import compare_page, drag, pane, settle  # noqa: F401

START = (700, 400)
DRAG = (110, -70)
# (yaw, pitch, up): in general positions, and rolled as a saved view can be.
ROTATIONS = [
    (-0.65, 0.45, [0, 1, 0]),
    (2.4, -1.1, [0, 1, 0]),
    (-1.9, 1.4, [0, 1, 0]),
    (0.8, 0.3, [0.3, 0.2, 0.9]),
]


@pytest.fixture(params=["standalone", "lazy"])
def viewer(request, watched_page, served, lazy_scene_dir, lazy_scene_standalone):
    v = Viewer(
        request.param, watched_page, served, lazy_scene_dir, lazy_scene_standalone
    )
    yield v
    watched_page.assert_clean()


def aim(viewer, direction):
    if isinstance(direction, str):
        viewer.page.click(f"#{direction}")
        next_frames(viewer.page)
    else:
        yaw, pitch, up = direction
        viewer.move_camera(f"yaw = {yaw}; pitch = {pitch}; cameraUp = {up}")


def shift_drag(page, dx, dy):
    page.mouse.move(*START)
    page.keyboard.down("Shift")
    page.mouse.down()
    page.mouse.move(START[0] + dx, START[1] + dy, steps=5)
    page.mouse.up()
    page.keyboard.up("Shift")
    next_frames(page)


def target(page):
    return page.evaluate("cameraTarget(cameraState())")


def moved(before, after):
    return [b - a for a, b in zip(before, after, strict=True)]


@pytest.mark.parametrize("projection", ["orthographic", "perspective"])
def test_the_picture_follows_the_pointer(viewer, projection):
    viewer.projection(projection)
    for direction in [*VIEWS, *ROTATIONS]:
        aim(viewer, direction)
        # Everything keeps the pointer's pace in an orthographic view; in a
        # perspective one, what is as far away as the target does.
        points = [target(viewer.page)]
        if projection == "orthographic":
            points += [viewer.centre(p) for p in ("world/front", "world/hcal_b")]
        # The second drag starts from a target that has moved already.
        for dx, dy in (DRAG, (-35, 90)):
            before = [viewer.project(p) for p in points]
            shift_drag(viewer.page, dx, dy)
            for point, old in zip(points, before, strict=True):
                assert moved(old, viewer.project(point)) == pytest.approx(
                    [dx, dy], abs=0.05
                ), (direction, point)


def drawn_pixels(page):
    """The canvas pixels that differ from the background in its corner."""
    _, _, n, rows = read_png(page.locator("canvas").first.screenshot())
    corner = rows[0][:n]
    return {
        (x, y)
        for y, row in enumerate(rows)
        if row != corner * (len(row) // n)
        for x in range(len(row) // n)
        if row[x * n : x * n + n] != corner
    }


def test_the_drawn_parts_follow_the_pointer(viewer):
    page = viewer.page
    page.add_style_tag(
        content="#hud, #overlay, #scaleBar, #togglePanel { display: none !important }"
        " canvas { outline: none !important }"
    )
    viewer.projection("orthographic")
    for direction in ["viewXZPos", "viewYZNeg", ROTATIONS[1]]:
        aim(viewer, direction)
        before = drawn_pixels(page)
        shift_drag(page, *DRAG)
        after = drawn_pixels(page)
        assert len(before) > 100
        expected = {(x + DRAG[0], y + DRAG[1]) for x, y in before}
        assert len(after ^ expected) < 0.1 * len(before), direction
    # A click selects the part where it is drawn now.
    viewer.click_object("world/hcal_b")
    assert viewer.selected() == "world/hcal_b"


def test_keys_and_two_fingers_pan_like_the_mouse(viewer):
    page = viewer.page
    aim(viewer, "viewYZPos")
    point = target(page)
    before = viewer.project(point)
    page.focus("canvas")
    page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Shift+ArrowUp")
    next_frames(page)
    after_keys = viewer.project(point)
    assert moved(before, after_keys) == pytest.approx([20, -20], abs=0.05)
    session = page.context.new_cdp_session(page)
    for kind, x, y in (
        ("touchStart", 0, 0),
        # Up to 15 pixels Chromium may not report a touch as moving.
        *(("touchMove", 4 * i, 3 * i) for i in range(1, 21)),
        ("touchEnd", None, None),
    ):
        fingers = [] if x is None else [(650 + x, 400 + y), (750 + x, 400 + y)]
        session.send(
            "Input.dispatchTouchEvent",
            {
                "type": kind,
                "touchPoints": [
                    {"x": fx, "y": fy, "id": i} for i, (fx, fy) in enumerate(fingers)
                ],
            },
        )
    next_frames(page)
    assert moved(after_keys, viewer.project(point)) == pytest.approx([80, 60], abs=2)


@pytest.mark.parametrize("height", [500, 1100])
def test_panning_fits_the_window_height(viewer, height):
    viewer.page.set_viewport_size({"width": 1280, "height": height})
    aim(viewer, "viewXYPos")
    point = target(viewer.page)
    before = viewer.project(point)
    shift_drag(viewer.page, 60, 40)
    assert moved(before, viewer.project(point)) == pytest.approx([60, 40], abs=0.05)


def test_fit_focus_and_reset_centre_a_panned_view(viewer):
    page = viewer.page
    reset = "#reset" if viewer.kind == "standalone" else "#resetView"
    aim(viewer, "viewXYPos")
    viewer.click_object("world/hcal_b")
    assert viewer.selected() == "world/hcal_b"
    part, scene = viewer.centre("world/hcal_b"), page.evaluate("center")
    page.evaluate("fitAll()")
    viewer.wait_idle()
    everything = target(page)
    for button, centre in (
        ("#fitSelection", part),
        ("#fitAll", everything),
        ("#viewXYNeg", scene),
        (reset, scene),
    ):
        aim(viewer, "viewYZPos")
        shift_drag(page, 100, 50)
        assert target(page) != pytest.approx(centre, abs=1)
        page.click(button)
        viewer.wait_idle()
        next_frames(page)
        assert target(page) == pytest.approx(centre, abs=1e-6), button


def test_a_panned_side_view_is_saved_and_restored(viewer, tmp_path):
    page = viewer.page
    aim(viewer, "viewYZPos")
    shift_drag(page, *DRAG)
    corners = [viewer.centre(p) for p in ("world/front", "world/hcal_b")]
    shown = [viewer.project(p) for p in corners]
    saved = page.evaluate("saveViewState()")
    # Readable by the viewers that know only an x and y pan: they look at
    # viewCenter + pan, so the whole target is in viewCenter.
    assert saved["version"] == 1
    assert saved["camera"]["pan"] == [0, 0]
    assert saved["camera"]["viewCenter"] == target(page)
    path = tmp_path / "v.view.json"
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert load_view_state(path) == saved
    # Loading replaces the pan of the current view, z included.
    shift_drag(page, 200, 100)
    report = page.evaluate("state => loadViewState(state, 'test')", saved)
    assert report["errors"] == []
    next_frames(page)
    for point, position in zip(corners, shown, strict=True):
        assert viewer.project(point) == pytest.approx(position, abs=0.01)
    assert page.evaluate("saveViewState()")["camera"] == saved["camera"]


@pytest.mark.parametrize("with_centre", [True, False])
def test_an_older_view_with_an_x_y_pan_looks_the_same(viewer, with_centre):
    page = viewer.page
    aim(viewer, "viewYZPos")
    shift_drag(page, *DRAG)  # leaves a z pan that the file does not have
    state = page.evaluate("saveViewState()")
    state["camera"]["pan"] = [12, -7]
    centre = page.evaluate("center")
    if with_centre:
        state["camera"]["viewCenter"] = centre = [5, 6, 7]
    else:
        del state["camera"]["viewCenter"]
    report = page.evaluate("state => loadViewState(state, 'old')", state)
    assert report["errors"] == []
    assert target(page) == [centre[0] + 12, centre[1] - 7, centre[2]]


@pytest.mark.parametrize("source,other", [("a", "b"), ("b", "a")])
def test_linked_panes_pan_together_in_side_views(compare_page, source, other):  # noqa: F811
    page = compare_page
    for view in ("viewXZPos", "viewYZNeg"):
        pane(page, source).evaluate(f"document.getElementById('{view}').onclick()")
        settle(page)
        point = target(pane(page, source))
        before = [pane(page, k).evaluate(SCREEN, point) for k in (source, other)]
        drag(page, source, 60, -40, shift=True)
        after = [pane(page, k).evaluate(SCREEN, point) for k in (source, other)]
        for old, new in zip(before, after, strict=True):
            # Not closer: the panes can differ by a pixel in size, and so in scale.
            assert moved(old, new) == pytest.approx([60, -40], abs=0.3), view


def test_a_pan_in_a_view_without_height_is_ignored(viewer):
    """It has no scale; the picture must be there when the window grows again."""
    page = viewer.page
    before = target(page)
    page.focus("canvas")
    page.evaluate("canvas.style.height = '0'")
    assert page.evaluate("canvas.clientHeight") == 0
    page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Shift+ArrowUp")
    page.evaluate("canvas.style.height = ''")
    page.keyboard.press("ArrowRight")
    next_frames(page)
    assert target(page) == before
    viewer.click_object("world/hcal_b")
    assert viewer.selected() == "world/hcal_b"


@pytest.mark.parametrize("up", [[0, 0, 0], [0, 0, 1]])
def test_a_pan_without_a_usable_up_direction_is_ignored(viewer, up):
    """Rotating sets a new up direction and brings the picture back."""
    page = viewer.page
    aim(viewer, "viewXYPos")  # looks along z
    before = target(page)
    state = page.evaluate("saveViewState()")
    state["camera"]["up"] = up
    report = page.evaluate("state => loadViewState(state, 'edited')", state)
    assert report["errors"] == []
    shift_drag(page, *DRAG)
    page.keyboard.press("ArrowRight")
    next_frames(page)
    assert target(page) == before
    viewer.click_object("world/hcal_b")
    assert viewer.selected() == "world/hcal_b"


def test_linked_panes_survive_a_pan_in_a_very_low_window(compare_page):  # noqa: F811
    page = compare_page
    size = page.viewport_size
    drag(page, "a", 10, 0)  # moves the focus into the pane
    before = target(pane(page, "a"))
    page.set_viewport_size({"width": size["width"], "height": 60})
    settle(page)
    assert pane(page, "a").evaluate("canvas.clientHeight") == 0
    page.keyboard.press("Shift+ArrowRight")
    settle(page)
    page.set_viewport_size(size)
    page.keyboard.press("ArrowRight")
    settle(page)
    for key in ("a", "b"):
        assert target(pane(page, key)) == before
        x, y = pane(page, key).evaluate(SCREEN, before)
        box = pane(page, key).evaluate("canvas.getBoundingClientRect().toJSON()")
        assert [x, y] == pytest.approx([box["width"] / 2, box["height"] / 2], abs=1)
