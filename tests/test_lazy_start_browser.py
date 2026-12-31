"""What the lazy viewer says over an empty scene (#205)."""

import json

import pytest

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

    box.get_by_role("button", name="Load all").click()
    page.wait_for_function(SHOWN)
    assert box.is_hidden()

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
