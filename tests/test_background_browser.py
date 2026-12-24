"""Custom backgrounds, contrast and saved state in both render layouts."""

import copy

import pytest

from .browser_helpers import next_frames, set_range
from .png import pixel
from .test_appearance_browser import KINDS, PIXEL, colour, open_scene, select
from .test_screenshot_browser import output_pixel, take

pytestmark = pytest.mark.usefixtures("webgl_renderer")


def background(page, value):
    page.select_option("#viewBackground", "custom")
    page.eval_on_selector(
        "#viewBackgroundColour",
        "(el, value) => { el.value = value; el.dispatchEvent(new Event('input')); }",
        value,
    )
    next_frames(page)


@pytest.mark.parametrize("kind", KINDS)
def test_custom_background_is_theme_independent_and_used_in_screenshots(
    watched_page, served, request, kind, tmp_path
):
    page = open_scene(watched_page.page, served, request, kind)
    background(page, "#123456")
    actual = page.evaluate(PIXEL, None)
    assert actual[:3] == pytest.approx([18, 52, 86], abs=1)
    page.check("#darkMode")
    next_frames(page)
    assert page.evaluate(PIXEL, None) == actual
    (width, height, channels, rows), _ = take(page, tmp_path, background="theme")
    assert (width, height) == (640, 360)
    assert pixel(rows, channels, 2, 2)[:3] == pytest.approx(actual[:3], abs=1)
    take(page, tmp_path, background="white")
    assert page.evaluate(PIXEL, None) == actual
    page.click("#resetBackground")
    next_frames(page)
    assert page.evaluate(PIXEL, None) != actual
    assert page.is_checked("#darkMode")
    watched_page.assert_clean()


@pytest.mark.parametrize("kind", KINDS)
def test_wireframe_and_highlight_contrast_against_custom_background(
    watched_page, served, request, kind
):
    page = open_scene(watched_page.page, served, request, kind)
    background(page, "#808080")
    colour(page, "#808080")
    page.check("#materialOpacityOverride")
    set_range(page, "#materialOpacity", 100)
    page.evaluate("applyAppearance()")
    page.evaluate(
        "viewCenter = [0,0,100]; dist = 30; panX = panY = 0; if (typeof requestRender === 'function') requestRender()"
    )
    next_frames(page)
    plain = page.evaluate(PIXEL, [0, 0, 100])
    # This test checks wireframe ink contrast, independent of edge filtering.
    page.select_option("#wireframeMode", "all")
    page.check("#wireframe")
    next_frames(page)
    edged = page.evaluate(PIXEL, [0, 0, 100])
    assert sum(plain[:3]) > sum(edged[:3]) + 90
    page.uncheck("#wireframe")
    select(page, "world/front", kind)
    highlighted = page.evaluate(PIXEL, [5, -5, 100])
    assert sum(highlighted[:3]) < 90
    assert page.evaluate("gl.getError()") == 0
    watched_page.assert_clean()


@pytest.mark.parametrize(
    "source,target", [("standalone", "instanced"), ("instanced", "standalone")]
)
def test_background_saved_state_crosses_viewers_and_rejects_bad_values(
    watched_page, served, request, source, target
):
    page = open_scene(watched_page.page, served, request, source)
    background(page, "#901234")
    state = page.evaluate("saveViewState()")
    page = open_scene(page, served, request, target)
    report = page.evaluate("state => loadViewState(state, 'background')", state)
    assert report["errors"] == []
    assert (
        page.evaluate("saveViewState().display.background")
        == state["display"]["background"]
    )
    before = page.evaluate("saveViewState()")
    invalid = copy.deepcopy(state)
    invalid["display"]["background"]["color"] = "url(https://example.invalid)"
    invalid["display"]["opacity"] = 19
    report = page.evaluate("state => loadViewState(state, 'invalid')", invalid)
    assert report["errors"]
    assert page.evaluate("saveViewState()") == before
    watched_page.assert_clean()


def test_background_edits_do_not_fetch_lazy_metadata_or_chunks(
    watched_page, served, request
):
    page = open_scene(watched_page.page, served, request, "instanced", load=False)
    requests = []
    page.on("request", lambda r: requests.append(r.url))
    background(page, "#aabbcc")
    assert not any(url.endswith((".json", ".bin")) for url in requests)
    watched_page.assert_clean()


@pytest.mark.parametrize("kind", ["standalone", "instanced"])
def test_transparent_capture_keeps_the_same_highlight_in_both_alpha_passes(
    watched_page, served, request, kind, tmp_path
):
    page = open_scene(watched_page.page, served, request, kind)
    background(page, "#001122")
    page.uncheck("#shading")  # the highlight colour is checked exactly
    page.check("#materialOpacityOverride")
    set_range(page, "#materialOpacity", 40)
    page.evaluate("applyAppearance()")
    page.evaluate(
        "viewCenter = [0,0,100]; dist = 30; panX = panY = 0; if (typeof requestRender === 'function') requestRender()"
    )
    select(page, "world/front", kind)
    (width, height, channels, rows), _ = take(page, tmp_path, background="transparent")
    x, y = output_pixel(page, [5, -5, 100], width, height)
    rgba = pixel(rows, channels, x, y)
    assert 20 < rgba[3] < 245
    assert rgba[:3] == pytest.approx([255, 255, 255], abs=3)
    assert page.evaluate("presentation.state().color") == "#001122"
    watched_page.assert_clean()
