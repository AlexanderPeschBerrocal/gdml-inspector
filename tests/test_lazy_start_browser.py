"""What the lazy viewer says over an empty scene (#205)."""

import json
import re
import shutil

import pytest

from gdml_inspector import cli

from .browser_helpers import VIEWPORT

BOX = "#emptyScene"
SHOWN = "MANIFEST.chunks.every(c => states[c.key].loaded && states[c.key].visible)"


def open_lazy(watched_page, url):
    page = watched_page.page
    page.set_viewport_size(VIEWPORT)
    page.goto(url)
    page.wait_for_selector("input[data-layer-key]")
    return page


@pytest.fixture
def lazy_url(served, lazy_scene_dir):
    return f"{served(lazy_scene_dir)}/v.html"


def test_an_empty_scene_offers_to_load_everything(watched_page, lazy_url):
    page = open_lazy(watched_page, lazy_url)
    box = page.locator(BOX)
    assert "No layer is shown" in box.inner_text()
    # Over the scene and completely inside the window.
    inner, scene = box.bounding_box(), page.locator("main").bounding_box()
    assert scene["x"] <= inner["x"]
    assert inner["x"] + inner["width"] <= scene["x"] + scene["width"]
    assert 0 <= inner["y"] and inner["y"] + inner["height"] <= VIEWPORT["height"]

    button = box.get_by_role("button", name="Load all")
    assert re.fullmatch(r"Load all \([\d.]+ \w+\)", button.inner_text())
    button.click()
    page.wait_for_function(SHOWN)
    assert box.is_hidden()
    assert page.evaluate("document.activeElement.id") == "canvas"

    page.click("#hideAll")
    assert box.is_visible()
    page.check("input[data-layer-key] >> nth=0")
    page.wait_for_function("Object.values(states).some(s => s.visible)")
    assert box.is_hidden()
    watched_page.assert_clean()


def test_the_message_lets_the_scene_be_dragged(watched_page, lazy_url):
    page = open_lazy(watched_page, lazy_url)
    area = page.locator(f"{BOX} strong").bounding_box()
    before = page.evaluate("yaw")
    page.mouse.move(area["x"] + 5, area["y"] + 5)
    page.mouse.down()
    page.mouse.move(area["x"] + 65, area["y"] + 5)
    page.mouse.up()
    assert page.evaluate("yaw") != before


def test_a_page_opened_as_a_file_says_how_to_serve_it(watched_page, lazy_scene_dir):
    copy = lazy_scene_dir / "v.html"
    page = open_lazy(watched_page, copy.as_uri())
    text = page.inner_text(BOX)
    assert "file://" in text
    assert "python3 -m http.server --bind 127.0.0.1" in text
    assert "http://127.0.0.1:8000/v.html" in text
    assert page.locator(f"{BOX} button").count() == 0

    page.click("#loadAll")
    page.wait_for_function("Object.values(states).every(s => s.error)")
    assert page.inner_text(BOX) == text


def test_missing_data_is_named_and_can_be_retried(watched_page, lazy_url):
    page = watched_page.page
    page.route("**/*.bin", lambda route: route.fulfill(status=404))
    open_lazy(watched_page, lazy_url)
    page.click("#loadAll")
    page.wait_for_function("Object.values(states).every(s => s.error)")
    text = page.inner_text(BOX)
    assert "could not be loaded" in text and "404" in text and "v.assets" in text

    # The keyboard focus stays on the button if it fails again.
    page.locator(BOX).get_by_role("button", name="Retry").press("Enter")
    page.wait_for_function("document.activeElement.textContent === 'Retry'")
    page.wait_for_function("Object.values(states).every(s => s.error)")

    page.unroute("**/*.bin")
    page.locator(BOX).get_by_role("button", name="Retry").click()
    page.wait_for_function(SHOWN)
    assert page.locator(BOX).is_hidden()


def test_a_view_without_layers_leaves_the_message(watched_page, lazy_url):
    """Such as one saved in the standalone viewer."""
    page = open_lazy(watched_page, lazy_url)
    page.evaluate(
        "applyViewSections({display: {axes: false}},"
        " {applied: [], ignored: [], unknown: [], warnings: []})"
    )
    assert "No layer is shown" in page.inner_text(BOX)


def test_no_message_flashes_if_layers_load_at_the_start(
    watched_page, served, lazy_scene_dir, tmp_path
):
    html = (lazy_scene_dir / "v.html").read_text("utf-8")
    assert html.count('"defaultLoad":[]') == 1
    page_file = tmp_path / "v.html"
    page_file.write_text(
        html.replace('"defaultLoad":[]', f'"defaultLoad":{json.dumps(["all"])}'),
        encoding="utf-8",
    )
    page = watched_page.page
    pending = []
    page.route("**/*.bin", pending.append)  # never answered
    open_lazy(watched_page, f"{served(tmp_path)}/v.html")
    assert page.locator(BOX).is_hidden()


def test_layers_in_memory_are_shown_again_without_a_size(watched_page, lazy_url):
    page = open_lazy(watched_page, lazy_url)
    page.uncheck("#releaseHidden")
    page.click("#loadAll")
    page.wait_for_function(SHOWN)
    page.click("#hideAll")
    page.locator(BOX).get_by_role("button", name="Show all", exact=True).click()
    page.wait_for_function(SHOWN)
    assert page.locator(BOX).is_hidden()


def test_the_message_is_not_built_again_without_a_change(watched_page, lazy_url):
    page = open_lazy(watched_page, lazy_url)
    page.evaluate("window.kept = document.querySelector('#emptyScene button')")
    page.evaluate("updateStats()")
    assert page.evaluate("window.kept.isConnected")


def test_the_folder_is_named_as_on_disk(
    watched_page, served, lazy_scene_gdml, tmp_path
):
    out = tmp_path / "my det.html"
    assert cli.main(["--lazy", str(lazy_scene_gdml), "--out", str(out)]) == 0
    page = open_lazy(watched_page, out.as_uri())
    text = page.inner_text(BOX)
    assert "my det.assets" in text and "my%20det.assets" not in text
    assert "http://127.0.0.1:8000/my%20det.html" in text

    page.route("**/*.bin", lambda route: route.fulfill(status=404))
    open_lazy(watched_page, f"{served(tmp_path)}/my%20det.html")
    page.click("#loadAll")
    page.wait_for_function("Object.values(states).every(s => s.error)")
    assert "The folder my det.assets must" in page.inner_text(BOX)


def test_a_corrupt_file_is_not_called_missing(watched_page, lazy_url):
    page = watched_page.page
    page.route("**/*.bin", lambda route: route.fulfill(body="broken"))
    open_lazy(watched_page, lazy_url)
    page.click("#loadAll")
    page.wait_for_function("Object.values(states).every(s => s.error)")
    text = page.inner_text(BOX)
    assert "corrupt" in text and "must be next to" not in text


def test_a_partial_failure_is_called_one(watched_page, lazy_url):
    page = open_lazy(watched_page, lazy_url)
    page.route("**/*.bin", lambda route: route.fulfill(status=404))
    assert page.locator("input[data-layer-key]").count() > 1
    page.check("input[data-layer-key] >> nth=0")
    page.wait_for_function("Object.values(states).some(s => s.error)")
    assert "A part of the geometry could not be loaded" in page.inner_text(BOX)


def test_a_message_that_is_cut_off_can_be_scrolled(watched_page, lazy_scene_dir):
    page = open_lazy(watched_page, (lazy_scene_dir / "v.html").as_uri())
    command = page.locator(f"{BOX} code").first
    distance = page.evaluate("dist")
    command.hover()
    page.mouse.wheel(0, 100)  # it fits: zoom, also over the command
    page.wait_for_function("before => dist !== before", arg=distance)

    page.set_viewport_size({"width": VIEWPORT["width"], "height": 260})
    page.wait_for_selector(f"{BOX}.scrolls")
    distance = page.evaluate("dist")
    page.locator(f"{BOX} strong").hover()
    page.mouse.wheel(0, 100)
    page.wait_for_function("document.getElementById('emptyScene').scrollTop > 0")
    assert page.evaluate("dist") == distance


def test_only_the_lost_graphics_are_reported(watched_page, lazy_url):
    page = open_lazy(watched_page, lazy_url)
    page.evaluate("gl.getExtension('WEBGL_lose_context').loseContext()")
    page.wait_for_selector("#webglMessage")
    assert page.locator(BOX).is_hidden()


def test_an_export_without_geometry_leads_to_the_report(
    watched_page, served, lazy_scene_dir, tmp_path
):
    shutil.copytree(lazy_scene_dir, tmp_path, dirs_exist_ok=True)
    page_file = tmp_path / "v.html"
    html = page_file.read_text("utf-8")
    html, count = re.subn(r'"chunks":\[\{.*?\}\](?=[,}])', '"chunks":[]', html, count=1)
    assert count == 1
    page_file.write_text(html, encoding="utf-8")
    page = watched_page.page
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{served(tmp_path)}/v.html")
    box = page.locator(BOX)
    assert "contains no geometry" in box.inner_text()
    page.click("#togglePanel")
    box.get_by_role("button", name="Go to the report").click()
    report = page.locator("#completeness")
    assert report.is_visible()
    assert 0 <= report.bounding_box()["y"] < VIEWPORT["height"]
