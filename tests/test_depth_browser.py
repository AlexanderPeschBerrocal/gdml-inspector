"""Depth order of small parts far from the origin, and offscreen depth precision."""

import pytest

from gdml_inspector import cli

from .browser_helpers import VIEWPORT, next_frames, set_range

pytestmark = pytest.mark.usefixtures("webgl_renderer")

# Materials on a grid of canvas points: as drawn (nearest colour) and as picked.
DRAWN = """() => {
  if (typeof drawFrame === 'function') drawFrame(); else render();
  const points = [], data = new Uint8Array(canvas.width * canvas.height * 4);
  gl.readPixels(0, 0, canvas.width, canvas.height, gl.RGBA, gl.UNSIGNED_BYTE, data);
  for (let y = 4; y < canvas.height; y += 8) for (let x = 4; x < canvas.width; x += 8)
    points.push([...data.slice((y * canvas.width + x) * 4, (y * canvas.width + x) * 4 + 3)].join());
  return points;
}"""
PICKED = """() => {
  const points = [];
  for (let y = 4; y < canvas.height; y += 40) for (let x = 4; x < canvas.width; x += 40)
    points.push(pickAt(x, y));
  return points;
}"""

TUBES = """
<volume name="rod"><materialref ref="G4_Si"/><solidref ref="rod"/></volume>
<volume name="shell"><materialref ref="G4_Fe"/><solidref ref="shell"/></volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="rod"><volumeref ref="rod"/>
    <position x="{at[0]}" y="{at[1]}" z="{at[2]}" unit="mm"/></physvol>
  <physvol name="shell"><volumeref ref="shell"/>
    <position x="{at[0]}" y="{at[1]}" z="{at[2]}" unit="mm"/></physvol>
</volume>"""
TUBE_SOLIDS = """
<tube name="rod" rmax="0.2" z="0.5" deltaphi="360" aunit="deg" lunit="mm"/>
<tube name="shell" rmin="0.21" rmax="0.25" z="0.4" deltaphi="360" aunit="deg" lunit="mm"/>"""


def open_page(watched_page, served, source, directory, kind):
    directory.mkdir()
    out = directory / "v.html"
    options = {
        "standalone": [],
        "baked": ["--lazy", "--default-load", "all", "--instancing", "off"],
        "instanced": ["--lazy", "--default-load", "all"],
    }[kind]
    assert cli.main([*options, str(source), "--out", str(out)]) == 0
    page = watched_page.page
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{served(directory)}/v.html")
    if kind != "standalone":
        page.wait_for_function("Object.values(states).every(s => s.loaded)")
    page.select_option("#presentationPreset", "opaque")
    page.uncheck("#shading")
    page.uncheck("#coordinateAxes")
    next_frames(page)
    return page


def differing(a, b):
    assert len(a) == len(b)
    return sum(x != y for x, y in zip(a, b, strict=True)) / len(a)


@pytest.mark.parametrize("projection", ["perspective", "orthographic"])
@pytest.mark.parametrize("kind", ["standalone", "baked", "instanced"])
def test_small_parts_look_the_same_far_from_the_origin(
    watched_page, served, tmp_path, write_gdml, kind, projection
):
    seen = []
    for name, at in (("near", (0, 0, 0)), ("far", (7000, 7000, 10000))):
        source = write_gdml(solids=TUBE_SOLIDS, structure=TUBES.format(at=at))
        page = open_page(watched_page, served, source, tmp_path / name, kind)
        page.select_option("#projection", projection)
        next_frames(page)
        seen.append((page.evaluate(DRAWN), page.evaluate(PICKED)))
    (drawn, picked), (far_drawn, far_picked) = seen
    assert len(set(drawn)) >= 3 and len(set(picked)) == 3  # both parts, background
    # Rounded positions (1 um here) move outlines by a few pixels.
    assert differing(drawn, far_drawn) < 0.008
    assert differing(picked, far_picked) < 0.008
    watched_page.assert_clean()


@pytest.mark.parametrize("kind", ["standalone", "instanced"])
def test_offscreen_depth_buffers_have_at_least_24_bits(
    watched_page, served, tmp_path, write_gdml, kind
):
    """16 bits cannot tell surfaces some centimetres apart in a detector-size
    scene. Software renderers may hide that, so the buffers are checked."""
    source = write_gdml(solids=TUBE_SOLIDS, structure=TUBES.format(at=(0, 0, 0)))
    page = open_page(watched_page, served, source, tmp_path / "page", kind)
    page.evaluate(
        """() => {
          window.depthBits = [];
          const storage = gl.renderbufferStorage.bind(gl);
          gl.renderbufferStorage = (...args) => {
            storage(...args);
            depthBits.push(gl.getRenderbufferParameter(gl.RENDERBUFFER, gl.RENDERBUFFER_DEPTH_SIZE));
          };
        }"""
    )
    page.check("#oit")
    set_range(page, "#opacity", 50)
    # A new canvas size makes both users of a depth buffer allocate it again.
    page.set_viewport_size({"width": 900, "height": 600})
    next_frames(page)
    page.evaluate(DRAWN)
    assert page.evaluate("lastFrameUsedOit")
    transparency = page.evaluate("depthBits.splice(0)")
    page.evaluate("pickAt(10, 10)")
    selection = page.evaluate("depthBits")
    assert transparency and selection
    assert min(transparency + selection) >= 24
    watched_page.assert_clean()
