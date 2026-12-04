"""Appearance edits reach rendered pixels, later chunks and saved views."""

import copy

import pytest

from .browser_helpers import VIEWPORT, next_frames, set_range
from .png import pixel
from .test_camera_browser import SCREEN
from .test_screenshot_browser import record, take

pytestmark = pytest.mark.usefixtures("webgl_renderer")
KINDS = ["standalone", "baked", "instanced", "fallback"]
POINT = [-50, 0, 0]
PIXEL = """point => {
  if (typeof drawFrame === 'function') drawFrame(); else render();
  if (point === null) {
    const color = new Uint8Array(4);
    gl.readPixels(2,2,1,1,gl.RGBA,gl.UNSIGNED_BYTE,color);
    return [...color];
  }
  const m = cameraMvp(), [x,y,z] = point;
  const w = m[3]*x+m[7]*y+m[11]*z+m[15];
  const px = Math.floor(((m[0]*x+m[4]*y+m[8]*z+m[12])/w*.5+.5)*canvas.width);
  const py = Math.floor(((m[1]*x+m[5]*y+m[9]*z+m[13])/w*.5+.5)*canvas.height);
  const color = new Uint8Array(4);
  gl.readPixels(px,py,1,1,gl.RGBA,gl.UNSIGNED_BYTE,color);
  return [...color];
}"""


def open_scene(page, served, request, kind, *, load=True):
    page.set_viewport_size(VIEWPORT)
    if kind == "standalone":
        path = request.getfixturevalue("lazy_scene_standalone")
        page.goto(path.resolve().as_uri())
        page.wait_for_selector("#hierarchyTree .tree-row")
    else:
        fixture = (
            "lazy_scene_baked_dir" if kind == "baked" else "lazy_scene_instanced_dir"
        )
        directory = request.getfixturevalue(fixture)
        page.goto(f"{served(directory)}/v.html")
        page.wait_for_selector("input[data-layer-key]")
        if kind == "fallback":
            page.evaluate("forceExpand = true")
        if load:
            page.click("#loadAll")
            page.wait_for_function("Object.values(states).every(s => s.loaded)")
    page.click("#viewXYPos")
    page.uncheck("#coordinateAxes")
    page.uncheck("#darkMode")
    set_range(page, "#opacity", 100)
    next_frames(page)
    return page


def colour(page, value):
    page.select_option("#appearanceMaterial", "G4_Fe")
    page.eval_on_selector(
        "#materialColour",
        "(el, value) => { el.value = value; el.dispatchEvent(new Event('input')); }",
        value,
    )
    page.evaluate("applyAppearance()")  # waits for lazy metadata/upload as well
    next_frames(page)


def select(page, path, kind):
    if kind == "standalone":
        page.evaluate(
            "path => selectObject(SCENE.objects.find(o => o.path === path).id)", path
        )
    else:
        assert page.evaluate("path => selectPath(path)", path)
    page.wait_for_function("path => selectedPath === path", arg=path)
    next_frames(page)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("oit", [False, True])
def test_material_and_placement_edits_change_pixels_and_keep_picking(
    watched_page, served, request, kind, oit
):
    page = open_scene(watched_page.page, served, request, kind)
    page.set_checked("#oit", oit)
    background = page.evaluate(PIXEL, None)
    before = page.evaluate(PIXEL, POINT)
    colour(page, "#ff0000")
    page.check("#materialOpacityOverride")
    set_range(page, "#materialOpacity", 100)
    page.evaluate("applyAppearance()")
    after = page.evaluate(PIXEL, POINT)
    assert after != before
    assert after[0] > after[1] + 50 and after[0] > after[2] + 50

    select(page, "world/ecal_a", kind)
    page.check("#placementOpacityOverride")
    set_range(page, "#placementOpacity", 0)
    page.evaluate("applyAppearance()")
    page.evaluate("clearSelection()")
    assert page.evaluate(PIXEL, POINT) == background
    # The override stays on the placement when filters clear selection.
    page.fill("#search", "hcal")
    page.click("#resetFilters")
    assert page.evaluate("appearance.state().placements") == [
        {"path": "world/ecal_a", "opacity": 0}
    ]
    # Transparency does not change the depth-tested picking policy.
    x, y = page.evaluate(SCREEN, POINT)
    page.mouse.click(x, y)
    page.wait_for_function("selectedPath === 'world/ecal_a'")
    assert page.is_checked("#placementOpacityOverride")
    page.click("#resetAppearance")
    page.evaluate("applyAppearance()")
    assert page.evaluate("appearance.state()") == {
        "palette": "backend",
        "materials": [],
        "placements": [],
    }
    page.check("#wireframe")
    next_frames(page)
    assert page.evaluate("gl.getError()") == 0
    watched_page.assert_clean()


@pytest.mark.parametrize("kind", ["baked", "instanced", "fallback"])
def test_edits_before_loading_apply_to_later_chunks_and_reload(
    watched_page, served, request, kind
):
    page = open_scene(watched_page.page, served, request, kind, load=False)
    requests = []
    page.on("request", lambda r: requests.append(r.url))
    colour(page, "#0000ff")
    assert not any(url.endswith(".bin") for url in requests)
    assert not any("placements.chunks" in url for url in requests)
    assert page.evaluate("Object.values(states).every(s => !s.loaded)")
    page.click("#loadAll")
    page.wait_for_function("Object.values(states).every(s => s.loaded)")
    shown = page.evaluate(PIXEL, POINT)
    assert shown[2] > shown[0] + 50
    page.click("#hideAll")
    page.wait_for_function("Object.values(states).every(s => !s.loaded)")
    page.click("#loadAll")
    page.wait_for_function("Object.values(states).every(s => s.loaded)")
    assert page.evaluate(PIXEL, POINT) == shown
    assert page.evaluate("gl.getError()") == 0
    watched_page.assert_clean()


@pytest.mark.parametrize(
    "source,target", [("standalone", "instanced"), ("instanced", "standalone")]
)
def test_saved_appearance_crosses_viewers_and_rejects_bad_state_atomically(
    watched_page, served, request, source, target, tmp_path
):
    page = open_scene(watched_page.page, served, request, source)
    colour(page, "#00ff00")
    select(page, "world/ecal_a", source)
    page.check("#placementOpacityOverride")
    set_range(page, "#placementOpacity", 25)
    page.evaluate("applyAppearance()")
    saved = page.evaluate("saveViewState()")
    page = open_scene(page, served, request, target)
    report = page.evaluate("state => loadViewState(state, 'test')", saved)
    assert report["errors"] == []
    assert "appearance" in report["applied"]
    assert page.evaluate("saveViewState().appearance") == saved["appearance"]
    (width, height, channels, rows), _ = take(page, tmp_path, legend=True)
    assert "G4_Fe" in record(page)["legend"]
    # The one-material legend's swatch is at the lower left of the PNG.
    assert (width, height) == (640, 360)
    red, green, blue = pixel(rows, channels, 22, 338)[:3]
    assert green > red + 100 and green > blue + 100

    before = page.evaluate("saveViewState()")
    bad = copy.deepcopy(saved)
    bad["appearance"]["placements"][0]["opacity"] = 2
    bad["display"]["opacity"] = 13
    report = page.evaluate("state => loadViewState(state, 'invalid')", bad)
    assert report["errors"]
    assert page.evaluate("saveViewState()") == before
    watched_page.assert_clean()


def test_palette_reset_and_unknown_materials_and_paths_are_reported(
    watched_page, served, request
):
    page = open_scene(watched_page.page, served, request, "standalone")
    before = page.evaluate("appearance.rgba('G4_Fe')")
    page.select_option("#materialPalette", "accessible")
    assert page.evaluate("appearance.rgba('G4_Fe')") != before
    state = page.evaluate("saveViewState()")
    state["appearance"]["materials"] = [{"name": "Gone", "color": "#ffffff"}]
    state["appearance"]["placements"] = [{"path": "world/gone", "opacity": 0.5}]
    report = page.evaluate("state => loadViewState(state, 'unknown')", state)
    assert {u["kind"] for u in report["unknown"]} == {
        "appearance material",
        "appearance placement",
    }
    page.click("#resetAppearance")
    assert page.evaluate("appearance.rgba('G4_Fe')") == before
    watched_page.assert_clean()
