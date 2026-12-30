"""Many translucent surfaces behind each other keep their colour (issue #253): the
sums of order-independent transparency neither overflow nor stop growing, with
32-bit sums and with the rounded half-float sums of browsers that cannot blend
32-bit ones."""

from base64 import b64decode

import pytest

from gdml_inspector import cli
from gdml_inspector._assets import read_asset
from gdml_inspector.geometry import MATERIAL_COLORS

from .browser_helpers import next_frames, set_range
from .test_appearance_browser import select
from .test_screenshot_browser import take

pytestmark = pytest.mark.usefixtures("webgl_renderer")

NO_FLOAT_BLEND = """(() => {
  const original = WebGLRenderingContext.prototype.getExtension;
  WebGLRenderingContext.prototype.getExtension = function (name) {
    return name === 'EXT_float_blend' ? null : original.call(this, name);
  };
})()"""
# A small drawing buffer: software rendering of thousands of layers is slow.
SMALL = "Object.defineProperty(window, 'devicePixelRatio', {get: () => 0.04})"
# The middle of the picture as [[r, g, b], ...].
MIDDLE = """() => {
  (typeof drawFrame === 'function' ? drawFrame : render)();
  const side = 8, data = new Uint8Array(side * side * 4);
  gl.readPixels((canvas.width - side) >> 1, (canvas.height - side) >> 1, side, side, gl.RGBA, gl.UNSIGNED_BYTE, data);
  return Array.from({length: side * side}, (_, i) => [...data.subarray(4 * i, 4 * i + 3)]);
}"""
# A GPU may drop half floats below 2^-14: here both when the estimate is written and
# when it is read.
SMALLEST = "6.104e-5"
DROP_SMALL_VALUES = {
    "return vec4(alpha, 1.0 / 1024.0, 0.0, oitScaledWeight(depth, alpha));": f"""
  vec4 written = vec4(alpha, 1.0 / 1024.0, 0.0, oitScaledWeight(depth, alpha));
  return written * step({SMALLEST}, written);""",
    "vec4 estimate = texture2D(u_oit_estimate, gl_FragCoord.xy / u_oit_size);": f"""
  vec4 estimate = texture2D(u_oit_estimate, gl_FragCoord.xy / u_oit_size);
  estimate *= step({SMALLEST}, estimate);""",
}
SUMS = ["float", "rounded"]
KINDS = ["standalone", "lazy-off", "lazy-always"]


@pytest.fixture
def stack(write_gdml):
    """`count` plates 1 mm apart along z, taking turns through `materials`."""

    def write(count, materials=("G4_Si",)):
        volumes = "".join(
            f'<volume name="plate_{m}"><materialref ref="{m}"/><solidref ref="plate"/></volume>'
            for m in dict.fromkeys(materials)
        )
        placements = "".join(
            f'<physvol name="p{i}"><volumeref ref="plate_{materials[i % len(materials)]}"/>'
            f'<position z="{i - count / 2}" unit="mm"/></physvol>'
            for i in range(count)
        )
        return write_gdml(
            materials='<material name="G4_Fe" Z="26"><D value="7.87" unit="g/cm3"/><atom value="55.85"/></material>',
            solids='<box name="plate" x="1000" y="1000" z="0.3" lunit="mm"/>'
            f'<box name="hall" x="1100" y="1100" z="{count + 100}" lunit="mm"/>',
            structure=f'{volumes}<volume name="world"><materialref ref="Galactic"/>'
            f'<solidref ref="hall"/>{placements}</volume>',
        )

    return write


@pytest.fixture
def show(watched_page, served, tmp_path):
    def open_stack(source, kind="lazy-always", sums="float", small=True, drop=False):
        folder = tmp_path / f"{source.stem}-{kind}"
        folder.mkdir(exist_ok=True)
        lazy = (
            ["--lazy", "--instancing", kind.removeprefix("lazy-")]
            if kind != "standalone"
            else []
        )
        out = folder / "v.html"
        assert cli.main([*lazy, str(source), "--out", str(out)]) == 0
        if drop:
            text = out.read_text(encoding="utf-8")
            for line, replacement in DROP_SMALL_VALUES.items():
                assert text.count(line) == 1
                text = text.replace(line, replacement)
            out.write_text(text, encoding="utf-8")
        page = watched_page.page
        if small:
            page.add_init_script(SMALL)
        if sums == "rounded":
            page.add_init_script(NO_FLOAT_BLEND)
        page.goto(f"{served(folder)}/v.html")
        if kind == "standalone":
            page.wait_for_selector("#hierarchyTree .tree-row")
        else:
            page.wait_for_selector("input[data-layer-key]")
            page.click("#loadAll")
            page.wait_for_function("Object.values(states).every(s => s.loaded)")
        page.uncheck("#coordinateAxes")
        page.uncheck("#shading")
        assert page.evaluate("oit.glsl.includes('#define OIT_ROUNDED')") == (
            sums == "rounded"
        )
        return page

    return open_stack


def middle(page, distance=0.05, opacity=45, projection="perspective"):
    page.select_option("#projection", projection)
    set_range(page, "#opacity", opacity)
    page.evaluate(f"yaw = 0; pitch = 0; dist = radius * {distance}")
    return page.evaluate(MIDDLE)


def mean(pixels):
    return [sum(p[i] for p in pixels) / len(pixels) for i in range(3)]


def grain(pixels):
    centre = mean(pixels)
    return max(
        (sum((p[i] - centre[i]) ** 2 for p in pixels) / len(pixels)) ** 0.5
        for i in range(3)
    )


COLOUR = MATERIAL_COLORS["G4_Si"][:3]


@pytest.mark.parametrize("sums", SUMS)
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("projection", ["perspective", "orthographic"])
def test_many_surfaces_of_one_colour_give_that_colour(
    watched_page, stack, show, kind, sums, projection
):
    page = show(stack(600), kind, sums)
    for distance in (0.02, 0.5, 1.35):
        for opacity in (10, 40, 60, 80, 100):
            seen = middle(page, distance, opacity, projection)
            assert page.evaluate("lastFrameUsedOit")
            where = (distance, opacity, mean(seen), grain(seen))
            assert mean(seen) == pytest.approx(COLOUR, abs=1.5), where
            assert grain(seen) <= (0.5 if sums == "float" else 4), where
    assert watched_page.problems == []


@pytest.mark.parametrize("sums", SUMS)
def test_thousands_of_surfaces_give_their_colour(watched_page, stack, show, sums):
    page = show(stack(5000), sums=sums)
    for projection in ("perspective", "orthographic"):
        for distance in (0.02, 0.4):
            for opacity in (10, 80):
                seen = middle(page, distance, opacity, projection)
                where = (projection, distance, opacity, mean(seen), grain(seen))
                assert mean(seen) == pytest.approx(COLOUR, abs=2.5), where
                assert grain(seen) <= (0.5 if sums == "float" else 8), where
    assert watched_page.problems == []


def expected_average(count, distance_mm, size, order):
    """The weighted mean colour on the axis, summed in double precision, for plates
    whose material at index i (from the far end) is `order(i)`."""
    total, weights = [0.0, 0.0, 0.0], 0.0
    for i in range(count):
        for face in (-0.15, 0.15):
            depth = max(distance_mm - (i - count / 2 + face), 0) / size
            if distance_mm - (i - count / 2 + face) <= 0:
                continue  # behind the camera
            *rgb, alpha = MATERIAL_COLORS[order(i)]
            weight = (alpha / 255) ** 2 * min(
                max(1 / (1e-3 + 0.1 * depth**4), 0.01), 1000
            )
            weights += weight
            total = [t + weight * c for t, c in zip(total, rgb, strict=True)]
    return [t / weights for t in total]


@pytest.mark.parametrize("sums", SUMS)
def test_mixed_colours_give_the_weighted_mean_and_nearer_ones_count_more(
    watched_page, stack, show, sums
):
    """Iron and silicon in turns: the mean of both. Iron only in the front or back
    half: seen from the front, the near half dominates."""
    page = show(stack(800, ("G4_Si", "G4_Fe")), sums=sums)
    radius = page.evaluate("radius")
    seen = middle(page, 0.3)
    turns = expected_average(
        800, 0.3 * radius, radius, lambda i: ("G4_Si", "G4_Fe")[i % 2]
    )
    assert mean(seen) == pytest.approx(turns, abs=2.5)

    halves = ("G4_Si",) * 400 + ("G4_Fe",) * 400
    page = show(stack(800, halves), sums=sums)
    seen = middle(page, 0.3)
    half = expected_average(800, 0.3 * radius, radius, lambda i: halves[i])
    assert mean(seen) == pytest.approx(half, abs=2.5)
    iron, silicon = MATERIAL_COLORS["G4_Fe"][:3], COLOUR
    to_iron = sum(abs(a - b) for a, b in zip(mean(seen), iron, strict=True))
    to_silicon = sum(abs(a - b) for a, b in zip(mean(seen), silicon, strict=True))
    assert to_iron < to_silicon / 2
    assert watched_page.problems == []


SCREEN = """() => {
  (typeof drawFrame === 'function' ? drawFrame : render)();
  const data = new Uint8Array(canvas.width * canvas.height * 4);
  gl.readPixels(0, 0, canvas.width, canvas.height, gl.RGBA, gl.UNSIGNED_BYTE, data);
  let text = '';
  for (let i = 0; i < data.length; i += 4096) text += String.fromCharCode(...data.subarray(i, i + 4096));
  return {size: [canvas.width, canvas.height], data: btoa(text), error: gl.getError()};
}"""


@pytest.mark.parametrize("ratio", [1, 2])
@pytest.mark.parametrize("kind", ["standalone", "lazy-always"])
def test_the_rounded_sums_draw_ordinary_scenes_like_the_32_bit_ones(
    watched_page, lazy_scene_gdml, show, tmp_path, kind, ratio
):
    """With a clipping plane, a selected part and a pixel ratio of 2, on screen and in
    a saved picture with a transparent background."""
    screens, pictures = [], []
    watched_page.page.set_viewport_size({"width": 700, "height": 500})
    watched_page.page.add_init_script(
        f"Object.defineProperty(window, 'devicePixelRatio', {{get: () => {ratio}}})"
    )
    for sums in SUMS:
        page = show(lazy_scene_gdml, kind, sums, small=False)
        page.check("#shading")
        set_range(page, "#opacity", 45)
        page.click("#clipPresetLongitudinal")
        page.evaluate(
            "yaw = 0.6; pitch = 0.4; dist = radius * 1.2;"
            "if (typeof requestRender === 'function') requestRender()"
        )
        next_frames(page)
        plain = page.evaluate(SCREEN)["data"]
        select(page, "world/hcal_b", kind)
        screen = page.evaluate(SCREEN)
        assert screen["error"] == 0 and page.evaluate("lastFrameUsedOit")
        assert screen["size"][0] == page.evaluate("canvas.clientWidth") * ratio
        assert screen["data"] != plain  # the highlight
        screens.append(b64decode(screen["data"]))
        (_, _, channels, rows), _ = take(
            page, tmp_path, width=300, height=200, background="transparent"
        )
        assert channels == 4
        pictures.append([v for row in rows for v in row])
    for one, other in (screens, pictures):
        assert len(one) == len(other)
        assert max(abs(a - b) for a, b in zip(one, other, strict=True)) <= 3
    assert watched_page.problems == []


@pytest.mark.parametrize("sums", SUMS)
def test_the_comparison_draws_many_surfaces_in_their_colour(
    watched_page, served, stack, tmp_path, sums
):
    source = str(stack(600))
    folder = tmp_path / "compare"
    folder.mkdir()
    out = folder / "v.html"
    assert cli.main(["--compare", source, source, "--out", str(out)]) == 0
    page = watched_page.page
    if sums == "rounded":
        page.add_init_script(NO_FLOAT_BLEND)
    page.add_init_script(SMALL)
    page.goto(f"{served(folder)}/v.html")
    for name in ("#paneA", "#paneB"):
        pane = page.wait_for_selector(name).content_frame()
        pane.wait_for_selector("#hierarchyTree .tree-row", state="attached")
        pane.evaluate(
            """() => {
              document.getElementById('coordinateAxes').checked = false;
              document.getElementById('shading').checked = false;
              colorOverride = null; applyAppearance();
              document.getElementById('opacity').value = 60;
              yaw = 0; pitch = 0; dist = radius * 0.05;
            }"""
        )
        assert mean(pane.evaluate(MIDDLE)) == pytest.approx(COLOUR, abs=1.5)
    assert watched_page.problems == []


def test_the_sums_are_read_with_full_precision():
    """Samplers are `lowp` by default, and real GPUs then read the 32-bit sums as half
    floats, which overflow again. Software rendering, as in the other tests here, uses
    full precision anyway, so only the source can show it."""
    assert "uniform highp sampler2D u_accum;" in read_asset("oit.js")


FADE = """opacity => {
  appearance.set({palette: 'backend', materials: [{name: 'G4_Si', opacity}], placements: []}, new Map());
  return applyAppearance();
}"""


@pytest.mark.parametrize("kind", ["standalone", "lazy-always"])
@pytest.mark.parametrize("count", [1, 600, 5000])
def test_faint_surfaces_keep_their_colour_if_the_gpu_drops_small_values(
    watched_page, stack, show, kind, count
):
    source = stack(count)
    pictures = []
    for sums, drop in (("float", False), ("rounded", True)):
        page = show(source, kind, sums, drop=drop)
        pictures.append(
            {
                (material, projection, distance): middle(page, distance, 10, projection)
                for material in (0.12, 0.3, 1)
                for _ in [page.evaluate(FADE, material)]
                for projection in ("perspective", "orthographic")
                for distance in (0.05, 1, 2.5)
            }
        )
        assert page.evaluate("lastFrameUsedOit")
    for view, reference in pictures[0].items():
        seen = pictures[1][view]
        assert mean(seen) == pytest.approx(mean(reference), abs=2.5), view
        if count > 1 and view[2] == 0.05:  # they fill the middle
            assert mean(reference) == pytest.approx(COLOUR, abs=1), view
            assert grain(seen) <= 8, view
    assert watched_page.problems == []


@pytest.mark.parametrize("kind", ["standalone", "lazy-always"])
def test_a_faint_detector_looks_the_same_if_the_gpu_drops_small_values(
    watched_page, example_gdml, show, kind
):
    watched_page.page.set_viewport_size({"width": 700, "height": 500})
    pictures = []
    for sums, drop in (("float", False), ("rounded", True)):
        page = show(example_gdml, kind, sums, small=False, drop=drop)
        for distance in (0.05, 1.35, 2.5):
            set_range(page, "#opacity", 10)
            page.evaluate(f"yaw = 0.6; pitch = 0.4; dist = radius * {distance}")
            pictures.append(b64decode(page.evaluate(SCREEN)["data"]))
    for one, other in zip(pictures[:3], pictures[3:], strict=True):
        assert len(set(one)) > 20  # something is drawn
        assert max(abs(a - b) for a, b in zip(one, other, strict=True)) <= 2
    assert watched_page.problems == []
