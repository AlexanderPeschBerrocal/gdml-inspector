"""Printing a page, or saving it as PDF, shows the 3D view (#260)."""

import re
import zlib

import pytest

from gdml_inspector import cli

from .browser_helpers import VIEWPORT, next_frames

pytestmark = pytest.mark.usefixtures("webgl_renderer")

# A4 without margins, in CSS pixels.
PAPER = {"width": 794, "height": 1123}
READY = {
    "standalone": "#hierarchyTree .tree-row",
    "lazy": "input[data-layer-key]",
    "compare": "#hierarchyTree .tree-row",
}
# What must be the same after printing.
STATE = """() => JSON.stringify([
  document.querySelector('main').style.cssText, document.querySelector('main').innerHTML, cameraState(), selectedPath,
  canvas.width, canvas.height, canvas.clientWidth, canvas.clientHeight])"""
# The share of the view's width and height at which each label and the scale bar are.
PLACES = """() => {
  const view = canvas.getBoundingClientRect();
  const places = [...document.querySelectorAll('.axis-label')].filter(e => e.style.display === 'block').map(e => {
    const box = e.getBoundingClientRect();
    return [(box.x + box.width / 2 - view.x) / view.width, (box.y + box.height / 2 - view.y) / view.height];
  });
  return [view.width / view.height,
    parseFloat(getComputedStyle(document.getElementById('scaleBarLine')).width) / view.width, ...places.flat()];
}"""


@pytest.fixture(scope="module")
def pages(tmp_path_factory, lazy_scene_gdml):
    folder = tmp_path_factory.mktemp("printing")
    gdml = str(lazy_scene_gdml)
    for mode, argv in {
        "standalone": [gdml],
        "lazy": ["--lazy", "--default-load", "all", gdml],
        "compare": ["--compare", gdml, gdml],
    }.items():
        assert cli.main([*argv, "--out", str(folder / f"{mode}.html")]) == 0
    return folder


def open_mode(page, served, pages, mode):
    """The frames with a 3D view."""
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{served(pages / f'{mode}.html')}/{mode}.html")
    frames = [page]
    if mode == "compare":
        frames = [
            page.wait_for_selector(p).content_frame() for p in ("#paneA", "#paneB")
        ]
    for frame in frames:
        frame.wait_for_selector(READY[mode], state="attached")
        if mode == "lazy":
            frame.wait_for_function("Object.values(states).every(s => s.loaded)")
        frame.evaluate("document.getElementById('etaLines').click()")
    next_frames(page, 4)
    return frames


def printed_pictures(page, **options):
    """(width, height, RGB bytes) of each picture in the PDF of the page, without the
    small ones. Chromium stores a canvas as a deflated image."""
    pdf = page.pdf(format="A4", **options)
    pictures = []
    for match in re.finditer(
        rb"<<([^<>]*/Subtype\s*/Image[^<>]*)>>\s*stream\r?\n", pdf
    ):
        header = match[1]
        size = [
            int(re.search(rb"/%s (\d+)" % key, header)[1])
            for key in (b"Width", b"Height")
        ]
        if min(size) < 200:  # label shadows
            continue
        assert b"/FlateDecode" in header and b"/DeviceGray" not in header
        data = zlib.decompressobj().decompress(pdf[match.end() :])
        assert len(data) == size[0] * size[1] * 3
        pictures.append((*size, data))
    return pictures


def screen_picture(frame):
    """(width, height, RGB bytes) of the 3D view, drawn again."""
    width, height, data = frame.evaluate(
        """() => {
          render();
          const copy = document.createElement('canvas');
          copy.width = canvas.width; copy.height = canvas.height;
          const context = copy.getContext('2d');
          context.drawImage(canvas, 0, 0);
          return [copy.width, copy.height, [...context.getImageData(0, 0, copy.width, copy.height).data]];
        }"""
    )
    del data[3::4]
    return width, height, bytes(data)


def assert_same_picture(printed, screen):
    assert printed[:2] == screen[:2]
    assert len(set(zip(*[iter(screen[2])] * 3, strict=True))) > 20  # not one colour
    assert max(abs(a - b) for a, b in zip(printed[2], screen[2], strict=True)) <= 2


@pytest.mark.parametrize("dark", [False, True], ids=["light", "dark"])
@pytest.mark.parametrize("mode", ["standalone", "lazy"])
def test_the_printed_page_shows_the_3d_view(page, served, pages, mode, dark):
    (frame,) = open_mode(page, served, pages, mode)
    frame.evaluate(
        """dark => {
          const box = document.getElementById('darkMode');
          if (box.checked !== dark) box.click();
          yaw = 0.3;
        }""",
        dark,
    )
    screen = screen_picture(frame)
    # Without backgrounds, as browsers print by default, and with them.
    for background in (False, True):
        (printed,) = printed_pictures(page, print_background=background)
        assert_same_picture(printed, screen)


def test_both_panes_of_a_comparison_are_printed(page, served, pages):
    frames = open_mode(page, served, pages, "compare")
    printed = printed_pictures(page)
    assert len(printed) == 2
    for picture, frame in zip(printed, frames, strict=True):
        assert_same_picture(picture, screen_picture(frame))


@pytest.mark.parametrize("window", [VIEWPORT, {"width": 420, "height": 900}])
@pytest.mark.parametrize("panel", [True, False], ids=["panel", "no-panel"])
@pytest.mark.parametrize("mode", ["standalone", "lazy"])
def test_labels_and_scale_bar_fit_the_printed_view(
    page, served, pages, mode, panel, window
):
    (frame,) = open_mode(page, served, pages, mode)
    page.set_viewport_size(window)
    if not panel:
        frame.evaluate("document.getElementById('togglePanel').click()")
    next_frames(page, 4)
    on_screen = frame.evaluate(PLACES)
    assert len(on_screen) > 2 + 2 * 3  # axis and eta labels
    # The size on paper, without the frame that a window of this size would draw.
    frame.evaluate("window.requestAnimationFrame = () => 0")
    frame.evaluate("dispatchEvent(new Event('beforeprint'))")
    page.set_viewport_size(PAPER)
    assert frame.evaluate(PLACES) == pytest.approx(on_screen, abs=0.01)
    bottom = frame.evaluate("canvas.getBoundingClientRect().bottom")
    assert bottom <= PAPER["height"] + 1


@pytest.mark.parametrize("mode", ["standalone", "lazy", "compare"])
def test_the_page_is_unchanged_after_printing(page, served, pages, mode):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    frames = open_mode(page, served, pages, mode)
    before = [frame.evaluate(STATE) for frame in frames]
    pictures = len(printed_pictures(page))
    assert pictures == len(frames)
    # Printing again, and a browser that reports the start twice.
    frames[0].evaluate("dispatchEvent(new Event('beforeprint'))")
    assert len(printed_pictures(page)) == pictures
    next_frames(page, 4)
    assert [frame.evaluate(STATE) for frame in frames] == before
    for frame in frames:
        frame.evaluate(
            "() => { window.draws = 0; const clear = gl.clear.bind(gl);"
            " gl.clear = mask => { window.draws++; clear(mask); }; }"
        )
    next_frames(page, 10)
    assert [frame.evaluate("window.draws") for frame in frames] == [0] * len(frames)
    assert errors == []


@pytest.mark.parametrize("mode", ["standalone", "lazy"])
def test_printing_after_a_lost_context_shows_the_message(page, served, pages, mode):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    (frame,) = open_mode(page, served, pages, mode)
    frame.evaluate("gl.getExtension('WEBGL_lose_context').loseContext()")
    frame.wait_for_selector("#webglMessage")
    page.pdf()
    assert frame.evaluate("document.querySelectorAll('main canvas').length") == 1
    assert frame.is_visible("#webglMessage")
    assert errors == []


@pytest.mark.parametrize("mode", ["standalone", "lazy"])
def test_the_scale_bar_in_a_browser_without_container_units(page, served, pages, mode):
    (frame,) = open_mode(page, served, pages, mode)
    width = "getComputedStyle(document.getElementById('scaleBarLine')).width"
    expected = frame.evaluate(f"parseFloat({width})")
    # Such a browser ignores the value and keeps the one before.
    frame.evaluate(
        """() => {
          const line = document.getElementById('scaleBarLine'), style = {
            set width(value) { if (!value.endsWith('cqw')) line.setAttribute('style', `width: ${value}`); } };
          Object.defineProperty(line, 'style', {value: style});
          line.setAttribute('style', '');
          updateScaleBar();
        }"""
    )
    assert expected > 20
    assert frame.evaluate(f"parseFloat({width})") == pytest.approx(expected, abs=0.1)
