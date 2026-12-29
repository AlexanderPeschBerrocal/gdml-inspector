"""Lazy viewer: what is drawn follows the controls in whatever order the
responses arrive. Requests are held with Playwright routes; what the page
shows is read from its pixels."""

import json
import random

import pytest

from .browser_helpers import VIEWPORT, next_frames
from .lazy_scene import _PIXEL, LAYER, object_center

NOT_LOADED = (
    "The placement metadata could not be loaded, so not applied: {}. "
    "To retry, load the view again, or reload the page if the view is built into it."
)
CHANGED = "Changed again before the placement metadata was there, so not applied: {}."
OTHER = "Other"  # the one subsystem with two layers
FRONT, BACK = LAYER["world/front"], LAYER["world/back"]
_BACKGROUND = """() => {
  render();
  const px = new Uint8Array(4);
  gl.readPixels(2, 2, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
  return Array.from(px);
}"""


class Requests:
    """Holds the matching requests until the test lets them go."""

    def __init__(self, page, pattern):
        self.pending, self.hold = [], True
        page.route(pattern, self._handle)

    def _handle(self, route):
        if self.hold:
            self.pending.append(route)
        else:
            route.continue_()

    def finish(self, index=0, status=None):
        route = self.pending.pop(index)
        if status is None:
            route.continue_()
        else:
            route.fulfill(status=status, body="held back")

    def open(self):
        self.hold = False
        while self.pending:
            self.finish()

    def wait(self, page, count):
        for _ in range(200):
            if len(self.pending) >= count:
                return
            page.wait_for_timeout(20)
        raise AssertionError(f"{len(self.pending)} of {count} requests arrived")


def open_page(watched_page, served, directory):
    page = watched_page.page
    page.set_viewport_size(VIEWPORT)
    page.goto(f"{served(directory)}/v.html")
    page.wait_for_selector("input[data-layer-key]")
    return page


def open_everything(watched_page, served, directory):
    page = open_page(watched_page, served, directory)
    page.click("#loadAll")
    page.click("#loadHierarchy")
    page.wait_for_selector("#hierarchyTree .tree-row")
    settle(page)
    return page


def settle(page):
    for _ in range(3):
        page.wait_for_function(
            "Object.values(states).every(s => !s.loading) && !activeFetches && !fetchQueue.length"
        )
        next_frames(page)


def layer_box(page, key):
    escaped = key.replace("\x1f", "\\1f ")  # as CSS writes a control character
    return page.locator(f'input[data-layer-key="{escaped}"]')


def subsystem_box(page, name):
    return page.locator(f'input[data-subsystem="{name}"]')


def tree_row(page, path):
    return page.locator(f'#hierarchyTree [data-path="{path}"]')


def colours(page):
    """The pixel at each placement that is drawn, i.e. not the background, seen
    along y, where none of them covers another."""
    page.uncheck("#coordinateAxes")  # they would cover some centres
    page.click("#viewXZPos")
    page.evaluate("ensurePlacements()")
    page.wait_for_function("placements !== null")
    centres = {path: object_center(page, path) for path in LAYER}
    next_frames(page)
    background = page.evaluate(_BACKGROUND)
    pixels = {path: page.evaluate(_PIXEL, c) for path, c in centres.items()}
    return {path: pixel for path, pixel in pixels.items() if pixel != background}


def drawn(page):
    return set(colours(page))


def assert_colours_follow_the_panel(page):
    before = colours(page)
    page.evaluate("paintAppearance()")
    assert before == colours(page)


def shown_by_controls(page):
    ticked = page.eval_on_selector_all(
        "input[data-layer-key]",
        "boxes => boxes.filter(b => b.checked).map(b => b.dataset.layerKey)",
    )
    search = page.input_value("#search")
    hierarchy = page.evaluate("saveViewState().hierarchy")
    isolated = hierarchy["isolatedPath"]
    return {
        path
        for path, layer in LAYER.items()
        if layer in ticked
        and search in path
        and path not in hierarchy["hiddenPaths"]
        and (isolated is None or f"{path}/".startswith(f"{isolated}/"))
    }


def click_soon(page, selector):
    """A click whose handler may wait for a held request."""
    page.eval_on_selector(selector, "el => { el.click(); }")


# --- Layers that are switched off while they load -----------------------------


def test_hide_all_stops_a_subsystem_that_is_loading(
    watched_page, served, lazy_scene_dir
):
    page = open_page(watched_page, served, lazy_scene_dir)
    chunks = Requests(page, "**/*.bin")
    subsystem_box(page, OTHER).click()
    chunks.wait(page, 1)
    page.click("#hideAll")
    chunks.open()
    settle(page)
    assert drawn(page) == shown_by_controls(page) == set()
    assert page.locator("aside #geometryTree input:checked").count() == 0


@pytest.mark.parametrize("off, left", [(FRONT, "world/back"), (BACK, "world/front")])
def test_unticking_a_layer_of_a_loading_subsystem_keeps_it_off(
    watched_page, served, lazy_scene_dir, off, left
):
    page = open_page(watched_page, served, lazy_scene_dir)
    chunks = Requests(page, "**/*.bin")
    subsystem_box(page, OTHER).click()
    chunks.wait(page, 1)
    layer_box(page, off).click()
    assert subsystem_box(page, OTHER).evaluate("b => b.indeterminate")
    chunks.open()
    settle(page)
    assert drawn(page) == shown_by_controls(page) == {left}


def test_a_view_saved_while_a_subsystem_loads_has_all_its_layers(
    watched_page, served, lazy_scene_dir
):
    page = open_page(watched_page, served, lazy_scene_dir)
    chunks = Requests(page, "**/*.bin")
    subsystem_box(page, OTHER).click()
    chunks.wait(page, 1)
    saved = page.evaluate("saveViewState().layers.selected.map(l => l.layer)")
    assert sorted(saved) == ["back_box", "front_box"]
    chunks.open()
    settle(page)


def test_retry_leaves_an_unticked_layer_alone(watched_page, served, lazy_scene_dir):
    page = open_page(watched_page, served, lazy_scene_dir)
    chunks = Requests(page, "**/*.bin")
    layer_box(page, FRONT).click()
    layer_box(page, BACK).click()
    chunks.wait(page, 2)
    chunks.finish(status=500)
    chunks.finish(status=500)
    page.wait_for_function(
        "document.querySelectorAll('.layer-status.error').length === 2"
    )
    layer_box(page, FRONT).click()
    assert page.locator(".layer-status.error").count() == 1
    page.click("#retryFailed")
    chunks.open()
    settle(page)
    assert drawn(page) == shown_by_controls(page) == {"world/back"}
    assert page.is_hidden("#retryFailed")


def test_ticking_a_failed_layer_again_bypasses_the_http_cache(
    watched_page, served, lazy_scene_dir
):
    page = open_page(watched_page, served, lazy_scene_dir)
    page.evaluate(
        """() => {
          window.__modes = [];
          const original = window.fetch.bind(window);
          window.fetch = (url, options) => { window.__modes.push(options && options.cache); return original(url, options); };
        }"""
    )
    chunks = Requests(page, "**/*.bin")
    box = layer_box(page, FRONT)
    box.click()
    chunks.wait(page, 1)
    chunks.finish(status=500)
    page.wait_for_selector("#retryFailed", state="visible")
    box.click()
    assert page.is_hidden("#retryFailed")
    chunks.open()
    box.click()
    settle(page)
    assert drawn(page) == {"world/front"}
    assert page.evaluate("window.__modes.slice(0, 2)") == ["default", "reload"]


def test_the_memory_budget_does_not_unload_a_ticked_layer_that_is_completing(
    watched_page, served, lazy_scene_dir
):
    """A layer in two chunks, of which one is still in memory from before."""
    page = open_page(watched_page, served, lazy_scene_dir)
    page.uncheck("#releaseHidden")
    page.click("#loadAll")
    settle(page)
    page.evaluate(
        """([front, back]) => {
          const chunk = MANIFEST.chunks.find(c => c.baseKey === back);
          chunk.baseKey = front;  // now both boxes are one layer
        }""",
        [FRONT, BACK],
    )
    box = layer_box(page, FRONT)
    box.click()
    page.evaluate(
        "front => unloadChunk(MANIFEST.chunks.filter(c => c.baseKey === front)[1])",
        FRONT,
    )
    chunks = Requests(page, "**/*.bin")
    box.click()
    chunks.wait(page, 1)
    page.fill("#gpuBudget", "0.0001")
    page.dispatch_event("#gpuBudget", "change")
    chunks.open()
    settle(page)
    assert {"world/front", "world/back"} <= drawn(page)


# --- The camera follows the last request --------------------------------------


def target(page):
    return page.evaluate("[...viewCenter, dist]")


def hold_shard(page, path):
    """Holds the bounds of the layer of `path`; other shards arrive at once."""
    index = page.evaluate(
        "p => placements.objects.find(o => o.path === p).chunkIndex", path
    )
    return Requests(page, f"**/placements.shard-{index:04d}.json")


def focus(page, path):
    tree_row(page, path).get_by_text("Focus").evaluate("b => { b.click(); }")


def test_focus_ends_on_the_last_volume(watched_page, served, lazy_scene_dir):
    page = open_everything(watched_page, served, lazy_scene_dir)
    shard = hold_shard(page, "world/hcal_b")
    focus(page, "world/hcal_b")
    shard.wait(page, 1)
    focus(page, "world/ecal_a")
    page.wait_for_function("viewCenter[0] === -50")
    shard.open()
    page.wait_for_function("focusInFlight === 0")
    assert target(page)[:3] == [-50, 0, 0]


@pytest.mark.parametrize("button", ["#resetView", "#viewYZPos", "#fitAll"])
def test_a_late_focus_does_not_undo_a_later_camera_button(
    watched_page, served, lazy_scene_dir, button
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    shard = hold_shard(page, "world/hcal_b")
    focus(page, "world/hcal_b")
    shard.wait(page, 1)
    page.click(button)
    page.wait_for_function("fitInFlight === 0")
    before = target(page)
    shard.open()
    page.wait_for_function("focusInFlight === 0")
    assert target(page) == before


@pytest.mark.parametrize("move", ["zoom", "pan", "orbit"])
@pytest.mark.parametrize("wait_for", ["focus", "fit"])
def test_a_late_focus_or_fit_does_not_undo_moving_the_view(
    watched_page, served, lazy_scene_dir, move, wait_for
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    tree_row(page, "world/front").locator("input").click()  # Fit all needs bounds
    shard = hold_shard(page, "world/hcal_b")
    if wait_for == "focus":
        focus(page, "world/hcal_b")
    else:
        page.click("#fitAll")
    shard.wait(page, 1)
    page.locator("#canvas").focus()
    page.keyboard.press({"zoom": "+", "pan": "Shift+ArrowLeft"}.get(move, "ArrowLeft"))
    camera = "saveViewState().camera"
    before = page.evaluate(camera)
    shard.open()
    page.wait_for_function("focusInFlight === 0 && fitInFlight === 0")
    assert page.evaluate(camera) == before


def test_a_late_fit_does_not_undo_a_later_focus(watched_page, served, lazy_scene_dir):
    page = open_everything(watched_page, served, lazy_scene_dir)
    tree_row(page, "world/front").locator("input").click()  # Fit all needs bounds
    shard = hold_shard(page, "world/hcal_b")
    page.click("#fitAll")
    shard.wait(page, 1)
    focus(page, "world/ecal_a")
    page.wait_for_function("viewCenter[0] === -50")
    shard.open()
    page.wait_for_function("fitInFlight === 0")
    assert target(page)[:3] == [-50, 0, 0]


def test_a_late_focus_does_not_undo_the_camera_of_a_saved_view(
    watched_page, served, lazy_scene_dir
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    saved = page.evaluate("saveViewState()")
    before = target(page)
    shard = hold_shard(page, "world/hcal_b")
    focus(page, "world/hcal_b")
    shard.wait(page, 1)
    page.evaluate("v => { loadViewState(v, 'view'); }", saved)
    page.wait_for_function("window.lastViewReport")
    shard.open()
    page.wait_for_function("focusInFlight === 0")
    assert target(page) == before


# --- Saved views --------------------------------------------------------------


def isolate_and_hide(page):
    tree_row(page, "world/hcal_b").get_by_text("Isolate").click()
    tree_row(page, "world/ecal_a").locator("input").click()


def test_a_saved_view_shows_the_same_volumes_in_both_viewers(
    watched_page, served, lazy_scene_dir, lazy_scene_standalone
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    everything = page.evaluate("saveViewState()")
    isolate_and_hide(page)
    assert drawn(page) == {"world/hcal_b"}
    narrowed = page.evaluate("saveViewState()")

    standalone = page.context.new_page()
    try:
        standalone.goto(lazy_scene_standalone.resolve().as_uri())
        standalone.wait_for_selector("#hierarchyTree .tree-row")
        for view in (everything, narrowed, everything):
            page.evaluate("v => loadViewState(v, 'view')", view)
            standalone.evaluate("v => loadViewState(v, 'view')", view)
            settle(page)
            shown = standalone.evaluate(
                "SCENE.objects.filter((o, i) => objectVisible[i]).map(o => o.path)"
            )
            assert drawn(page) == shown_by_controls(page) == set(shown)
            assert page.is_visible("#hierarchyClearIsolation") == (view is narrowed)
    finally:
        standalone.close()


def test_a_view_from_before_the_tree_was_opened_resets_hide_and_isolate(
    watched_page, served, lazy_scene_dir
):
    page = open_page(watched_page, served, lazy_scene_dir)
    page.click("#loadAll")
    settle(page)
    saved = page.evaluate("saveViewState()")
    page.click("#loadHierarchy")
    page.wait_for_selector("#hierarchyTree .tree-row")
    page.fill("#hierarchySearch", "ecal")
    isolate_and_hide(page)
    page.evaluate("v => loadViewState(v, 'view')", saved)
    assert drawn(page) == shown_by_controls(page) == set(LAYER)
    assert page.input_value("#hierarchySearch") == ""
    assert page.locator(".tree-dim").count() == 0
    assert "Applied view" in page.inner_text("#viewMessage")


def test_isolation_without_an_open_tree_is_reset(watched_page, served, lazy_scene_dir):
    page = open_page(watched_page, served, lazy_scene_dir)
    page.click("#loadAll")
    settle(page)
    saved = page.evaluate("saveViewState()")
    page.evaluate("selectPath('world/hcal_b')")
    page.click("#detailIsolate")
    assert drawn(page) == {"world/hcal_b"}
    page.evaluate("v => loadViewState(v, 'view')", saved)
    assert drawn(page) == set(LAYER)
    assert page.is_visible("#loadHierarchy")


def test_hide_all_stops_a_saved_view_that_is_loading(
    watched_page, served, lazy_scene_dir
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    saved = page.evaluate("saveViewState()")
    page.click("#hideAll")
    chunks = Requests(page, "**/*.bin")
    page.evaluate("v => { loadViewState(v, 'view'); }", saved)
    chunks.wait(page, 1)
    page.click("#hideAll")
    chunks.open()
    settle(page)
    assert drawn(page) == shown_by_controls(page) == set()


def test_the_last_of_two_views_wins(watched_page, served, lazy_scene_dir):
    page = open_everything(watched_page, served, lazy_scene_dir)
    isolate_and_hide(page)
    first = page.evaluate("saveViewState()")
    page.click("#hideAll")
    layer_box(page, FRONT).click()
    page.click("#hierarchyClearIsolation")
    settle(page)
    second = page.evaluate("saveViewState()")

    page = open_page(watched_page, served, lazy_scene_dir)
    chunks = Requests(page, "**/*.bin")
    index = Requests(page, "**/placements.json")
    page.evaluate(
        "([a, b]) => { loadViewState(a, 'first'); loadViewState(b, 'second'); }",
        [first, second],
    )
    index.wait(page, 1)
    chunks.open()
    index.open()
    page.wait_for_function("window.lastViewReport")
    settle(page)
    assert drawn(page) == shown_by_controls(page) == {"world/front"}
    assert "Applied second" in page.inner_text("#viewMessage")


def test_the_file_chosen_last_is_loaded_although_it_is_read_first(
    watched_page, served, lazy_scene_dir, tmp_path
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    isolate_and_hide(page)
    slow, fast = page.evaluate("saveViewState()"), page.evaluate("saveViewState()")
    fast["hierarchy"]["isolatedPath"] = "world/front"
    for name, view in (("slow.json", slow), ("fast.json", fast)):
        (tmp_path / name).write_text(json.dumps(view), encoding="utf-8")
    page.evaluate(
        """() => {
          const read = File.prototype.text;
          File.prototype.text = async function () {
            if (this.name === 'slow.json') await new Promise(go => { window.__go = go; });
            return read.call(this);
          };
        }"""
    )
    page.set_input_files("#viewFile", tmp_path / "slow.json")
    page.wait_for_function("Boolean(window.__go)")
    page.set_input_files("#viewFile", tmp_path / "fast.json")
    next_frames(page)
    page.evaluate("window.__go()")
    page.wait_for_function(
        "window.lastViewReport && window.lastViewReport.source === 'fast.json'"
    )
    settle(page)
    assert drawn(page) == shown_by_controls(page) == {"world/front"}
    assert "Applied fast.json" in page.inner_text("#viewMessage")


def test_an_invalid_view_does_not_stop_the_one_that_is_loading(
    watched_page, served, lazy_scene_dir
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    isolate_and_hide(page)
    saved = page.evaluate("saveViewState()")
    page = open_page(watched_page, served, lazy_scene_dir)
    index = Requests(page, "**/placements.json")
    page.evaluate(
        "v => { window.__first = loadViewState(v, 'good'); loadViewState({}, 'bad'); }",
        saved,
    )
    index.wait(page, 1)
    index.open()
    page.evaluate("window.__first.then(() => true)")
    settle(page)
    assert drawn(page) == shown_by_controls(page) == {"world/hcal_b"}
    assert "Could not load bad" in page.inner_text("#viewMessage")


def test_a_view_says_when_the_placement_metadata_is_missing(
    watched_page, served, lazy_scene_dir
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    isolate_and_hide(page)
    page.evaluate("selectPath('world/hcal_b')")
    saved = page.evaluate("saveViewState()")
    page = open_page(watched_page, served, lazy_scene_dir)
    page.route("**/placements.json", lambda route: route.fulfill(status=500, body=""))
    report = page.evaluate("v => loadViewState(v, 'view')", saved)
    assert report["applied"] == [
        *("display", "camera", "projection", "clipping"),
        *("appearance", "layers", "filters"),  # these need no metadata here
    ]
    assert report["unknown"] == []  # nothing is known to be gone
    assert report["warnings"] == [NOT_LOADED.format("hierarchy, selection")]
    # The same view with a filter and changed colours, but nothing in the tree.
    saved["filters"]["search"] = "ecal"
    saved["appearance"]["palette"] = "accessible"
    del saved["hierarchy"]
    report = page.evaluate("v => loadViewState(v, 'view')", saved)
    assert not {"filters", "appearance"} & set(report["applied"])
    assert report["warnings"] == [NOT_LOADED.format("filters, appearance")]


def test_a_palette_whose_metadata_failed_is_drawn_once_the_metadata_is_there(
    watched_page, served, lazy_scene_dir
):
    page = open_page(watched_page, served, lazy_scene_dir)
    index = Requests(page, "**/placements.json")
    page.uncheck("#shading")  # which differs between the two boxes
    layer_box(page, FRONT).click()
    settle(page)
    page.select_option("#materialPalette", "accessible")
    index.wait(page, 1)
    index.finish(status=500)
    page.wait_for_function("placementsPromise === null")
    index.open()
    page.fill("#search", "o")  # loads the metadata again
    page.wait_for_function("placements !== null")
    layer_box(page, BACK).click()
    settle(page)
    shown = colours(page)
    assert set(shown) == {"world/front", "world/back"}
    # The same material, loaded before and after the metadata.
    assert shown["world/front"] == shown["world/back"]
    page.select_option("#materialPalette", "backend")
    assert colours(page)["world/front"] != shown["world/front"]


@pytest.mark.parametrize("saved_search", ["", "o"])
def test_filters_edited_while_a_view_waits_are_reported_as_applied(
    watched_page, served, lazy_scene_dir, saved_search
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    isolate_and_hide(page)  # needs the metadata
    page.fill("#search", saved_search)
    saved = page.evaluate("saveViewState()")
    page = open_page(watched_page, served, lazy_scene_dir)
    index = Requests(page, "**/placements.json")
    page.evaluate("v => { loadViewState(v, 'view'); }", saved)
    index.wait(page, 1)
    page.fill("#excludeSearch", "ecal")
    index.open()
    page.wait_for_function("window.lastViewReport")
    report = page.evaluate("window.lastViewReport")
    assert "filters" in report["applied"] and report["warnings"] == []
    assert page.input_value("#search") == saved_search


@pytest.mark.parametrize("in_flight", [False, True])
@pytest.mark.parametrize("status", [None, 500])
def test_a_view_in_original_colours_does_not_wait_for_the_metadata(
    watched_page, served, lazy_scene_dir, in_flight, status
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    page.evaluate("selectPath('world/hcal_b')")
    saved = page.evaluate("saveViewState()")
    page = open_page(watched_page, served, lazy_scene_dir)
    index = Requests(page, "**/placements.json")
    page.select_option("#materialPalette", "accessible")
    index.wait(page, 1)
    if in_flight:  # the layers are waiting already
        page.click("#loadAll")
        page.wait_for_function("appearanceWaiters.length === MANIFEST.chunks.length")
    page.evaluate("v => { loadViewState(v, 'view'); }", saved)
    page.wait_for_function("Object.values(states).every(s => s.loaded)")
    index.finish(status=status)
    page.wait_for_function("window.lastViewReport")
    assert page.input_value("#materialPalette") == "backend"
    assert page.locator(".layer-status.error").count() == 0
    index.open()
    assert drawn(page) == shown_by_controls(page) == set(LAYER)


def test_a_palette_chosen_while_a_view_waits_stays(
    watched_page, served, lazy_scene_dir
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    isolate_and_hide(page)
    saved = page.evaluate("saveViewState()")
    saved["appearance"]["materials"] = [{"name": "G4_Fe", "color": "#ff0000"}]
    page = open_page(watched_page, served, lazy_scene_dir)
    index = Requests(page, "**/placements.json")
    page.evaluate("v => { loadViewState(v, 'view'); }", saved)
    index.wait(page, 1)
    page.select_option("#materialPalette", "accessible")
    index.open()
    page.wait_for_function("window.lastViewReport")
    settle(page)
    look = page.evaluate("saveViewState().appearance")
    assert (look["palette"], look["materials"]) == ("accessible", [])
    # The rest of the view is applied.
    assert drawn(page) == shown_by_controls(page) == {"world/hcal_b"}
    report = page.evaluate("window.lastViewReport")
    assert "appearance" not in report["applied"] and "hierarchy" in report["applied"]
    assert report["warnings"] == [CHANGED.format("appearance")]


def test_a_partial_view_leaves_the_rest_of_a_waiting_one_alone(
    watched_page, served, lazy_scene_dir
):
    page = open_everything(watched_page, served, lazy_scene_dir)
    isolate_and_hide(page)
    page.evaluate("selectPath('world/hcal_b')")
    first = page.evaluate("saveViewState()")
    first["appearance"]["palette"] = "accessible"
    keep = ("format", "version", "viewer", "savedFor")
    camera = {k: first[k] for k in (*keep, "camera")}
    colours = {k: first[k] for k in keep}
    colours["appearance"] = {"palette": "backend", "materials": [], "placements": []}

    page = open_page(watched_page, served, lazy_scene_dir)
    index = Requests(page, "**/placements.json")
    page.evaluate(
        "views => { views.forEach((v, i) => loadViewState(v, `view ${i}`)); }",
        [first, camera, colours],
    )
    index.wait(page, 1)
    index.open()
    page.wait_for_function(
        "document.getElementById('viewMessage').innerText.includes('view 0')"
    )
    settle(page)
    assert page.evaluate("selectedPath") == "world/hcal_b"
    assert page.input_value("#materialPalette") == "backend"
    message = page.inner_text("#viewMessage").splitlines()
    assert message[0] == "Applied view 2: appearance."
    assert message[1] == "Earlier view: Applied view 1: camera."
    assert message[2].startswith("Earlier view: Applied view 0: display, camera")
    assert message[2].endswith("layers, filters, hierarchy, selection.")
    assert message[3] == CHANGED.format("appearance")
    assert drawn(page) == shown_by_controls(page) == {"world/hcal_b"}


def test_every_view_says_what_failed(watched_page, served, lazy_scene_dir):
    page = open_everything(watched_page, served, lazy_scene_dir)
    isolate_and_hide(page)
    first = page.evaluate("saveViewState()")
    second = {k: v for k, v in first.items() if k != "hierarchy"}
    second["filters"] = {**first["filters"], "search": "ecal"}
    page = open_page(watched_page, served, lazy_scene_dir)
    index = Requests(page, "**/placements.json")
    page.evaluate(
        "([a, b]) => { loadViewState(a, 'first'); loadViewState(b, 'second'); }",
        [first, second],
    )
    index.wait(page, 1)
    index.finish(status=500)
    page.wait_for_function(
        "document.getElementById('viewMessage').innerText.includes('Applied first')"
    )
    page.wait_for_function("window.lastViewReport")
    message = page.inner_text("#viewMessage").splitlines()
    assert message[0].startswith("Applied second:")
    assert message[1] == NOT_LOADED.format("filters")
    assert message[2].startswith("Earlier view: Applied first:")
    assert message[3] == NOT_LOADED.format("hierarchy")


def test_a_filter_whose_metadata_failed_applies_once_the_metadata_is_there(
    watched_page, served, lazy_scene_dir
):
    page = open_page(watched_page, served, lazy_scene_dir)
    index = Requests(page, "**/placements.json")
    page.fill("#search", "ecal")
    index.wait(page, 1)
    index.finish(status=500)
    page.wait_for_function("placementsPromise === null")
    index.open()
    page.click("#loadAll")
    settle(page)
    # drawn() loads the metadata again, not through the filter panel.
    assert drawn(page) == {"world/ecal_a", "world/ecal_c", "world/ecal_d"}


# --- Everything at once -------------------------------------------------------


@pytest.mark.parametrize("seed", range(6))
def test_any_order_of_clicks_and_responses_ends_as_the_controls_say(
    watched_page, served, lazy_scene_dir, seed
):
    rng = random.Random(seed)
    page = open_everything(watched_page, served, lazy_scene_dir)
    views = [page.evaluate("saveViewState()")]
    isolate_and_hide(page)
    views.append(page.evaluate("saveViewState()"))

    # Also without some of their sections.
    sections = ("filters", "hierarchy", "layers", "appearance")
    for _ in range(4):
        left_out = rng.sample(sections, rng.randint(1, 3))
        views.append({k: v for k, v in rng.choice(views).items() if k not in left_out})

    page = open_page(watched_page, served, lazy_scene_dir)
    chunks = Requests(page, "**/*.bin")
    index = Requests(page, "**/placements.json")
    page.evaluate(f"maxFetches = {rng.choice([1, 2, 6])}")

    def load_view():
        page.evaluate("v => { loadViewState(v, 'view'); }", rng.choice(views))

    def toggle_tree_row():
        rows = page.locator("#hierarchyTree .tree-row input:enabled")
        if rows.count():
            rows.nth(rng.randrange(rows.count())).evaluate("b => { b.click(); }")

    def isolate():
        buttons = page.locator("#hierarchyTree").get_by_text("Isolate")
        if buttons.count():
            buttons.nth(rng.randrange(buttons.count())).evaluate("b => { b.click(); }")

    def respond():
        if chunks.pending:
            status = 500 if rng.random() < 0.25 else None
            chunks.finish(rng.randrange(len(chunks.pending)), status)
        elif index.pending:
            index.finish(status=500 if rng.random() < 0.25 else None)

    actions = [
        lambda: click_soon(page, "#loadAll"),
        lambda: click_soon(page, "#hideAll"),
        lambda: click_soon(page, "#retryFailed"),
        lambda: click_soon(page, "#releaseHidden"),
        lambda: subsystem_box(page, OTHER).evaluate("b => { b.click(); }"),
        lambda: layer_box(page, rng.choice(sorted(set(LAYER.values())))).evaluate(
            "b => { b.click(); }"
        ),
        lambda: page.fill("#search", rng.choice(["", "cal", "o"])),
        lambda: click_soon(page, "#loadHierarchy"),
        lambda: page.select_option(
            "#materialPalette", rng.choice(["backend", "accessible"])
        ),
        load_view,
        load_view,
        toggle_tree_row,
        isolate,
        respond,
        respond,
        respond,
        respond,
    ]
    for _ in range(50):
        rng.choice(actions)()
        page.wait_for_timeout(rng.choice([0, 0, 10]))
    chunks.open()
    index.open()
    settle(page)
    page.evaluate("ensurePlacements()")  # its last request may have failed
    page.wait_for_function("placements !== null")
    click_soon(page, "#retryFailed")
    settle(page)
    assert drawn(page) == shown_by_controls(page)
    assert_colours_follow_the_panel(page)
