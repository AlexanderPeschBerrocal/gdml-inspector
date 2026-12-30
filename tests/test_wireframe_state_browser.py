"""Wireframe lines show the background, selection, filters and opacity that were
set before the wireframe was switched on (#204)."""

import json

import pytest

from .browser_helpers import VIEWPORT
from .lazy_scene import open_lazy

pytestmark = pytest.mark.usefixtures("webgl_renderer")

# The strongest contrast to the background within a few pixels around a line.
CONTRAST = """path => {
  if (typeof drawFrame === 'function') drawFrame(); else render();
  const objects = typeof SCENE !== 'undefined' ? SCENE.objects : placements.objects;
  const [x0, y0, z0, x1, y1, z1] = objects.find(o => o.path === path).bbox;
  const data = new Uint8Array(canvas.width * canvas.height * 4);
  gl.readPixels(0, 0, canvas.width, canvas.height, gl.RGBA, gl.UNSIGNED_BYTE, data);
  const m = cameraMvp(), project = (x, y, z) => {
    const w = m[3]*x + m[7]*y + m[11]*z + m[15];
    return [(m[0]*x + m[4]*y + m[8]*z + m[12]) / w, (m[1]*x + m[5]*y + m[9]*z + m[13]) / w];
  };
  // Seen along -z, the left edge of the front face is a vertical line.
  const [a, b] = project(x0, (y0 + y1) / 2, z1);
  const px = Math.round((a*0.5 + 0.5) * canvas.width), py = Math.round((b*0.5 + 0.5) * canvas.height);
  let best = [0, null];
  for (let dx = -3; dx <= 3; dx++) {
    const c = [...data.slice(4 * (py * canvas.width + px + dx)).slice(0, 3)];
    const d = c.reduce((sum, v, i) => sum + Math.abs(v - data[i]), 0);
    if (d > best[0]) best = [d, c];
  }
  return {contrast: best[0], colour: best[1]};
}"""


@pytest.fixture(params=["standalone", "lazy"])
def viewer(request, watched_page, served, lazy_scene_dir, lazy_scene_standalone):
    page = watched_page.page
    if request.param == "standalone":
        page.set_viewport_size(VIEWPORT)
        page.goto(lazy_scene_standalone.resolve().as_uri())
        page.click("#viewXYPos")
    else:
        open_lazy(watched_page, served, lazy_scene_dir)
        page.evaluate("ensureAllDetails()")
    page.uncheck("#darkMode")
    page.uncheck("#coordinateAxes")
    page.evaluate("dist = 200")
    yield page
    watched_page.assert_clean()


def background(page, colour):
    page.select_option("#viewBackground", "custom")
    page.evaluate(
        """v => { const el = document.getElementById('viewBackgroundColour');
        el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); }""",
        colour,
    )


@pytest.mark.parametrize("colour,line", [("#000000", 255), ("#ffffff", 0)])
def test_lines_contrast_with_a_background_chosen_before(viewer, colour, line):
    background(viewer, colour)
    viewer.uncheck("#fillSurfaces")
    viewer.check("#wireframe")
    seen = viewer.evaluate(CONTRAST, "world/front")
    assert seen["contrast"] > 300, seen
    # The same after changing the kind of edges, which rebuilds the lines.
    viewer.select_option("#wireframeMode", "all")
    assert viewer.evaluate(CONTRAST, "world/front")["contrast"] > 300


def test_a_part_selected_before_is_highlighted(viewer):
    viewer.uncheck("#fillSurfaces")
    view = viewer.evaluate("saveViewState()")
    view["hierarchy"]["selectedPath"] = "world/front"
    view["display"].pop("wireframe")
    viewer.evaluate("v => loadViewState(v, 'test')", view)
    viewer.wait_for_function("selectedObjectId !== null")
    viewer.check("#wireframe")
    red, _green, blue = viewer.evaluate(CONTRAST, "world/front")["colour"]
    assert red > blue + 15  # the yellow highlight, not a grey line
    viewer.select_option("#wireframeMode", "all")
    red, _green, blue = viewer.evaluate(CONTRAST, "world/front")["colour"]
    assert red > blue + 15


def test_hidden_and_transparent_parts_have_no_lines(viewer):
    viewer.uncheck("#fillSurfaces")
    background(viewer, "#000000")
    for change in (
        {"hierarchy": {"hiddenPaths": ["world/front", "world/back"]}},
        {
            "appearance": {
                "palette": "backend",
                "materials": [],
                "placements": [
                    {"path": p, "opacity": 0} for p in ("world/front", "world/back")
                ],
            }
        },
    ):
        viewer.uncheck("#wireframe")
        view = json.loads(viewer.evaluate("JSON.stringify(saveViewState())"))
        for section, values in change.items():
            view[section].update(values)
        viewer.evaluate("v => loadViewState(v, 'test')", view)
        viewer.check("#wireframe")
        assert viewer.evaluate(CONTRAST, "world/front")["contrast"] == 0
        view["hierarchy"]["hiddenPaths"] = []
        view["appearance"]["placements"] = []
        viewer.evaluate("v => loadViewState(v, 'test')", view)


def test_every_selected_part_is_highlighted(
    watched_page, tmp_path, lazy_scene_standalone
):
    """The comparison page can select several placements at once."""
    page = watched_page.page
    page.set_viewport_size(VIEWPORT)
    host = tmp_path / "host.html"
    host.write_text(
        '<body style="margin:0"><iframe style="border:0;width:1200px;height:700px" '
        f'src="{lazy_scene_standalone.resolve().as_uri()}"></iframe>',
        encoding="utf-8",
    )
    page.goto(host.as_uri())
    page.wait_for_function("frames.length === 1")
    viewer = page.frames[1]
    viewer.click("#viewXYPos")
    viewer.evaluate("dist = 200")
    viewer.uncheck("#coordinateAxes")
    viewer.uncheck("#fillSurfaces")
    paths = ["world/front", "world/hcal_b"]
    page.evaluate(
        "paths => frames[0].postMessage({type: 'gdml-inspector:select-paths', paths}, '*')",
        paths,
    )
    viewer.wait_for_function("selectedObjectId !== null")
    viewer.check("#wireframe")
    for path in paths:
        red, _green, blue = viewer.evaluate(CONTRAST, path)["colour"]
        assert red > blue + 15, path
    red, _green, blue = viewer.evaluate(CONTRAST, "world/ecal_a")["colour"]
    assert red <= blue
