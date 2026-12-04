"""Presets change presentation while preserving the geometry inspection state."""

import pytest

from .browser_helpers import next_frames, set_range
from .png import pixel
from .test_appearance_browser import KINDS, PIXEL, colour, open_scene, select
from .test_background_browser import background
from .test_screenshot_browser import output_pixel, take

pytestmark = pytest.mark.usefixtures("webgl_renderer")
PRESETS = {
    "opaque": {"opacity": 100, "wireframe": False, "fill": True, "oit": False},
    "translucent": {"opacity": 45, "wireframe": False, "fill": True, "oit": True},
    "wireframe": {"opacity": 100, "wireframe": True, "fill": False, "oit": False},
}


def preset(page, name):
    page.select_option("#presentationPreset", name)
    page.wait_for_function("name => presentation.preset() === name", arg=name)
    next_frames(page)


def inspection_state(page):
    return page.evaluate(
        "(() => { const s = saveViewState(); return {camera:s.camera, projection:s.projection, clipping:s.clipping, filters:s.filters, hierarchy:s.hierarchy, background:s.display.background}; })()"
    )


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("name", PRESETS)
def test_presets_change_pixels_and_preserve_inspection_state(
    watched_page, served, request, kind, name, tmp_path
):
    page = open_scene(watched_page.page, served, request, kind)
    background(page, "#123456")
    colour(page, "#de45ab")
    page.fill("#search", "front")
    if kind != "standalone":
        page.evaluate("filtersChanged()")
    page.evaluate(
        "setClipState({planes:[{id:'z-min',enabled:true,value:90}]}); viewCenter=[0,0,100]; dist=30; panX=panY=0; if (typeof requestRender==='function') requestRender()"
    )
    select(page, "world/front", kind)
    page.check("#placementOpacityOverride")
    set_range(page, "#placementOpacity", 10)
    page.evaluate("applyAppearance()")
    before = inspection_state(page)
    preset(page, name)
    assert inspection_state(page) == before
    state = page.evaluate("saveViewState()")
    assert state["display"]["preset"] == name
    for key, value in PRESETS[name].items():
        assert state["display"][key] == value
    assert state["appearance"]["placements"] == []
    assert all(m["opacity"] == 1 for m in state["appearance"]["materials"])
    assert state["appearance"]["materials"][0]["color"] == "#de45ab"
    empty = page.evaluate(PIXEL, None)
    inside = page.evaluate(PIXEL, [5, -5, 100])
    if name == "wireframe":
        assert inside == empty
        assert page.evaluate(PIXEL, [0, 0, 100]) != empty
        (width, height, channels, rows), _ = take(page, tmp_path, background="theme")
        x, y = output_pixel(page, [5, -5, 100], width, height)
        assert pixel(rows, channels, x, y)[:3] == pytest.approx(empty[:3], abs=1)
    else:
        assert inside != empty
    # Picking still uses the full solid's ID surface in wireframe-only mode.
    assert page.evaluate("selectedPath") == "world/front"
    assert page.evaluate("gl.getError()") == 0
    watched_page.assert_clean()


@pytest.mark.parametrize(
    "source,target", [("standalone", "instanced"), ("instanced", "standalone")]
)
@pytest.mark.parametrize("name", PRESETS)
def test_presets_round_trip_across_viewers_and_manual_edits_are_custom(
    watched_page, served, request, source, target, name
):
    page = open_scene(watched_page.page, served, request, source)
    preset(page, name)
    state = page.evaluate("saveViewState()")
    page = open_scene(page, served, request, target)
    report = page.evaluate("state => loadViewState(state, 'preset')", state)
    assert report["errors"] == []
    restored = page.evaluate("saveViewState()")
    for field in ["fill", "preset", "oit", "wireframe", "opacity"]:
        assert restored["display"][field] == state["display"][field]
    assert restored["appearance"] == state["appearance"]
    assert page.input_value("#presentationPreset") == name
    partial = {
        "format": state["format"],
        "version": state["version"],
        "viewer": restored["viewer"],
        "camera": state["camera"],
    }
    report = page.evaluate("state => loadViewState(state, 'camera only')", partial)
    assert report["errors"] == []
    assert page.input_value("#presentationPreset") == name
    set_range(page, "#opacity", 33)
    assert page.input_value("#presentationPreset") == "custom"
    preset(page, name)
    colour(page, "#123456")
    assert page.input_value("#presentationPreset") == "custom"
    watched_page.assert_clean()
