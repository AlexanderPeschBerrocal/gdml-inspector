"""Shaded surfaces: faces of one solid differ, and can be drawn flat again."""

import pytest

from gdml_inspector import cli

from .browser_helpers import VIEWPORT, next_frames, set_range
from .test_appearance_browser import KINDS, PIXEL, colour, open_scene
from .test_compare_browser import compare_page, pane  # noqa: F401 (fixture)

pytestmark = pytest.mark.usefixtures("webgl_renderer")

# The face centres of world/front, a 20 x 20 x 6 mm box at z = 100 mm. Centres of
# faces turned away show the visible face in front of them.
FACES = [
    [10, 0, 100],
    [-10, 0, 100],
    [0, 10, 100],
    [0, -10, 100],
    [0, 0, 103],
    [0, 0, 97],
]
CLOSE_UP = """viewCenter = [0,0,100]; dist = 80; panX = panY = 0; yaw = 0.6; pitch = 0.5;
if (typeof requestRender === 'function') requestRender();"""


def face_colours(page):
    next_frames(page)
    return {tuple(page.evaluate(PIXEL, point)[:3]) for point in FACES}


def close_up(page):
    colour(page, "#c08040")
    page.check("#materialOpacityOverride")
    set_range(page, "#materialOpacity", 100)
    page.evaluate("applyAppearance()")
    page.evaluate(CLOSE_UP)


@pytest.mark.parametrize("projection", ["perspective", "orthographic"])
@pytest.mark.parametrize("oit", [False, True])
@pytest.mark.parametrize("kind", KINDS)
def test_faces_of_a_box_differ_only_when_shaded(
    watched_page, served, request, kind, oit, projection
):
    page = open_scene(watched_page.page, served, request, kind)
    page.select_option("#projection", projection)
    page.set_checked("#oit", oit)
    close_up(page)
    assert page.is_checked("#shading")
    shaded = face_colours(page)
    assert len(shaded) == 3
    levels = sorted(sum(rgb) for rgb in shaded)
    assert min(b - a for a, b in zip(levels, levels[1:], strict=False)) > 15
    page.uncheck("#shading")
    (flat,) = face_colours(page)
    assert flat == pytest.approx((0xC0, 0x80, 0x40), abs=2)
    # Shading darkens and keeps the hue.
    for rgb in shaded:
        assert all(s <= f + 1 for s, f in zip(rgb, flat, strict=True))
        assert rgb[0] / flat[0] == pytest.approx(rgb[1] / flat[1], abs=0.03)
    watched_page.assert_clean()


@pytest.mark.parametrize("lazy", [False, True])
def test_a_small_part_far_from_the_origin_has_even_faces(
    watched_page, served, tmp_path, write_gdml, lazy
):
    """At 14 m, neighbouring pixels of a 0.3 mm part share a float32 coordinate."""
    source = write_gdml(
        solids='<box name="shape" x="0.3" y="0.3" z="0.3" lunit="mm"/>',
        structure="""
<volume name="part"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="part"><volumeref ref="part"/>
    <position x="7000" y="7000" z="10000" unit="mm"/></physvol>
</volume>""",
    )
    out = tmp_path / "page" / "v.html"
    out.parent.mkdir()
    options = ["--lazy", "--default-load", "all"] if lazy else []
    assert cli.main([*options, str(source), "--out", str(out)]) == 0
    page = watched_page.page
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{served(out.parent)}/v.html")
    if lazy:
        page.wait_for_function("Object.values(states).every(s => s.loaded)")
    page.select_option("#presentationPreset", "opaque")
    page.uncheck("#coordinateAxes")
    next_frames(page)
    # Colours that cover more than a sliver of the canvas: background and faces.
    count = page.evaluate(
        """() => {
          if (typeof drawFrame === 'function') drawFrame(); else render();
          const data = new Uint8Array(canvas.width * canvas.height * 4), seen = {};
          gl.readPixels(0, 0, canvas.width, canvas.height, gl.RGBA, gl.UNSIGNED_BYTE, data);
          for (let i = 0; i < data.length; i += 4) {
            const key = [data[i], data[i+1], data[i+2]].map(v => v >> 2).join();
            seen[key] = (seen[key] || 0) + 1;
          }
          return Object.values(seen).filter(n => n > data.length / 4 * 0.002).length;
        }"""
    )
    assert count == 4
    watched_page.assert_clean()


@pytest.mark.parametrize("kind", ["standalone", "instanced"])
def test_shading_is_saved_and_validated(watched_page, served, request, kind):
    page = open_scene(watched_page.page, served, request, kind)
    page.uncheck("#shading")
    state = page.evaluate("saveViewState()")
    assert state["display"]["shading"] is False
    page.check("#shading")
    page.evaluate("s => loadViewState(s)", state)
    assert not page.is_checked("#shading")
    # Views saved before the option existed leave it alone.
    del state["display"]["shading"]
    page.check("#shading")
    page.evaluate("s => loadViewState(s)", state)
    assert page.is_checked("#shading")
    state["display"]["shading"] = "yes"
    report = page.evaluate("s => loadViewState(s)", state)
    assert any("shading" in error for error in report["errors"])
    watched_page.assert_clean()


def test_comparison_status_colours_stay_flat(compare_page):  # noqa: F811
    page = compare_page
    frame = pane(page, "b")
    assert frame.evaluate("shadingOn()") is False
    page.uncheck("#highlightChanges")
    next_frames(page)
    assert frame.evaluate("shadingOn()") is True
