"""Pseudorapidity lines (#98) in both viewers: geometry, camera-facing
plane, GPU output, labels, saved views and screenshots."""

import math

import pytest

from .browser_helpers import next_frames
from .png import pixel, read_png
from .test_camera_browser import SCREEN, Viewer
from .test_screenshot_browser import record, take

ETAS = [0, 1, -1, 2, -2, 3, -3, 4, -4]
TEXTS = ["η=0", "η=1", "η=−1", "η=2", "η=−2", "η=3", "η=−3", "η=4", "η=−4"]


@pytest.fixture(params=["standalone", "lazy"])
def viewer(request, watched_page, served, lazy_scene_dir, lazy_scene_standalone):
    v = Viewer(
        request.param, watched_page, served, lazy_scene_dir, lazy_scene_standalone
    )
    yield v
    assert v.watched.problems == []


def redraw(page):
    page.evaluate("if (typeof requestRender === 'function') requestRender()")
    next_frames(page, 3)


def lines(page):
    """The current eta lines, as drawn: [[start, end], ...] and the labels."""
    return page.evaluate(
        """() => { const e = etaLines(cameraMvp(), etaBox);
          const p = Array.from(e.positions), out = [];
          for (let i = 0; i < p.length; i += 6) out.push([p.slice(i, i + 3), p.slice(i + 3, i + 6)]);
          return {lines: out, labels: e.labels, box: etaBox}; }"""
    )


def visible_labels(page):
    return page.evaluate(
        "[...document.querySelectorAll('#etaLabels .eta-label')]"
        ".filter(s => s.style.display !== 'none').map(s => s.textContent)"
    )


def test_eta_lines_are_off_by_default_and_follow_their_checkbox(viewer):
    page = viewer.page
    assert not page.is_checked("#etaLines")
    assert visible_labels(page) == []
    page.check("#etaLines")
    redraw(page)
    assert visible_labels(page) == TEXTS
    page.uncheck("#etaLines")
    redraw(page)
    assert visible_labels(page) == []


def test_each_line_runs_at_its_eta_from_the_origin_to_the_envelope(viewer):
    page = viewer.page
    page.click("#viewXZPos")
    drawn = lines(page)
    box = drawn["box"]
    bbox = page.evaluate("bbox")
    assert box["r"] == pytest.approx(max(abs(bbox[i]) for i in (0, 1, 3, 4)), rel=1e-6)
    assert box["z"] == pytest.approx(max(abs(bbox[2]), abs(bbox[5])), rel=1e-6)
    # Every side of the box counts, whichever is widest.
    for corners, expected in [
        ([-1, -9, -2, 3, 4, 7], {"r": 9, "z": 7}),
        ([-1, -2, -8, 3, 6, 7], {"r": 6, "z": 8}),
        ([-5, -2, -2, 3, 4, 7], {"r": 5, "z": 7}),
    ]:
        assert page.evaluate("etaEnvelope", corners) == expected
    assert len(drawn["lines"]) == 2 * len(ETAS)
    for index, eta in enumerate(ETAS):
        for start, end in drawn["lines"][2 * index : 2 * index + 2]:
            assert start == [0, 0, 0]
            r, z = math.hypot(end[0], end[1]), end[2]
            theta = math.atan2(r, z)
            assert -math.log(math.tan(theta / 2)) == pytest.approx(eta, abs=1e-5)
            # Ends on the cylinder: on its side or on an end cap.
            on_side = r == pytest.approx(box["r"], rel=1e-5)
            on_cap = abs(z) == pytest.approx(box["z"], rel=1e-5)
            assert on_side or on_cap
            assert r <= box["r"] * (1 + 1e-5) and abs(z) <= box["z"] * (1 + 1e-5)
        # The two sides mirror each other across the beam line.
        (_, a), (_, b) = drawn["lines"][2 * index : 2 * index + 2]
        assert a[2] == pytest.approx(b[2]) and a[0] == pytest.approx(-b[0], abs=1e-3)
    assert [label["text"] for label in drawn["labels"]] == TEXTS


@pytest.mark.parametrize(
    "button, transverse_axis", [("#viewXZPos", 0), ("#viewYZPos", 1)]
)
def test_lines_lie_in_the_r_z_plane_facing_the_camera(viewer, button, transverse_axis):
    page = viewer.page
    page.click(button)
    redraw(page)
    other = 1 - transverse_axis
    for _start, end in lines(page)["lines"]:
        assert end[other] == pytest.approx(0, abs=1e-3)
    eta0 = lines(page)["lines"][0][1]
    assert abs(eta0[transverse_axis]) == pytest.approx(lines(page)["box"]["r"])


def test_the_labelled_side_is_towards_screen_right_or_up(viewer):
    page = viewer.page
    page.click("#viewXZPos")
    page.check("#etaLines")
    redraw(page)
    centre = page.evaluate(SCREEN, [0, 0, 0])
    end = page.evaluate(SCREEN, lines(page)["labels"][0]["point"])
    assert end[0] > centre[0] + 10 or end[1] < centre[1] - 10


def violet_near(page, point, radius=3):
    x, y = page.evaluate(SCREEN, point)
    shot = page.screenshot(
        clip={
            "x": x - radius,
            "y": y - radius,
            "width": 2 * radius + 1,
            "height": 2 * radius + 1,
        }
    )
    width, height, channels, rows = read_png(shot)
    return any(
        (lambda r, g, b: r > 120 and b > 180 and g < 150 and b - g > 60)(
            *pixel(rows, channels, i, j)[:3]
        )
        for i in range(width)
        for j in range(height)
    )


def test_eta_lines_reach_the_gpu_output(viewer):
    page = viewer.page
    page.click("#viewXZPos")
    redraw(page)
    # Halfway along the eta = 1 line, on both sides of the beam.
    ends = [end for _start, end in lines(page)["lines"][2:4]]
    points = [[c / 2 for c in end] for end in ends]
    assert not any(violet_near(page, p) for p in points)
    page.check("#etaLines")
    redraw(page)
    assert all(violet_near(page, p) for p in points)


def test_a_saved_view_keeps_the_eta_lines(viewer):
    page = viewer.page
    assert page.evaluate("saveViewState()")["display"]["etaLines"] is False
    page.check("#etaLines")
    state = page.evaluate("saveViewState()")
    assert state["display"]["etaLines"] is True
    page.uncheck("#etaLines")
    report = page.evaluate("state => loadViewState(state, 'view.json')", state)
    assert report["errors"] == []
    assert page.is_checked("#etaLines")
    state["display"]["etaLines"] = "yes"
    report = page.evaluate("state => loadViewState(state, 'bad.json')", state)
    assert any("etaLines" in error for error in report["errors"])


def test_screenshots_carry_the_eta_lines_and_their_labels(viewer, tmp_path):
    page = viewer.page
    page.click("#viewXZPos")
    page.check("#etaLines")
    redraw(page)
    (width, height, channels, rows), _ = take(
        page, tmp_path, width=1280, height=720, axes=False
    )
    assert record_labels(page) == TEXTS
    page.uncheck("#etaLines")
    redraw(page)
    take(page, tmp_path, width=1280, height=720, axes=True)
    assert record_labels(page) == ["X", "Y", "Z"]
    assert record(page)["width"] == width


def record_labels(page):
    return page.evaluate("lastScreenshot.labels")
