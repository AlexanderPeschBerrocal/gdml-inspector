"""The navigation hint does not cover the scale bar or the panel button, and the
scale bar lies inside the view (#204)."""

import pytest

from gdml_inspector import cli

from .browser_helpers import next_frames

pytestmark = pytest.mark.usefixtures("webgl_renderer")

# The boxes of what lies over the 3D view, with the text size as drawn.
BOXES = """() => ['#hud, #overlay', '#scaleBar', '#togglePanel'].map(s => {
  const r = document.querySelector(s).getBoundingClientRect();
  return r.width ? [r.left, r.top, r.right, r.bottom] : null;
})"""


@pytest.fixture(scope="module")
def pages(tmp_path_factory, lazy_scene_gdml):
    folder = tmp_path_factory.mktemp("footer")
    gdml = str(lazy_scene_gdml)
    for mode, argv in {
        "standalone": [gdml],
        "lazy": ["--lazy", gdml],
        "compare": ["--compare", gdml, gdml],
    }.items():
        assert cli.main([*argv, "--out", str(folder / f"{mode}.html")]) == 0
    return folder


def overlap(a, b):
    return a and b and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


# Whether the bar lies inside the view, nothing scrolls sideways, and the line is
# as long as its label says.
BAR = """() => {
  const inside = document.querySelector('#scaleBar').getBoundingClientRect();
  const view = document.querySelector('main').getBoundingClientRect();
  const text = document.getElementById('scaleBarLabel').textContent;
  const [, value, unit] = text.match(/^([\\d.]+) (µm|mm|m)/);
  const line = document.getElementById('scaleBarLine').clientWidth;
  const mm = line * millimetresPerPixel(cameraState(), Math.min(canvas.clientWidth, canvas.clientHeight));
  return {
    left: inside.left - view.left, right: view.right - inside.right,
    wider: document.documentElement.scrollWidth - innerWidth,
    lengthError: Math.abs(mm / (value * {'µm': 1e-3, mm: 1, m: 1e3}[unit]) - 1), line,
  };
}"""


def check(page, frame, label):
    next_frames(page)
    # The bar's length and label depend on the zoom; try the widest ones too.
    for dist in frame.evaluate("[1, 1.3, 1.7, 2.3, 3, 4].map(f => f * radius)"):
        frame.evaluate("d => { dist = d; requestRender(); }", dist)
        next_frames(frame)
        hint, scale, button = frame.evaluate(BOXES)
        assert scale, label
        assert not overlap(hint, scale), (label, hint, scale)
        assert not overlap(hint, button), (label, hint, button)
        bar = frame.evaluate(BAR)
        assert bar["left"] >= 0 and bar["right"] >= 0, (label, bar)
        assert bar["wider"] <= 0, (label, bar)
        assert bar["lengthError"] * bar["line"] <= 1, (label, bar)
    return hint


def use_large_text(frame):
    frame.add_style_tag(content="#hud, #overlay, #scaleBar { font-size: 24px }")


@pytest.mark.parametrize("text", ["normal", "large"])
@pytest.mark.parametrize("mode", ["standalone", "lazy"])
def test_the_hint_leaves_the_scale_bar_free(page, served, pages, mode, text):
    page.goto(f"{served(pages)}/{mode}.html")
    if text == "large":
        use_large_text(page)
    widths = (1600, 1280, 1000, 900, 801, 800, 765, 755, 700, 600)
    for panel in ("shown", "hidden"):
        for width in (*widths, 500, 480, 420, 405, 395, 390, 320):
            page.set_viewport_size({"width": width, "height": 360})
            hint = check(page, page, (panel, width))
            view = width - 360 if panel == "shown" else width
            assert hint or view < 460
            if text == "normal" and view > 250:  # the hint wraps, not the bar's label
                assert page.locator("#scaleBarLabel").bounding_box()["height"] < 20
        page.click("#togglePanel")


@pytest.mark.parametrize("text", ["normal", "large"])
def test_the_hint_leaves_the_scale_bar_free_in_a_comparison(page, served, pages, text):
    page.goto(f"{served(pages)}/compare.html")
    page.wait_for_function("latest.a !== null && latest.b !== null")
    if text == "large":
        use_large_text(page.query_selector("#paneA").content_frame())
    for width in (1920, 1500, 1280, 1100, 1000, 800, 660, 500, 360):
        page.set_viewport_size({"width": width, "height": 900})
        for controls in (False, True):
            page.set_checked("#showControls", controls)
            next_frames(page)
            pane = page.query_selector("#paneA").content_frame()
            hint = check(page, pane, (width, controls))
            assert hint or width != 1280 or controls
    page.select_option("#viewMode", "overlay")
    page.wait_for_function("latest.o !== null")
    page.set_viewport_size({"width": 1280, "height": 900})
    assert check(page, page.query_selector("#paneO").content_frame(), "overlay")
