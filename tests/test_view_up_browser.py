"""A saved view whose up direction cannot be used shows the geometry at once (#268).

These tests look at the first picture after loading, before any rotation or pan."""

import json
import math

import pytest

from gdml_inspector import cli
from gdml_inspector.viewstate import load_view_state

from .browser_helpers import VIEWPORT, next_frames
from .test_camera_browser import VIEWS, Viewer
from .test_compare_browser import compare_page, pane, settle  # noqa: F401
from .test_pan_browser import ROTATIONS, drawn_pixels, moved, shift_drag, target
from .test_viewstate import BUILD, EXAMPLE

UP = math.pi / 2
# What lookAt gives: the directions right, up and towards the eye as rows.
AXES = """() => {
  const c = cameraState(), eye = cameraEye(c), target = cameraTarget(c);
  const m = lookAt(eye, target, c.up);
  return [0, 1, 2].map(r => [m[r], m[4 + r], m[8 + r]]);
}"""
MATRIX = "Array.from(cameraMvp())"
# (yaw, pitch, up, the up direction that is shown)
UNUSABLE = [
    (0, 0, [0, 0, 1], [0, 1, 0]),
    (math.pi, 0, [0, 0, 7], [0, 1, 0]),
    (0, 0, [0, 5e-10, 1], [0, 1, 0]),
    (0, 0, [0, 0, 1e-320], [0, 1, 0]),
    (0, 0, [0, 0, 0], [0, 1, 0]),
    (UP, 0, [-1, 0, 0], [0, 1, 0]),
    # Along y, `up` belongs to yaw: where the y axis points just before.
    (0, UP, [0, 1, 0], [0, 0, -1]),
    (0, UP, [0, 0, 0], [0, 0, -1]),
    (UP, UP, [0, 1, 0], [-1, 0, 0]),
    (0, -UP, [0, 1, 0], [0, 0, 1]),
    (0, UP, [0, -1, 0], [0, 0, 1]),
]


@pytest.fixture(params=["standalone", "lazy"])
def viewer(request, watched_page, served, lazy_scene_dir, lazy_scene_standalone):
    v = Viewer(
        request.param, watched_page, served, lazy_scene_dir, lazy_scene_standalone
    )
    v.page.add_style_tag(
        content="#hud, #overlay, #scaleBar, #togglePanel { display: none !important }"
        " canvas { outline: none !important }"
    )
    yield v
    watched_page.assert_clean()


def load(page, state):
    report = page.evaluate("state => loadViewState(state, 'edited')", state)
    assert report["errors"] == [] and "camera" in report["applied"]
    next_frames(page)
    return [w for w in report["warnings"] if "up direction" in w]


def test_the_first_picture_has_an_up_direction(viewer):
    page = viewer.page
    saved = page.evaluate("saveViewState()")
    for yaw, pitch, up, shown in UNUSABLE:
        state = {**saved, "camera": {**saved["camera"]}}
        state["camera"] |= {"yaw": yaw, "pitch": pitch, "up": up}
        assert len(load(page, state)) == 1, (yaw, pitch, up)
        assert "up direction" in page.inner_text("#viewMessage")
        _, screen_up, to_eye = page.evaluate(AXES)
        assert screen_up == pytest.approx(shown, abs=1e-6), (yaw, pitch, up)
        direction = [
            math.cos(pitch) * math.sin(yaw),
            math.sin(pitch),
            math.cos(pitch) * math.cos(yaw),
        ]
        assert to_eye == pytest.approx(direction, abs=1e-6)
        camera = page.evaluate("saveViewState()")["camera"]
        assert {**camera, "up": up} == state["camera"]  # only `up` is different
        assert len(drawn_pixels(page)) > 100, (yaw, pitch, up)
        # Saving the view again repairs the file.
        assert load(page, page.evaluate("saveViewState()")) == []


def test_the_picture_is_the_one_of_the_axis_view(viewer):
    page = viewer.page
    page.click("#viewXYPos")
    next_frames(page)
    matrix, pixels = page.evaluate(MATRIX), drawn_pixels(page)
    state = page.evaluate("saveViewState()")
    state["camera"]["up"] = [0, 0, 1]
    page.click("#viewYZNeg")
    load(page, state)
    assert page.evaluate(MATRIX) == matrix
    assert drawn_pixels(page) == pixels


def test_usable_views_keep_exactly_their_camera(viewer):
    page = viewer.page
    states = []
    for view in VIEWS:
        page.click(f"#{view}")
        states.append(page.evaluate("saveViewState()"))
        page.evaluate(
            "({yaw, pitch, up: cameraUp} = orbitedCamera(cameraState(), 9, 4))"
        )
        states.append(page.evaluate("saveViewState()"))
    nearly = [(0, 0, [0, 2e-9, 1]), (0.4, UP - 2e-9, [0, 1, 0]), (0, 0, [3, 1e50, 2])]
    for yaw, pitch, up in [*ROTATIONS, *nearly]:
        camera = {**states[0]["camera"], "yaw": yaw, "pitch": pitch, "up": up}
        states.append({**states[0], "camera": camera})
    for state in states:
        assert load(page, state) == []
        camera = state["camera"]
        assert page.evaluate("saveViewState()")["camera"] == camera
        # The matrix of the camera in the file, without any check of it.
        assert page.evaluate(MATRIX) == page.evaluate(
            """c => {
              const camera = {...c, panX: 0, panY: 0, panZ: 0, projection};
              const aspect = canvas.width / canvas.height;
              return Array.from(cameraMatrix(camera, aspect, ...cameraRange(camera, aspect, bbox)));
            }""",
            camera,
        ), camera


@pytest.mark.parametrize(
    "up, same_as",
    [
        ([0, 5e-324, 0], [0, 1, 0]),
        ([1e-200, 2e-200, 0], [1, 2, 0]),
        ([1.7e308, 1.7e308, 1.7e308], [1, 1, 1]),
        ([-1e200, 1e200, 0], [-1, 1, 0]),
    ],
)
def test_the_length_of_the_up_direction_does_not_matter(viewer, up, same_as):
    page = viewer.page
    state = page.evaluate("saveViewState()")
    state["camera"]["up"] = same_as
    assert load(page, state) == []
    expected = page.evaluate(MATRIX)
    state["camera"]["up"] = up
    assert load(page, state) == []
    assert page.evaluate(MATRIX) == pytest.approx(expected, rel=1e-5, abs=1e-5)
    assert len(drawn_pixels(page)) > 100


def test_linked_panes_get_the_usable_direction(compare_page):  # noqa: F811
    page = compare_page
    state = pane(page, "a").evaluate("saveViewState()")
    state["camera"] |= {"yaw": 0, "pitch": 0, "up": [0, 0, 1]}
    assert len(load(pane(page, "a"), state)) == 1
    settle(page)
    for key in ("a", "b"):
        assert pane(page, key).evaluate("cameraState().up") == [0, 1, 0]
        assert None not in pane(page, key).evaluate(MATRIX)
        assert len(drawn_pixels(pane(page, key))) > 100


@pytest.mark.parametrize("pitch", [0, UP])
def test_the_repaired_view_can_be_panned_and_rotated(viewer, pitch):
    page = viewer.page
    state = page.evaluate("saveViewState()")
    state["camera"] |= {"yaw": 0, "pitch": pitch, "up": [0, 0, 0]}
    load(page, state)
    point = target(page)
    before = viewer.project(point)
    shift_drag(page, 110, -70)
    assert moved(before, viewer.project(point)) == pytest.approx([110, -70], abs=0.05)
    _, old_up, _ = page.evaluate(AXES)
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowUp")
    next_frames(page)
    _, new_up, _ = page.evaluate(AXES)
    # A small turn: the picture does not jump to another orientation.
    assert sum(a * b for a, b in zip(old_up, new_up, strict=True)) > 0.9


@pytest.mark.parametrize("mode", ["standalone", "lazy"])
def test_an_embedded_view_is_repaired_when_the_page_opens(
    watched_page, served, tmp_path, capsys, mode
):
    state = {
        "format": "gdml-inspector-view",
        "version": 1,
        "viewer": mode,
        "camera": {"yaw": 0, "pitch": 0, "dist": 900, "pan": [0, 0], "up": [0, 0, 1]},
    }
    view = tmp_path / "v.json"
    view.write_text(json.dumps(state), encoding="utf-8")
    args = [str(EXAMPLE), *BUILD, "--view-state", str(view)]
    if mode == "lazy":
        args += ["--lazy", "--default-load", "all"]
    assert cli.main([*args, "--out", str(tmp_path / "page.html")]) == 0
    assert '"camera.up"' in capsys.readouterr().err
    page = watched_page.page
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{served(tmp_path)}/page.html")
    page.wait_for_function("window.lastViewReport")
    if mode == "lazy":
        page.wait_for_function("Object.values(states).every(s => s.loaded)")
    next_frames(page)
    assert "up direction" in page.inner_text("#viewMessage")
    assert page.evaluate("cameraUp") == [0, 1, 0]
    assert None not in page.evaluate(MATRIX)
    assert len(drawn_pixels(page)) > 100
    watched_page.assert_clean()


def test_the_export_warns_about_the_views_that_the_viewer_repairs(
    viewer, tmp_path, capsys
):
    state = viewer.page.evaluate("saveViewState()")
    cameras = [(yaw, pitch, up) for yaw, pitch, up, _ in UNUSABLE]
    cameras += [*ROTATIONS, (0, 0, [0, 2e-9, 1]), (0, 0, [1.7e308] * 3)]
    cameras += [(0.3, UP - 2e-9, [0, 1, 0]), (0.3, UP - 5e-10, [0, 1, 0])]
    cameras += [(0, UP, [0, 0, 1]), (0, 0, [0, 5e-324, 0]), (1e9, 1e9, [0, 1, 0])]
    path = tmp_path / "v.json"
    for yaw, pitch, up in cameras:
        state["camera"] |= {"yaw": yaw, "pitch": pitch, "up": up}
        path.write_text(json.dumps(state), encoding="utf-8")
        load_view_state(path)
        warned = '"camera.up"' in capsys.readouterr().err
        assert warned == (len(load(viewer.page, state)) == 1), (yaw, pitch, up)
