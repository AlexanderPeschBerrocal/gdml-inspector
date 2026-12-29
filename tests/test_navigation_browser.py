"""Rotating, panning and pinching keep the selection; a click picks (#199)."""

import pytest

from .browser_helpers import VIEWPORT, next_frames
from .test_camera_browser import Viewer

SELECTED = "world/ecal_a"
OTHER = "world/hcal_b"
EMPTY = (VIEWPORT["width"] - 200, VIEWPORT["height"] - 200)


@pytest.fixture(params=["standalone", "lazy"])
def viewer(request, watched_page, served, lazy_scene_dir, lazy_scene_standalone):
    v = Viewer(
        request.param, watched_page, served, lazy_scene_dir, lazy_scene_standalone
    )
    v.page.click("#viewXYPos")
    next_frames(v.page)
    yield v
    watched_page.assert_clean()


def position(viewer, path):
    return viewer.project(viewer.centre(path))


def camera(viewer):
    return viewer.page.evaluate("[yaw, pitch, dist, panX, panY]")


def drag(viewer, *points, button="left"):
    """Press at the first point, move through the others, release at the last."""
    mouse = viewer.page.mouse
    mouse.move(*points[0])
    mouse.down(button=button)
    for x, y in points[1:]:
        mouse.move(x, y, steps=4)
    mouse.up(button=button)
    next_frames(viewer.page)


def test_dragging_does_not_pick(viewer):
    x, y = position(viewer, SELECTED)
    drag(viewer, (x, y), (x + 40, y + 10))
    assert viewer.page.evaluate("selectedObjectId") is None


@pytest.mark.parametrize("modifier", [None, "Shift"])
def test_dragging_keeps_the_selection(viewer, modifier):
    viewer.click_object(SELECTED)
    before = camera(viewer)
    if modifier:
        viewer.page.keyboard.down(modifier)
    x, y = EMPTY
    drag(viewer, (x, y), (x + 60, y + 20))
    if modifier:
        viewer.page.keyboard.up(modifier)
    assert camera(viewer) != before
    assert viewer.selected() == SELECTED
    # The next click picks again, on a part and on the background.
    viewer.click_object(OTHER)
    assert viewer.selected() == OTHER
    viewer.page.mouse.click(*EMPTY)
    next_frames(viewer.page)
    assert viewer.selected() is None


def test_a_drag_back_to_its_start_does_not_pick(viewer):
    viewer.click_object(SELECTED)
    x, y = EMPTY
    drag(viewer, (x, y), (x + 60, y + 20), (x, y))
    assert viewer.selected() == SELECTED


def test_a_click_with_a_slightly_moving_hand_picks(viewer):
    x, y = position(viewer, SELECTED)
    # Back and forth: a long way in total, but never far from the start.
    drag(viewer, (x, y), (x + 2, y), (x - 2, y), (x + 2, y), (x, y))
    assert viewer.selected() == SELECTED


def test_a_drag_released_outside_the_view_does_not_affect_the_next_click(viewer):
    viewer.click_object(SELECTED)
    drag(viewer, EMPTY, (100, EMPTY[1]))  # over the panel
    assert viewer.selected() == SELECTED
    viewer.click_object(OTHER)
    assert viewer.selected() == OTHER


@pytest.mark.parametrize("button", ["right", "middle"])
def test_other_buttons_do_not_pick(viewer, button):
    viewer.click_object(SELECTED)
    drag(viewer, EMPTY, button=button)
    drag(viewer, EMPTY, (EMPTY[0] + 60, EMPTY[1]), button=button)
    assert viewer.selected() == SELECTED
    viewer.click_object(OTHER)
    assert viewer.selected() == OTHER


def test_touch_gestures_do_not_pick_and_a_tap_does(viewer):
    page = viewer.page
    session = page.context.new_cdp_session(page)

    def touch(kind, *points):
        points = [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)]
        session.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

    def tap(x, y):
        touch("touchStart", (x, y))
        touch("touchEnd")
        next_frames(page)

    viewer.click_object(SELECTED)
    x, y = EMPTY
    touch("touchStart", (x, y))
    touch("touchMove", (x + 40, y))
    touch("touchEnd")
    next_frames(page)
    assert viewer.selected() == SELECTED
    touch("touchStart", (x, y), (x + 80, y))
    touch("touchMove", (x - 40, y), (x + 120, y))
    touch("touchEnd")
    next_frames(page)
    assert viewer.selected() == SELECTED
    # A gesture the system takes over ends without a click.
    touch("touchStart", (x, y))
    touch("touchMove", (x + 40, y))
    touch("touchCancel")
    next_frames(page)
    assert viewer.selected() == SELECTED
    tap(*position(viewer, OTHER))
    page.wait_for_function("path => selectedPath === path", arg=OTHER)
    tap(x, y)
    page.wait_for_function("selectedPath === null")


def test_two_fingers_do_not_pick_even_if_they_stay_in_place(viewer):
    """Synthetic events, because browsers differ in whether such a touch ends
    in a click."""
    viewer.click_object(SELECTED)
    viewer.page.evaluate(
        """([x, y]) => {
          canvas.setPointerCapture = () => {}; // these pointers do not exist
          const send = (type, id, dx) => canvas.dispatchEvent(new PointerEvent(type,
            {pointerId: id, clientX: x + dx, clientY: y, bubbles: true}));
          send('pointerdown', 11, 0);
          send('pointerdown', 12, 80);
          send('pointerup', 12, 80);
          send('pointerup', 11, 0);
          canvas.dispatchEvent(new MouseEvent('click', {clientX: x, clientY: y, bubbles: true}));
          delete canvas.setPointerCapture;
        }""",
        list(EMPTY),
    )
    assert viewer.selected() == SELECTED
    viewer.click_object(OTHER)
    assert viewer.selected() == OTHER
