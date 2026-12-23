"""What a viewer shows when WebGL is missing or the browser drops it."""

import json

import pytest

from gdml_inspector import cli

from .browser_helpers import VIEWPORT, next_frames

pytestmark = pytest.mark.usefixtures("webgl_renderer")

NO_WEBGL = """
const original = HTMLCanvasElement.prototype.getContext;
HTMLCanvasElement.prototype.getContext = function(type, ...rest) {
  return type.startsWith('webgl') ? null : original.call(this, type, ...rest);
};
"""
LOSE = "gl.getExtension('WEBGL_lose_context').loseContext()"
READY = {
    "standalone": "#hierarchyTree .tree-row",
    "lazy": "input[data-layer-key]",
    "compare": "#hierarchyTree .tree-row",
}


@pytest.fixture(scope="module")
def pages(tmp_path_factory, lazy_scene_gdml):
    folder = tmp_path_factory.mktemp("webgl")
    gdml = str(lazy_scene_gdml)
    for mode, argv in {
        "standalone": [gdml],
        "lazy": ["--lazy", gdml],
        "compare": ["--compare", gdml, gdml],
    }.items():
        assert cli.main([*argv, "--out", str(folder / f"{mode}.html")]) == 0
    return folder


def open_mode(page, served, pages, mode):
    """The frame showing the viewer (pane A of a comparison)."""
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{served(pages / f'{mode}.html')}/{mode}.html")
    return (
        page.wait_for_selector("#paneA").content_frame() if mode == "compare" else page
    )


def assert_readable(frame):
    """The message lies inside the 3D view and nothing covers it."""
    assert frame.evaluate(
        """() => {
          const box = document.getElementById('webglMessage').getBoundingClientRect();
          const view = document.querySelector('main').getBoundingClientRect();
          const top = document.elementFromPoint(box.x + box.width / 2, box.y + 8);
          return top.id === 'webglMessage' && box.width >= 300 && box.x >= view.x && box.right <= view.right
            && box.y >= view.y && box.bottom <= view.bottom;
        }"""
    )


@pytest.mark.parametrize("mode", list(READY))
def test_missing_webgl_is_explained_in_the_page(page, served, pages, mode):
    dialogs = []
    page.on("dialog", lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
    page.add_init_script(NO_WEBGL)
    frame = open_mode(page, served, pages, mode)
    message = frame.wait_for_selector("#webglMessage").inner_text()
    assert "WebGL" in message and "hardware acceleration" in message
    assert_readable(frame)
    assert dialogs == []


@pytest.mark.parametrize("mode", list(READY))
def test_a_lost_context_offers_a_reload(page, served, pages, mode):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    frame = open_mode(page, served, pages, mode)
    frame.wait_for_selector(READY[mode], state="attached")
    assert frame.query_selector("#webglMessage") is None
    frame.evaluate(LOSE)
    frame.wait_for_selector("#webglMessage")
    assert_readable(frame)
    next_frames(page, 5)
    assert errors == []

    with page.expect_navigation():
        frame.click("#webglMessage button")
    if mode == "compare":
        frame = page.wait_for_selector("#paneA").content_frame()
    frame.wait_for_selector(READY[mode], state="attached")
    assert frame.query_selector("#webglMessage") is None
    assert frame.evaluate("gl.isContextLost()") is False


@pytest.mark.parametrize("mode", ["standalone", "lazy"])
def test_the_controls_and_save_view_survive_a_lost_context(page, served, pages, mode):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    frame = open_mode(page, served, pages, mode)
    frame.wait_for_selector(READY[mode], state="attached")
    if mode == "lazy":
        frame.evaluate("document.querySelector('input[data-layer-key]').click()")
        frame.wait_for_function("Object.values(states).some(s => s.loaded)")
    frame.evaluate("yaw = 0.25")
    frame.evaluate(LOSE)
    frame.wait_for_selector("#webglMessage")
    if mode == "lazy":  # layers may still be loaded and hidden
        frame.evaluate(
            "document.querySelectorAll('input[data-layer-key]').forEach(i => i.click())"
        )
    frame.evaluate("document.getElementById('wireframe').click()")
    page.wait_for_timeout(500)
    with page.expect_download() as download:
        frame.evaluate("document.getElementById('viewSave').click()")
    saved = json.loads(download.value.path().read_text())
    assert saved["camera"]["yaw"] == 0.25
    assert errors == []
