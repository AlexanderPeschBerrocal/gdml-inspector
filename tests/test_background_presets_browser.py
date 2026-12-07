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

_PIXEL_NEIGHBORHOOD = """point => {
  if (typeof drawFrame === 'function') drawFrame(); else render();
  const m=cameraMvp(), [x,y,z]=point;
  const w=m[3]*x+m[7]*y+m[11]*z+m[15];
  const px=Math.floor(((m[0]*x+m[4]*y+m[8]*z+m[12])/w*.5+.5)*canvas.width);
  const py=Math.floor(((m[1]*x+m[5]*y+m[9]*z+m[13])/w*.5+.5)*canvas.height);
  const colors=new Uint8Array(3*3*4);
  gl.readPixels(px-1,py-1,3,3,gl.RGBA,gl.UNSIGNED_BYTE,colors);
  return [...colors];
}"""


def preset(page, name):
    page.select_option("#presentationPreset", name)
    page.wait_for_function("name => presentation.preset() === name", arg=name)
    next_frames(page)


def inspection_state(page):
    return page.evaluate(
        "(() => { const s = saveViewState(); return {camera:s.camera, projection:s.projection, clipping:s.clipping, filters:s.filters, hierarchy:s.hierarchy, background:s.display.background}; })()"
    )


@pytest.mark.parametrize("kind", KINDS)
def test_feature_edges_omit_face_diagonals_and_all_mode_restores_them(
    watched_page, served, request, kind
):
    page = open_scene(watched_page.page, served, request, kind)
    page.evaluate(
        "viewCenter=[0,0,100]; dist=30; yaw=0.35; pitch=0.15; panX=panY=0; if (typeof requestRender==='function') requestRender()"
    )
    # Sample the front face itself. In the angled view, an interior point at
    # z=100 projects away from the face and its diagonal.
    fill_diagonal = page.evaluate(_PIXEL_NEIGHBORHOOD, [0, 0, 103])
    fill_crease = page.evaluate(_PIXEL_NEIGHBORHOOD, [10, 0, 103])
    page.check("#wireframe")
    next_frames(page)
    assert page.evaluate(_PIXEL_NEIGHBORHOOD, [0, 0, 103]) == fill_diagonal
    assert page.evaluate(_PIXEL_NEIGHBORHOOD, [10, 0, 103]) != fill_crease
    page.select_option("#wireframeMode", "all")
    next_frames(page)
    assert page.evaluate(_PIXEL_NEIGHBORHOOD, [0, 0, 103]) != fill_diagonal
    assert page.evaluate("gl.getError()") == 0
    watched_page.assert_clean()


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
    page.select_option("#wireframeMode", "all")
    assert inspection_state(page) == before
    state = page.evaluate("saveViewState()")
    assert state["display"]["preset"] == name
    assert state["display"]["wireframeMode"] == "all"
    for key, value in PRESETS[name].items():
        assert state["display"][key] == value
    assert state["appearance"]["placements"] == []
    assert all(m["opacity"] == 1 for m in state["appearance"]["materials"])
    assert state["appearance"]["materials"][0]["color"] == "#de45ab"
    empty = page.evaluate(PIXEL, None)
    inside = page.evaluate(PIXEL, [5, -5, 100])
    if name == "wireframe":
        assert inside == empty
        assert page.evaluate(PIXEL, [10, 0, 100]) != empty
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
    page.select_option("#wireframeMode", "all")
    state = page.evaluate("saveViewState()")
    page = open_scene(page, served, request, target)
    report = page.evaluate("state => loadViewState(state, 'preset')", state)
    assert report["errors"] == []
    restored = page.evaluate("saveViewState()")
    for field in ["fill", "preset", "oit", "wireframe", "wireframeMode", "opacity"]:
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
