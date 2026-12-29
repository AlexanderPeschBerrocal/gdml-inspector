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


def touch_input(page):
    session = page.context.new_cdp_session(page)

    def touch(kind, *points):
        points = [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(points)]
        session.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": points})

    return touch


def press_and_click(viewer, pointer_type, *offsets):
    """A press at EMPTY that moves through `offsets` (CSS pixels) and the click
    after it. Synthetic, for what the browser's own input cannot produce here."""
    viewer.page.evaluate(
        """([x, y, pointerType, offsets]) => {
          canvas.setPointerCapture = () => {}; // this pointer does not exist
          const at = dx => ({pointerId: 21, pointerType, clientX: x + dx, clientY: y, bubbles: true});
          canvas.dispatchEvent(new PointerEvent('pointerdown', at(0)));
          for (const dx of offsets) canvas.dispatchEvent(new PointerEvent('pointermove', at(dx)));
          const end = at(offsets[offsets.length - 1]);
          canvas.dispatchEvent(new PointerEvent('pointerup', end));
          canvas.dispatchEvent(new PointerEvent('click', {...end, detail: 1}));
          delete canvas.setPointerCapture;
        }""",
        [*EMPTY, pointer_type, list(offsets)],
    )
    next_frames(viewer.page)


def lone_click(viewer, detail):
    """A click on the background without a press."""
    viewer.page.evaluate(
        """([x, y, detail]) => canvas.dispatchEvent(
          new MouseEvent('click', {clientX: x, clientY: y, detail, bubbles: true}))""",
        [*EMPTY, detail],
    )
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
    touch = touch_input(page)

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
          canvas.dispatchEvent(new MouseEvent('click', {clientX: x, clientY: y, bubbles: true, detail: 1}));
          delete canvas.setPointerCapture;
        }""",
        list(EMPTY),
    )
    assert viewer.selected() == SELECTED
    viewer.click_object(OTHER)
    assert viewer.selected() == OTHER


@pytest.mark.parametrize(
    "pointer_type, slide, picks",
    [
        ("touch", 11, True),
        ("touch", 13, False),
        ("mouse", 3, True),
        ("mouse", 5, False),
        ("pen", 3, True),
        ("pen", 5, False),
    ],
)
def test_a_finger_may_slide_further_in_a_click(viewer, pointer_type, slide, picks):
    viewer.click_object(SELECTED)
    press_and_click(viewer, pointer_type, slide)
    assert viewer.selected() == (None if picks else SELECTED)


def test_a_sliding_tap_selects(viewer):
    page = viewer.page
    touch = touch_input(page)
    x, y = position(viewer, "world/front")
    touch("touchStart", (x, y))
    touch("touchMove", (x + 5, y))
    touch("touchMove", (x + 10, y))
    touch("touchEnd")
    page.wait_for_function("selectedPath === 'world/front'")


@pytest.mark.parametrize("detail", [0, 1])
@pytest.mark.parametrize("gesture", ["right", "middle", "cancelled touch"])
def test_a_click_without_a_press_picks_after_a_gesture(viewer, gesture, detail):
    """A script or assistive technology can send a click on its own."""
    page = viewer.page
    viewer.click_object(SELECTED)
    x, y = EMPTY
    if gesture == "cancelled touch":
        touch = touch_input(page)
        touch("touchStart", (x, y))
        touch("touchMove", (x + 40, y))
        touch("touchCancel")
        next_frames(page)
    else:
        drag(viewer, (x, y), (x + 60, y), button=gesture)
    assert viewer.selected() == SELECTED
    lone_click(viewer, detail)
    assert viewer.selected() is None


@pytest.mark.parametrize("fingers", [1, 2])
def test_a_scripted_click_picks_after_a_touch_drag(viewer, fingers):
    """The browser sends no click after a long touch drag or a pinch."""
    viewer.click_object(SELECTED)
    touch = touch_input(viewer.page)
    x, y = EMPTY
    touch("touchStart", *[(x + 80 * i, y) for i in range(fingers)])
    touch("touchMove", *[(x + 80 * i + 40, y) for i in range(fingers)])
    touch("touchEnd")
    next_frames(viewer.page)
    assert viewer.selected() == SELECTED
    lone_click(viewer, 0)
    assert viewer.selected() is None


def test_the_main_button_does_not_pick_while_another_one_drags(viewer):
    viewer.click_object(SELECTED)
    mouse = viewer.page.mouse
    x, y = EMPTY
    mouse.move(x, y)
    mouse.down(button="right")
    mouse.move(x + 40, y, steps=4)
    for step in (1, 2):
        mouse.down()
        mouse.move(x + 40 + 20 * step, y, steps=4)
        mouse.up()
        next_frames(viewer.page)
        assert viewer.selected() == SELECTED
    mouse.up(button="right")
    viewer.click_object(OTHER)
    assert viewer.selected() == OTHER


def pen_drag(viewer, start, end):
    session = viewer.page.context.new_cdp_session(viewer.page)

    def pen(kind, x, y, buttons):
        session.send(
            "Input.dispatchMouseEvent",
            {
                "type": kind,
                "x": x,
                "y": y,
                "button": "left" if kind != "mouseMoved" or buttons else "none",
                "buttons": buttons,
                "clickCount": 0 if kind == "mouseMoved" else 1,
                "pointerType": "pen",
                "force": 0.5,
            },
        )

    (x0, y0), (x1, y1) = start, end
    pen("mouseMoved", x0, y0, 0)
    pen("mousePressed", x0, y0, 1)
    for step in (1, 2, 3, 4):
        pen("mouseMoved", x0 + (x1 - x0) * step / 4, y0 + (y1 - y0) * step / 4, 1)
    pen("mouseReleased", x1, y1, 0)
    next_frames(viewer.page)


def select_page_text(viewer):
    viewer.page.mouse.click(*EMPTY)
    viewer.page.keyboard.press("Control+a")
    assert viewer.page.evaluate("getSelection().toString().length") > 0


@pytest.mark.parametrize("pointer", ["mouse", "pen"])
def test_a_drag_with_selected_page_text_rotates_to_its_end(viewer, pointer):
    """The browser would drag the text instead and stop sending pointer events."""
    select_page_text(viewer)
    yaw = viewer.page.evaluate("yaw")
    x, y = EMPTY
    if pointer == "pen":
        pen_drag(viewer, (x, y), (x + 80, y))
    else:
        drag(viewer, (x, y), (x + 80, y))
    assert viewer.page.evaluate("yaw") == pytest.approx(yaw + 80 * 0.006)


@pytest.mark.parametrize("then", ["mouse", "touch"])
def test_clicks_pick_after_a_pen_drag_with_selected_page_text(viewer, then):
    page = viewer.page
    select_page_text(viewer)
    x, y = EMPTY
    pen_drag(viewer, (x, y), (x + 40, y))
    page.evaluate("getSelection().removeAllRanges()")
    for path in (SELECTED, OTHER):
        if then == "mouse":
            viewer.click_object(path)
        else:
            touch = touch_input(page)
            touch("touchStart", position(viewer, path))
            touch("touchEnd")
        page.wait_for_function("path => selectedPath === path", arg=path, timeout=5000)
