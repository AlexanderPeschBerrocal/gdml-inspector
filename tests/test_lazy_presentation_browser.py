"""Lazy-viewer presentation: the wireframe overlay and the light/dark theme,
matching the standalone viewer's controls."""

import json

import pytest

from .browser_helpers import VIEWPORT, next_frames
from .lazy_scene import (
    click_object,
    copy_of,
    downgrade_to_v1,
    downgrade_to_v3,
    selected,
)

_PIXEL_AT = """([wx, wy, wz]) => {
  render();
  const mvp = cameraMvp();
  const tx=mvp[0]*wx+mvp[4]*wy+mvp[8]*wz+mvp[12], ty=mvp[1]*wx+mvp[5]*wy+mvp[9]*wz+mvp[13], tw=mvp[3]*wx+mvp[7]*wy+mvp[11]*wz+mvp[15];
  const px = new Uint8Array(4);
  gl.readPixels(Math.floor((tx/tw*0.5+0.5)*canvas.width), Math.floor((ty/tw*0.5+0.5)*canvas.height), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
  return Array.from(px);
}"""
_PIXEL_NEIGHBORHOOD = """([wx, wy, wz]) => {
  render();
  const m=cameraMvp();
  const tw=m[3]*wx+m[7]*wy+m[11]*wz+m[15];
  const px=Math.floor(((m[0]*wx+m[4]*wy+m[8]*wz+m[12])/tw*.5+.5)*canvas.width);
  const py=Math.floor(((m[1]*wx+m[5]*wy+m[9]*wz+m[13])/tw*.5+.5)*canvas.height);
  const colors=new Uint8Array(3*3*4);
  gl.readPixels(px-1,py-1,3,3,gl.RGBA,gl.UNSIGNED_BYTE,colors);
  return [...colors];
}"""
_CORNER = """() => { render(); const p = new Uint8Array(4); gl.readPixels(2, 2, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, p); return Array.from(p); }"""

FRONT_CENTRE = [0, 0, 100]  # on the diagonal of the front box's face
FRONT_OFF_EDGE = [5, -5, 100]  # inside a triangle, away from every edge
FRONT_SOLID_EDGE = [10, 0, 100]  # crease between the front and side faces


def open_scene(watched_page, served, directory, *, expand=False):
    page = watched_page.page
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{served(directory)}/v.html")
    page.wait_for_selector("input[data-layer-key]")
    if expand:
        page.evaluate("forceExpand = true")
    page.click("#loadAll")
    page.wait_for_function("Object.values(states).every(s => s.loaded)")
    page.click("#viewXYPos")
    page.uncheck("#coordinateAxes")  # the axes would cross the sampled pixels
    # Fill the view with the 20 x 20 mm front box so its edges are many pixels apart.
    page.evaluate(
        "viewCenter = [0, 0, 100]; dist = 30; panX = panY = 0; requestRender()"
    )
    next_frames(page)
    return page


def pixel(page, point):
    return page.evaluate(_PIXEL_AT, point)


def brightness(colors):
    return sum(value for index, value in enumerate(colors) if index % 4 != 3)


def set_wireframe(page, on):
    page.set_checked("#wireframe", on)
    next_frames(page)


@pytest.mark.parametrize(
    "fixture", ["lazy_scene_baked_dir", "lazy_scene_instanced_dir"]
)
@pytest.mark.parametrize("expand", [False, True])
def test_wireframe_draws_triangle_edges_over_the_fill(
    watched_page, served, request, fixture, expand
):
    page = open_scene(
        watched_page, served, request.getfixturevalue(fixture), expand=expand
    )
    # View the front/right crease away from the silhouette, and sample the
    # actual front face so pixel coverage is stable under perspective.
    page.evaluate("yaw = 0.35; pitch = 0.15; requestRender()")
    centre, off_edge, solid_edge = [0, 0, 103], [5, -5, 103], [10, 0, 103]
    fill_centre = page.evaluate(_PIXEL_NEIGHBORHOOD, centre)
    fill_off = page.evaluate(_PIXEL_NEIGHBORHOOD, off_edge)
    fill_solid_edge = page.evaluate(_PIXEL_NEIGHBORHOOD, solid_edge)
    set_wireframe(page, True)
    assert page.evaluate(_PIXEL_NEIGHBORHOOD, centre) == fill_centre
    assert page.evaluate(_PIXEL_NEIGHBORHOOD, solid_edge) != fill_solid_edge
    assert page.evaluate(_PIXEL_NEIGHBORHOOD, off_edge) == fill_off
    page.select_option("#wireframeMode", "all")
    next_frames(page)
    assert page.evaluate(_PIXEL_NEIGHBORHOOD, centre) != fill_centre
    set_wireframe(page, False)
    assert page.evaluate(_PIXEL_NEIGHBORHOOD, centre) == fill_centre
    assert watched_page.problems == []


@pytest.mark.parametrize(
    "fixture,downgrade",
    [
        ("lazy_scene_baked_dir", downgrade_to_v1),
        ("lazy_scene_instanced_dir", downgrade_to_v3),
    ],
)
def test_older_lazy_exports_fall_back_to_all_edges_with_a_notice(
    watched_page, served, request, tmp_path, fixture, downgrade
):
    directory = copy_of(request.getfixturevalue(fixture), tmp_path)
    downgrade(directory)
    page = open_scene(watched_page, served, directory)
    assert page.input_value("#wireframeMode") == "all"
    assert page.locator('#wireframeMode option[value="feature"]').is_disabled()
    assert "no feature-edge data" in page.inner_text("#edgeModeNote")
    fill = pixel(page, FRONT_CENTRE)
    set_wireframe(page, True)
    assert pixel(page, FRONT_CENTRE) != fill


def test_the_overlay_follows_the_scene_hiding_clipping_and_picking(
    watched_page, served, lazy_scene_dir
):
    page = open_scene(watched_page, served, lazy_scene_dir)
    set_wireframe(page, True)
    with_lines = pixel(page, FRONT_SOLID_EDGE)
    # Hiding the object takes its lines with it (the back box behind shows instead).
    page.evaluate("ensurePlacements()")
    page.wait_for_function("placements !== null")
    page.evaluate(
        "hierarchyHidden.add(placements.objects.find(o => o.path === 'world/front').id); recomputeVisibility()"
    )
    next_frames(page)
    assert pixel(page, FRONT_SOLID_EDGE) != with_lines
    page.evaluate("hierarchyHidden.clear(); recomputeVisibility()")
    next_frames(page)
    assert pixel(page, FRONT_SOLID_EDGE) == with_lines
    # Clipping removes them too.
    page.evaluate("setClipState({planes:[{id:'z-max',enabled:true,value:50}]})")
    next_frames(page)
    assert pixel(page, FRONT_SOLID_EDGE) != with_lines
    page.evaluate("setClipState({})")
    next_frames(page)
    # Picking and highlight are unaffected by the overlay.
    page.evaluate("viewCenter = center.slice(); dist = radius * 1.35; requestRender()")
    next_frames(page)
    click_object(page, "world/hcal_b")
    assert selected(page) == "world/hcal_b"
    assert watched_page.problems == []


def test_toggling_the_overlay_with_mixed_chunks_leaves_no_gl_error(
    watched_page, served, lazy_scene_dir
):
    page = open_scene(watched_page, served, lazy_scene_dir)
    assert set(page.evaluate("Object.values(states).map(s => s.buffers.kind)")) == {
        "baked",
        "instanced",
    }
    for on in (True, False, True):
        set_wireframe(page, on)
        errors = page.evaluate(
            "(() => { render(); const e = []; let x; while ((x = gl.getError()) !== 0 && e.length < 10) e.push(x); return e; })()"
        )
        assert errors == []


def test_dark_mode_changes_the_page_and_the_canvas_background(
    watched_page, served, lazy_scene_dir
):
    page = open_scene(watched_page, served, lazy_scene_dir)
    assert page.is_checked("#darkMode")
    dark = page.evaluate(_CORNER)
    page.uncheck("#darkMode")
    next_frames(page)
    assert "light" in page.get_attribute("body", "class")
    light = page.evaluate(_CORNER)
    assert (
        sum(light[:3]) > sum(dark[:3]) + 300
    )  # a pale background replaces the navy one
    assert (
        page.evaluate("getComputedStyle(document.body).backgroundColor")
        != "rgb(7, 17, 31)"
    )
    page.check("#darkMode")
    next_frames(page)
    assert page.evaluate(_CORNER) == dark


def test_the_wire_colour_follows_the_theme(watched_page, served, lazy_scene_baked_dir):
    page = open_scene(watched_page, served, lazy_scene_baked_dir)
    page.evaluate("yaw = 0.35; pitch = 0.15; requestRender()")
    set_wireframe(page, True)
    page.uncheck("#darkMode")
    next_frames(page)
    light_fill = page.evaluate(_PIXEL_NEIGHBORHOOD, [5, -5, 103])
    light_edge = page.evaluate(_PIXEL_NEIGHBORHOOD, [10, 0, 103])
    assert brightness(light_edge) < brightness(light_fill)  # dark ink on light fill
    page.check("#darkMode")
    next_frames(page)
    dark_fill = page.evaluate(_PIXEL_NEIGHBORHOOD, [5, -5, 103])
    dark_edge = page.evaluate(_PIXEL_NEIGHBORHOOD, [10, 0, 103])
    assert brightness(dark_edge) > brightness(dark_fill)  # light ink on dark fill


def test_saved_views_round_trip_wireframe_and_theme_without_ignoring_them(
    watched_page, served, lazy_scene_dir
):
    page = open_scene(watched_page, served, lazy_scene_dir)
    set_wireframe(page, True)
    page.select_option("#wireframeMode", "all")
    page.uncheck("#darkMode")
    state = page.evaluate("saveViewState()")
    assert (
        state["display"]["wireframe"] is True
        and state["display"]["wireframeMode"] == "all"
        and state["display"]["theme"] == "light"
    )
    set_wireframe(page, False)
    page.check("#darkMode")
    report = page.evaluate(
        """async state => {
          const result = {applied: [], ignored: [], unknown: [], warnings: [], errors: []};
          await applyViewSections(validateViewState(state).state, result);
          return result;
        }""",
        state,
    )
    assert report["ignored"] == []
    assert page.is_checked("#wireframe") and not page.is_checked("#darkMode")


def test_a_standalone_view_sets_the_lazy_theme_and_wireframe(
    watched_page, served, lazy_scene_dir, lazy_scene_standalone
):
    standalone = watched_page.page
    standalone.goto(lazy_scene_standalone.resolve().as_uri())
    standalone.wait_for_selector("#hierarchyTree .tree-row")
    standalone.check("#wireframe")
    standalone.select_option("#wireframeMode", "all")
    standalone.check("#darkMode")
    state = standalone.evaluate("saveViewState()")
    page = open_scene(watched_page, served, lazy_scene_dir)
    page.evaluate("state => loadViewState(state, 'standalone')", state)
    page.wait_for_function("document.getElementById('wireframe').checked === true")
    assert page.is_checked("#darkMode")
    assert json.dumps(state["display"]["wireframe"]) == "true"
    assert page.input_value("#wireframeMode") == "all"
