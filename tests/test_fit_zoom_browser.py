"""Fitting, zoom limits, near and far cut-off, and the first drag after an axis
view (#203), judged by what is drawn."""

import json
import math

import pytest

from gdml_inspector import cli, compare

from .browser_helpers import VIEWPORT, next_frames
from .png import pixel, read_png
from .test_camera_browser import VIEWS, Viewer
from .test_depth_browser import PICKED

pytestmark = pytest.mark.usefixtures("webgl_renderer")

PROJECTIONS = ["perspective", "orthographic"]

# What differs from the background: how many pixels, their extent (left, bottom,
# right, top) and the number of pixels of each colour.
DRAWN = """() => {
  if (typeof drawFrame === 'function') drawFrame(); else render();
  const w = canvas.width, h = canvas.height, data = new Uint8Array(w * h * 4);
  gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, data);
  const empty = presentation.colors(null).background.map(v => v * 255);
  const out = {w, h, count: 0, box: [w, h, -1, -1], colours: {}};
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    const i = (y * w + x) * 4;
    if ([0, 1, 2].every(k => Math.abs(data[i + k] - empty[k]) < 1.5)) continue;
    out.count++;
    out.box = [Math.min(out.box[0], x), Math.min(out.box[1], y), Math.max(out.box[2], x), Math.max(out.box[3], y)];
    const colour = [...data.slice(i, i + 3)].join();
    out.colours[colour] = (out.colours[colour] || 0) + 1;
  }
  return out;
}"""
CENTRE = "() => pickAt(Math.floor(canvas.width / 2), Math.floor(canvas.height / 2))"


def main_colour(drawn):
    """The colour of the only part drawn; edges may be blended with the background."""
    colour, count = max(drawn["colours"].items(), key=lambda c: c[1])
    left, bottom, right, top = drawn["box"]
    outline = 2 * (right - left + top - bottom)
    assert drawn["count"] - count < 1.2 * outline, drawn["colours"]
    return colour


def assert_whole(drawn):
    left, bottom, right, top = drawn["box"]
    assert drawn["count"] > 0
    assert left > 0 and bottom > 0, drawn["box"]
    assert right < drawn["w"] - 1 and top < drawn["h"] - 1, drawn["box"]


def placed(name, solid, material, z=0, x=0):
    volume = (
        f'<volume name="{name}"><materialref ref="{material}"/>'
        f'<solidref ref="{solid}"/></volume>'
    )
    placement = (
        f'<physvol name="{name}"><volumeref ref="{name}"/>'
        f'<position x="{x}" y="0" z="{z}" unit="mm"/></physvol>'
    )
    return volume, placement


def scene(write_gdml, solids, *parts):
    volumes, placements = zip(*parts, strict=True)
    return write_gdml(
        solids="".join(
            f'<box name="{name}" x="{x}" y="{y}" z="{z}" lunit="mm"/>'
            for name, (x, y, z) in solids.items()
        ),
        structure=f"""{"".join(volumes)}
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  {"".join(placements)}</volume>""",
    )


def open_view(watched_page, served, directory, kind, source, size=VIEWPORT):
    directory.mkdir()
    options = ["--lazy", "--default-load", "all"] if kind == "lazy" else []
    assert cli.main([*options, str(source), "--out", str(directory / "v.html")]) == 0
    page = watched_page.page
    page.set_viewport_size(size)
    page.goto(f"{served(directory)}/v.html")
    if kind == "lazy":
        page.wait_for_function("Object.values(states).every(s => s.loaded)")
    page.select_option("#presentationPreset", "opaque")
    page.uncheck("#shading")
    page.uncheck("#coordinateAxes")
    next_frames(page)
    return page


def set_view(page, statement):
    page.evaluate(
        f"{statement}; if (typeof requestRender === 'function') requestRender()"
    )
    next_frames(page)


def wheel(page, delta, times=1):
    box = page.query_selector("canvas").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    for _ in range(times):
        page.mouse.wheel(0, delta)
    next_frames(page, 3)


@pytest.fixture(params=["standalone", "lazy"])
def kind(request):
    return request.param


@pytest.fixture
def viewer(kind, watched_page, served, lazy_scene_dir, lazy_scene_standalone):
    v = Viewer(kind, watched_page, served, lazy_scene_dir, lazy_scene_standalone)
    yield v
    watched_page.assert_clean()


# A long bar beside a plate: neither is at the middle of the scene.
BAR = {"bar": (200, 200, 3000), "plate": (900, 900, 20)}


@pytest.fixture
def bar_page(watched_page, served, tmp_path, write_gdml, kind):
    source = scene(
        write_gdml,
        BAR,
        placed("bar", "bar", "G4_Si", x=700),
        placed("plate", "plate", "G4_Fe", z=-900),
    )
    yield open_view(watched_page, served, tmp_path / "bar", kind, source)
    watched_page.assert_clean()


@pytest.mark.parametrize("projection", PROJECTIONS)
def test_fitting_shows_everything_in_every_window_shape(bar_page, projection):
    page = bar_page
    page.select_option("#projection", projection)
    in_flight = "typeof fitInFlight === 'undefined' || fitInFlight === 0"
    # The side panel takes about 350 px of the width.
    for width, height in ((420, 800), (700, 900), (1280, 800), (1900, 420)):
        page.set_viewport_size({"width": width, "height": height})
        for yaw, pitch in ((0, 0), (1.5, 0), (-0.65, 0.45), (2.2, -1.2), (0.8, 1.5)):
            set_view(page, f"yaw = {yaw}; pitch = {pitch}")
            page.evaluate("document.getElementById('fitAll').click()")
            page.wait_for_function(in_flight)
            next_frames(page)
            drawn = page.evaluate(DRAWN)
            assert_whole(drawn)
            if yaw == 1.5:  # the bar from its side: it uses most of the picture
                used = drawn["box"][2] - drawn["box"][0]
                assert used > 0.6 * min(drawn["w"], drawn["h"])


@pytest.mark.parametrize("button", ["reset", "viewXZPos", "viewYZNeg"])
def test_the_start_and_axis_views_show_everything_in_a_narrow_window(
    watched_page, served, tmp_path, write_gdml, kind, button
):
    source = scene(write_gdml, BAR, placed("bar", "bar", "G4_Si"))
    page = open_view(
        watched_page,
        served,
        tmp_path / "bar",
        kind,
        source,
        {"width": 420, "height": 800},
    )
    assert_whole(page.evaluate(DRAWN))
    if button == "reset" and kind == "lazy":
        button = "resetView"
    page.evaluate(f"document.getElementById('{button}').click()")
    next_frames(page)
    assert_whole(page.evaluate(DRAWN))


def test_focus_and_fit_selection_show_the_whole_part_in_a_narrow_window(viewer):
    viewer.page.click("#viewXYPos")
    viewer.click_object("world/front")
    viewer.page.set_viewport_size({"width": 420, "height": 800})
    viewer.page.evaluate("document.getElementById('fitSelection').click()")
    viewer.wait_idle()
    next_frames(viewer.page)
    box = viewer.page.evaluate("canvas.getBoundingClientRect().toJSON()")
    points = [
        viewer.project([x, y, z])
        for x in (-10, 10)
        for y in (-10, 10)
        for z in (97, 103)
    ]
    assert all(box["left"] < x < box["right"] for x, _ in points)
    assert all(box["top"] < y < box["bottom"] for _, y in points)
    # 1.6 diagonals away, a 20 mm side takes more than a third of the width.
    width = max(x for x, _ in points) - min(x for x, _ in points)
    assert width > box["width"] / 3


@pytest.mark.parametrize("size", [(300, 900), (900, 300)])
def test_a_screenshot_of_another_shape_shows_everything(bar_page, tmp_path, size):
    page = bar_page
    set_view(page, "yaw = 1.5; pitch = 0.2")
    page.click("#fitAll")
    next_frames(page)
    page.fill("#shotWidth", str(size[0]))
    page.fill("#shotHeight", str(size[1]))
    page.select_option("#shotBackground", "white")
    for box in ("#shotScale", "#shotAxes", "#shotCaption", "#shotLegend"):
        page.uncheck(box)
    with page.expect_download() as download:
        page.click("#shotSave")
    download.value.save_as(tmp_path / "shot.png")
    width, height, channels, rows = read_png((tmp_path / "shot.png").read_bytes())
    assert (width, height) == size

    def blank(points):
        return all(min(pixel(rows, channels, x, y)[:3]) > 250 for x, y in points)

    assert blank((x, y) for x in (0, width - 1) for y in range(height))
    assert blank((x, y) for y in (0, height - 1) for x in range(width))
    assert not blank((x, height // 2) for x in range(width))


def test_the_scale_bar_is_right_in_a_narrow_window(viewer):
    viewer.page.set_viewport_size({"width": 560, "height": 800})
    viewer.page.evaluate("document.getElementById('viewXYPos').click()")
    next_frames(viewer.page)
    x, y, z = viewer.page.evaluate("cameraTarget(cameraState())")
    pixels = viewer.project([x + 10, y, z])[0] - viewer.project([x, y, z])[0]
    length, unit = viewer.page.inner_text("#scaleBarLabel").split()[:2]
    millimetres = float(length) * {"mm": 1, "m": 1000}[unit]
    shown = viewer.page.eval_on_selector(
        "#scaleBarLine", "e => parseFloat(getComputedStyle(e).width)"
    )
    assert shown == pytest.approx(millimetres * pixels / 10, abs=0.5)


@pytest.mark.parametrize("projection", PROJECTIONS)
def test_zooming_out_to_the_limit_keeps_the_detector_visible(bar_page, projection):
    page = bar_page
    page.select_option("#projection", projection)
    seen = [page.evaluate(DRAWN)["count"]]
    for _ in range(9):
        wheel(page, 500)
        seen.append(page.evaluate(DRAWN)["count"])
    assert page.evaluate("dist / radius") == pytest.approx(50)
    assert all(a >= b > 0 for a, b in zip(seen, seen[1:], strict=False)), seen


@pytest.mark.parametrize("projection", PROJECTIONS)
def test_zooming_in_keeps_the_nearest_part_in_front(
    watched_page, served, tmp_path, write_gdml, kind, projection
):
    """Three plates behind each other, the target between them. In perspective
    the camera really passes the first one; an orthographic view never does."""
    source = scene(
        write_gdml,
        {"plate": (400, 400, 20)},
        placed("front", "plate", "G4_Si", z=500),
        placed("middle", "plate", "G4_Fe", z=-100),
        placed("back", "plate", "G4_Cu", z=-500),
    )
    page = open_view(watched_page, served, tmp_path / "plates", kind, source)
    page.click("#viewXYPos")
    page.select_option("#projection", projection)
    next_frames(page)
    front = page.evaluate(CENTRE)
    colour = main_colour(page.evaluate(DRAWN))
    for _ in range(14):
        wheel(page, -400)
        eye = page.evaluate("cameraEye(cameraState())[2]")
        if projection == "orthographic" or eye > 510:
            assert page.evaluate(CENTRE) == front, eye
            assert main_colour(page.evaluate(DRAWN)) == colour, eye
    assert page.evaluate("dist / radius") == pytest.approx(0.01)
    assert page.evaluate("cameraEye(cameraState())[2]") < 490
    watched_page.assert_clean()


@pytest.mark.parametrize("projection", PROJECTIONS)
def test_thin_layers_do_not_show_through_each_other(
    watched_page, served, tmp_path, write_gdml, kind, projection
):
    """Layers 0.3 mm thick and 0.3 mm apart in a scene of 12 m, seen from close by
    up to the start view."""
    source = scene(
        write_gdml,
        {"layer": (2000, 2000, 0.3), "below": (1900, 1900, 0.3), "end": (9, 9, 9)},
        placed("top", "layer", "G4_Si"),
        placed("below", "below", "G4_Fe", z=-0.6),
        placed("far_end", "end", "G4_Si", z=-6000),
        placed("near_end", "end", "G4_Si", z=6000, x=3000),
    )
    page = open_view(watched_page, served, tmp_path / "layers", kind, source)
    page.select_option("#projection", projection)
    seen = set()
    for distance in (0.02, 0.05, 0.1, 0.2, 0.5, 1.35):
        set_view(
            page,
            f"viewCenter = [0, 0, 0]; yaw = 0.3; pitch = 0.2; dist = radius * {distance}",
        )
        seen.add(main_colour(page.evaluate(DRAWN)))
        assert set(page.evaluate(PICKED)) <= {-1, 0}, distance
    assert len(seen) == 1
    watched_page.assert_clean()


def test_the_drawing_range_holds_everything_the_camera_can_see(bar_page):
    """Random views: whatever is in the picture and beyond the cut-off right at the
    eye lies between near and far, and near is no smaller than it must be."""
    wrong = bar_page.evaluate(
        """() => {
          let seed = 1; const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
          const wrong = [];
          for (let n = 0; n < 4000; n++) {
            const aspect = Math.exp(3 * random() - 1.5);
            const camera = {yaw: 6.3 * random(), pitch: 3.1 * random() - 1.55, dist: radius * Math.exp(9 * random() - 4.6),
              panX: 0, panY: 0, panZ: 0, up: [0, 1, 0], projection: n % 2 ? 'perspective' : 'orthographic',
              viewCenter: [0, 1, 2].map(i => bbox[i] + (bbox[i + 3] - bbox[i]) * random())};
            const [near, far] = cameraRange(camera, aspect, bbox);
            const eye = cameraEye(camera), perspective = n % 2 === 1;
            const outside = [0, 1, 2].some(i => eye[i] < bbox[i] - radius / 400 || eye[i] > bbox[i + 3] + radius / 400);
            const m = cameraMatrix(camera, aspect, near, far);
            if (!(far > near) || (perspective && !(near > 0))) wrong.push(['range', near, far]);
            for (let k = 0; k < 30; k++) {
              const p = [0, 1, 2].map(i => bbox[i] + (bbox[i + 3] - bbox[i]) * (k < 8 ? k >> i & 1 : random()));
              const [x, y, z, w] = [0, 1, 2, 3].map(r => m[r] * p[0] + m[r + 4] * p[1] + m[r + 8] * p[2] + m[r + 12]);
              if (w <= 0 || Math.abs(x) > w || Math.abs(y) > w) continue; // not in the picture
              if (perspective && !outside) continue; // inside the geometry
              if (Math.abs(z) > w) wrong.push([camera, aspect, near, far, p, z / w]);
            }
          }
          return wrong.slice(0, 5);
        }"""
    )
    assert wrong == []


def test_translucent_colours_do_not_depend_on_the_zoom_in_an_orthographic_view(
    watched_page, served, tmp_path, write_gdml, kind
):
    source = scene(
        write_gdml,
        {"plate": (400, 400, 20)},
        placed("front", "plate", "G4_Si", z=500),
        placed("back", "plate", "G4_Fe", z=-500),
    )
    page = open_view(watched_page, served, tmp_path / "plates", kind, source)
    page.click("#viewXYPos")
    page.select_option("#projection", "orthographic")
    page.select_option("#presentationPreset", "translucent")
    seen = []
    for distance in (1.35, 0.3, 0.01, 20):
        set_view(page, f"dist = radius * {distance}")
        colours = page.evaluate(DRAWN)["colours"]
        assert page.evaluate("lastFrameUsedOit")
        seen.append([int(v) for v in max(colours, key=colours.get).split(",")])
    for colour in seen[1:]:
        assert colour == pytest.approx(seen[0], abs=2), seen


@pytest.mark.parametrize("button", ["#coordinateAxes", "#etaLines"])
def test_axes_and_eta_lines_are_drawn_far_away_from_the_geometry(
    watched_page, served, tmp_path, write_gdml, kind, button
):
    source = scene(
        write_gdml, {"cube": (100, 100, 100)}, placed("cube", "cube", "G4_Si", x=3000)
    )
    page = open_view(watched_page, served, tmp_path / "cube", kind, source)
    # From the side, the origin of the world is far behind the cube.
    set_view(page, "yaw = 1.5; pitch = 0.1; dist = radius * 8")
    before = page.evaluate(DRAWN)
    page.check(button)
    next_frames(page)
    assert page.evaluate(DRAWN)["count"] > before["count"] + 20


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("move", [(1, 0), (0, 1), (0, -1)])
def test_the_first_drag_after_an_axis_view_continues_it(viewer, view, move):
    viewer.page.click(f"#{view}")
    next_frames(viewer.page)
    box = viewer.page.evaluate("canvas.getBoundingClientRect().toJSON()")
    x, y = box["left"] + 300, box["top"] + 300
    centre = viewer.page.evaluate("center")

    def ends():
        ox, oy = viewer.project(centre)
        result = []
        for i in range(3):
            point = [v + 60 * (i == k) for k, v in enumerate(centre)]
            px, py = viewer.project(point)
            result += [px - ox, py - oy]
        return result

    start = ends()
    assert any(abs(v) > 30 for v in start)
    mouse = viewer.page.mouse
    mouse.move(x, y)
    mouse.down()
    last = start
    for step in range(1, 61):
        mouse.move(x + move[0] * step, y + move[1] * step)
        now = ends()
        # 1 px turns by 0.006 rad: 60 mm move by about 0.4 mm.
        assert now == pytest.approx(last, abs=4), step
        last = now
    mouse.up()
    assert math.dist(start, last) > 10  # and it does turn


def test_a_drag_around_another_axis_keeps_it_vertical_and_can_be_undone(viewer):
    viewer.page.click("#viewYZPos")
    start = viewer.page.evaluate("cameraEye(cameraState())")
    centre = viewer.page.evaluate("center")
    above = [centre[0], centre[1], centre[2] + 40]
    turn = "(dx, dy) => { ({yaw, pitch, up: cameraUp} = orbitedCamera(cameraState(), dx, dy)); }"
    for dx, dy in ((130, 0), (0, 90), (-400, 0), (0, -30)):
        viewer.page.evaluate(f"([dx, dy]) => ({turn})(dx, dy)", [dx, dy])
        a, b = viewer.project(centre), viewer.project(above)
        assert abs(a[0] - b[0]) < 0.1 and b[1] < a[1]
    for dx, dy in ((0, -60), (270, 0)):
        viewer.page.evaluate(f"([dx, dy]) => ({turn})(dx, dy)", [dx, dy])
    assert viewer.page.evaluate("cameraEye(cameraState())") == pytest.approx(
        start, abs=1e-6
    )
    # Not past the pole.
    viewer.page.evaluate(f"([dx, dy]) => ({turn})(dx, dy)", [0, 9000])
    a, b = viewer.project(centre), viewer.project(above)
    assert b[1] < a[1]


@pytest.fixture
def compare_far(page, tmp_path, write_gdml):
    """B is A with one more part, 100 times further away than A is large."""
    solids = {"cube": (100, 100, 100)}
    near = [placed("left", "cube", "G4_Si"), placed("right", "cube", "G4_Fe", x=300)]
    a = scene(write_gdml, solids, *near)
    b = scene(write_gdml, solids, *near, placed("far", "cube", "G4_Si", x=30000))
    output = tmp_path / "compare.html"
    assert compare.main([str(a), str(b), "--out", str(output)]) == 0
    page.set_viewport_size({"width": 1400, "height": 900})
    page.goto(output.resolve().as_uri())
    page.wait_for_function("latest.a !== null && latest.b !== null")
    for key in "ab":
        frame(page, key).evaluate(
            "document.getElementById('coordinateAxes').checked = false"
        )
    settle(page)
    return page


def frame(page, key):
    return page.query_selector(f"#pane{key.upper()}").content_frame()


def settle(page):
    for key in "ab":
        next_frames(frame(page, key), 3)
    next_frames(page, 2)


def cameras(page):
    return [
        json.loads(frame(page, key).evaluate("JSON.stringify(cameraState())"))
        for key in "ab"
    ]


@pytest.mark.parametrize("projection", PROJECTIONS)
def test_linked_views_stay_visible_when_one_scene_is_much_larger(
    compare_far, projection
):
    page = compare_far
    for key in "ab":
        frame(page, key).evaluate(
            """value => { const e = document.getElementById('projection');
              e.value = value; e.dispatchEvent(new Event('change')); }""",
            projection,
        )
    settle(page)
    for key in "ba":
        frame(page, key).evaluate("document.getElementById('fitAll').click()")
        settle(page)
        a, b = cameras(page)
        assert a == b
        assert_whole(frame(page, key).evaluate(DRAWN))
        for other in "ab":
            assert frame(page, other).evaluate(DRAWN)["count"] > 0, (key, other)


def test_zooming_in_the_smaller_linked_scene_does_not_jump(compare_far):
    page = compare_far
    frame(page, "b").evaluate("document.getElementById('fitAll').click()")
    settle(page)
    for delta, factor in ((-100, math.exp(-0.1)), (-100, math.exp(-0.1)), (100, 1)):
        before = cameras(page)[1]["dist"]
        box = frame(page, "a").query_selector("canvas").bounding_box()
        page.mouse.move(box["x"] + 200, box["y"] + 200)
        page.mouse.wheel(0, delta)
        settle(page)
        a, b = cameras(page)
        assert a == b
        assert b["dist"] == pytest.approx(before * factor)


def test_the_compare_page_shows_the_whole_example_side_by_side(
    page, tmp_path, example_gdml
):
    output = tmp_path / "compare.html"
    assert compare.main([str(example_gdml)] * 2 + ["--out", str(output)]) == 0
    page.set_viewport_size({"width": 1400, "height": 900})
    page.goto(output.resolve().as_uri())
    page.wait_for_function("latest.a !== null && latest.b !== null")
    for key in "ab":
        frame(page, key).evaluate(
            "document.getElementById('coordinateAxes').checked = false"
        )
    frame(page, "a").evaluate("document.getElementById('fitAll').click()")
    settle(page)
    for key in "ab":
        assert_whole(frame(page, key).evaluate(DRAWN))
