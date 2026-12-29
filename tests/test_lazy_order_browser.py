"""Lazy viewer: what is drawn follows the controls in whatever order the
responses arrive. Requests are held with Playwright routes; what the page
shows is read from its pixels."""

import json
import random

import pytest

from .browser_helpers import VIEWPORT, next_frames
from .lazy_scene import _PIXEL, LAYER, object_center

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


def drawn(page):
    """The placements whose pixels differ from the background, seen along y,
    where none of them covers another."""
    page.uncheck("#coordinateAxes")  # they would cover some centres
    page.click("#viewXZPos")
    page.evaluate("ensurePlacements()")
    page.wait_for_function("placements !== null")
    centres = {path: object_center(page, path) for path in LAYER}
    next_frames(page)
    background = page.evaluate(_BACKGROUND)
    return {p for p, c in centres.items() if page.evaluate(_PIXEL, c) != background}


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
    page.wait_for_function("window.lastViewReport")
    page.evaluate("window.__go()")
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
    assert "hierarchy" not in report["applied"]
    assert report["unknown"] == []  # nothing is known to be gone
    assert "placement metadata" in " ".join(report["warnings"])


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
            index.finish()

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
    click_soon(page, "#retryFailed")
    settle(page)
    assert drawn(page) == shown_by_controls(page)
