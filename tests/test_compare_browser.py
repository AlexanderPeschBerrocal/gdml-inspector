"""The --compare page's linked cameras (#85) and clipping (#86), driven in
headless Chromium.

Two small fixtures differ by one known placement change (pixel_b usually moves
40 mm), so the panes start with different bounds and so different default
cameras. Navigation goes through the real mouse handlers of each pane.
"""

import json

import pytest

from gdml_inspector import compare

from .browser_helpers import VIEWPORT, next_frames

STRUCTURE = """
<volume name="pixel"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="pixel_a"><volumeref ref="pixel"/>
    <position x="-50" y="0" z="0" unit="mm"/></physvol>
  <physvol name="pixel_b"><volumeref ref="pixel"/>
    <position x="{x}" y="0" z="0" unit="mm"/></physvol>
</volume>"""


@pytest.fixture
def compare_page(page, tmp_path, write_gdml, request):
    solids = '<box name="shape" x="20" y="40" z="60" lunit="mm"/>'
    path_a = write_gdml(solids=solids, structure=STRUCTURE.format(x=50))
    path_b = write_gdml(
        solids=solids, structure=STRUCTURE.format(x=getattr(request, "param", 90))
    )
    output = tmp_path / "compare.html"
    assert (
        compare.main(
            [str(path_a), str(path_b), "--backend", "python", "--out", str(output)]
        )
        == 0
    )
    errors = []
    page.on(
        "console",
        lambda msg: errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_viewport_size(VIEWPORT)
    page.goto(output.resolve().as_uri())
    page.wait_for_function("latest.a !== null && latest.b !== null")
    settle(page)
    yield page
    assert errors == []


def pane(page, key):
    return page.query_selector(f"#pane{key.upper()}").content_frame()


def camera(page, key):
    return pane(page, key).evaluate("JSON.stringify(cameraState())")


def settle(page):
    for key in ("a", "b"):
        next_frames(pane(page, key), 3)
    next_frames(page, 2)


def drag(page, key, dx, dy, shift=False):
    box = pane(page, key).query_selector("#gl").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    if shift:
        page.keyboard.down("Shift")
    page.mouse.down()
    for step in range(1, 6):
        page.mouse.move(x + dx * step / 5, y + dy * step / 5)
    page.mouse.up()
    if shift:
        page.keyboard.up("Shift")
    settle(page)


def wheel(page, key, delta):
    box = pane(page, key).query_selector("#gl").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, delta)
    settle(page)


def test_panes_start_aligned_to_pane_a(compare_page):
    page = compare_page
    assert page.is_checked("#linkCameras")
    assert camera(page, "b") == camera(page, "a")
    # Pane B's own default view would differ: its bounds are wider.
    centre_b = pane(page, "b").evaluate("center")
    assert json.loads(camera(page, "b"))["viewCenter"] != centre_b


@pytest.mark.parametrize("compare_page", [2200], indirect=True)
def test_fitting_a_distant_part_in_b_does_not_clip_a(compare_page):
    page = compare_page
    page.set_viewport_size({"width": 1400, "height": 900})
    page.check("#showControls")
    settle(page)
    pane(page, "b").click("#viewXYPos")
    pane(page, "b").click("#fitAll")
    settle(page)
    assert camera(page, "a") == camera(page, "b")
    # Pick the centre of pixel_a at (-50, 0, 0) in the smaller scene.
    picked = pane(page, "a").evaluate(
        """() => {
          const m = cameraMvp();
          const x = (m[12] - 50 * m[0]) / (m[15] - 50 * m[3]);
          const id = pickAt(Math.floor((1 + x) * canvas.width / 2), Math.floor(canvas.height / 2));
          return SCENE.objects[id]?.path;
        }"""
    )
    assert picked == "world/pixel_a"
    # The linked fit can be farther than A's own zoom limit. A wheel
    # event to zoom out must not jump back in to that limit.
    before = json.loads(camera(page, "a"))["dist"]
    limit = pane(page, "a").evaluate("50 * radius")
    assert before > limit
    wheel(page, "a", 100)
    assert json.loads(camera(page, "a"))["dist"] == before
    wheel(page, "a", -10)
    assert limit < json.loads(camera(page, "a"))["dist"] < before


@pytest.mark.parametrize("source,target", [("a", "b"), ("b", "a")])
def test_orbit_pan_and_zoom_follow_from_either_pane(compare_page, source, target):
    page = compare_page
    before = json.loads(camera(page, target))
    drag(page, source, 80, 30)
    orbited = json.loads(camera(page, target))
    assert orbited["yaw"] != before["yaw"]
    assert camera(page, target) == camera(page, source)
    drag(page, source, 40, -20, shift=True)
    panned = json.loads(camera(page, target))
    assert (panned["panX"], panned["panY"]) != (orbited["panX"], orbited["panY"])
    assert camera(page, target) == camera(page, source)
    wheel(page, source, 300)
    assert json.loads(camera(page, target))["dist"] != panned["dist"]
    assert camera(page, target) == camera(page, source)
    assert page.evaluate("active") == source


def test_linked_panes_are_quiet_without_navigation(compare_page):
    """No feedback loop: once a navigation has been forwarded, neither pane
    reports again until the user moves one of them."""
    page = compare_page
    drag(page, "b", 60, 10)
    page.evaluate(
        """() => { window.reports = 0;
        window.addEventListener('message', e => {
          if (e.data && e.data.type === 'gdml-inspector:camera') window.reports++;
        }); }"""
    )
    for _ in range(3):
        settle(page)
    assert page.evaluate("window.reports") == 0


def test_unlinking_keeps_cameras_and_restores_independent_navigation(compare_page):
    page = compare_page
    drag(page, "a", 50, 0)
    aligned = camera(page, "a")
    page.uncheck("#linkCameras")
    settle(page)
    assert camera(page, "a") == camera(page, "b") == aligned
    drag(page, "a", 70, 20)
    assert camera(page, "b") == aligned
    assert camera(page, "a") != aligned
    wheel(page, "b", -200)
    assert json.loads(camera(page, "b"))["dist"] != json.loads(aligned)["dist"]


def test_relinking_aligns_to_the_last_navigated_pane(compare_page):
    page = compare_page
    page.uncheck("#linkCameras")
    drag(page, "a", 30, 0)
    drag(page, "b", -90, 40)
    view_b = camera(page, "b")
    assert camera(page, "a") != view_b
    page.check("#linkCameras")
    settle(page)
    assert camera(page, "a") == camera(page, "b") == view_b


def test_projection_is_linked(compare_page):
    page = compare_page
    page.check("#showControls")
    settle(page)
    pane(page, "a").select_option("#projection", "orthographic")
    settle(page)
    assert json.loads(camera(page, "b"))["projection"] == "orthographic"
    assert pane(page, "b").eval_on_selector("#projection", "el => el.value") == (
        "orthographic"
    )


def test_controls_start_hidden_and_can_be_shown(compare_page):
    page = compare_page
    hidden = "document.body.classList.contains('controls-hidden')"
    page.wait_for_function(
        f'[paneA, paneB].every(f => f.contentWindow.eval("{hidden}"))'
    )
    assert not pane(page, "a").is_visible("aside")
    page.check("#showControls")
    settle(page)
    for key in ("a", "b"):
        assert pane(page, key).is_visible("aside")


def clipping(page, key):
    return pane(page, key).evaluate("JSON.stringify(getClipState())")


def enabled_clips(page, key):
    state = json.loads(clipping(page, key))
    planes = {p["id"]: p.get("value") for p in state["planes"] if p["enabled"]}
    return planes, state["phi"]["enabled"]


def count_clip_reports(page):
    page.evaluate(
        """() => { window.clipReports = 0;
        window.addEventListener('message', e => {
          if (e.data && e.data.type === 'gdml-inspector:clipping') window.clipReports++;
        }); }"""
    )


@pytest.mark.parametrize("source,target", [("a", "b"), ("b", "a")])
def test_clipping_edits_apply_to_both_panes(compare_page, source, target):
    page = compare_page
    assert page.is_checked("#linkClipping")
    page.check("#showControls")
    settle(page)
    pane(page, source).click("#clipPresetTransverse")
    settle(page)
    planes, _ = enabled_clips(page, target)
    assert list(planes) == ["z-min"]
    assert clipping(page, target) == clipping(page, source)
    # The adopted state shows in the target pane's own controls.
    assert pane(page, target).is_checked("#clipPlane-z-min-enabled")
    pane(page, source).fill("#clipPlane-z-min-number", "12.5")
    pane(page, source).check("#clipPhiEnabled")
    settle(page)
    planes, phi = enabled_clips(page, target)
    assert planes == {"z-min": 12.5} and phi
    assert clipping(page, target) == clipping(page, source)


def test_linked_clipping_does_not_echo(compare_page):
    page = compare_page
    count_clip_reports(page)
    pane(page, "a").evaluate(
        "setClipState({planes: [{id: 'x-max', enabled: true, value: 0}]})"
    )
    for _ in range(3):
        settle(page)
    # Only A's edit is reported: B adopts it silently.
    assert page.evaluate("window.clipReports") == 1
    assert enabled_clips(page, "b") == ({"x-max": 0}, False)


def test_clipping_link_is_independent_of_the_camera_link(compare_page):
    page = compare_page
    page.uncheck("#linkCameras")
    pane(page, "b").evaluate("setClipState({phi: {enabled: true}})")
    settle(page)
    assert enabled_clips(page, "a") == ({}, True)
    page.check("#linkCameras")
    page.uncheck("#linkClipping")
    settle(page)
    drag(page, "a", 50, 0)
    assert camera(page, "a") == camera(page, "b")
    pane(page, "a").evaluate("setClipState({})")
    settle(page)
    assert enabled_clips(page, "a") == ({}, False)
    assert enabled_clips(page, "b") == ({}, True)


def test_relinking_clipping_copies_the_last_edited_pane(compare_page):
    page = compare_page
    page.uncheck("#linkClipping")
    pane(page, "b").evaluate(
        "setClipState({planes: [{id: 'y-min', enabled: true, value: -3}]})"
    )
    pane(page, "a").evaluate(
        "setClipState({planes: [{id: 'z-max', enabled: true, value: 7}]})"
    )
    settle(page)
    assert enabled_clips(page, "b") == ({"y-min": -3}, False)
    # Navigating B makes it the active pane, but A was clipped last.
    drag(page, "b", 30, 0)
    page.check("#linkClipping")
    settle(page)
    assert enabled_clips(page, "b") == ({"z-max": 7}, False)
    assert clipping(page, "a") == clipping(page, "b")


# Renders one frame and counts the pixels that differ from the clear colour.
DRAWN_PIXELS_JS = """() => {
  render();
  const w = canvas.width, h = canvas.height;
  const buf = new Uint8Array(w * h * 4);
  gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, buf);
  let drawn = 0;
  for (let i = 0; i < buf.length; i += 4) {
    if (Math.abs(buf[i] - buf[0]) + Math.abs(buf[i + 1] - buf[1]) + Math.abs(buf[i + 2] - buf[2]) > 9) drawn++;
  }
  return drawn;
}"""


def test_linked_clipping_reaches_the_gpu_output(compare_page):
    """A cut made in pane A at x <= 0 removes pixel_b (at x = 90) from pane
    B's drawing and keeps pixel_a (at x = -50)."""
    page = compare_page
    page.uncheck("#highlightChanges")  # opaque material colours
    settle(page)
    before = pane(page, "b").evaluate(DRAWN_PIXELS_JS)
    pane(page, "a").evaluate(
        "setClipState({planes: [{id: 'x-max', enabled: true, value: 0}]})"
    )
    settle(page)
    after = pane(page, "b").evaluate(DRAWN_PIXELS_JS)
    assert 0 < after < 0.9 * before
