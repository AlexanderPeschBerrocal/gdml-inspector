"""The viewers draw only when something changed (#204): after every action the
canvas shows what a forced redraw shows, and an idle page draws nothing."""

import pytest

from gdml_inspector import cli

from .browser_helpers import next_frames

pytestmark = pytest.mark.usefixtures("webgl_renderer")

SIZE = {"width": 900, "height": 560}

# Remembers what each frame put on the screen. A frame is counted where it
# clears the canvas, so a call that returns without drawing does not count.
WATCH = """() => {
  const name = typeof drawFrame === 'function' ? 'drawFrame' : 'render';
  const draw = window[name], clear = gl.clear.bind(gl);
  const picture = () => canvas.toDataURL()
    + ['scaleBar', 'etaLabels', 'axisLabelX', 'axisLabelY', 'axisLabelZ'].map(id => document.getElementById(id).outerHTML).join();
  window.drawn = 0;
  window.shown = null;
  let counted = false;
  gl.clear = mask => { if (!counted) { counted = true; window.drawn++; } clear(mask); };
  window[name] = () => { counted = false; draw(); if (counted) window.shown = picture(); };
  window.idle = async () => {
    const busy = () => renderPending || (typeof states !== 'undefined'
      && (loadRenderTimer !== null || Object.values(states).some(s => s.loading)));
    for (let quiet = 0; quiet < 4; quiet = busy() ? 0 : quiet + 1) await new Promise(requestAnimationFrame);
  };
  // Whether the screen shows the current state.
  window.current = async () => {
    await idle();
    const seen = shown;
    counted = false; draw();
    return seen === picture();
  };
  requestRender();
}"""

# A view in which the controls make a difference: a selection with its own
# opacity, a cut, wireframe and lines.
PREPARE = """async () => {
  const set = (id, value, type = 'change') => {
    const el = document.getElementById(id);
    if (el.type === 'checkbox') el.checked = value; else el.value = value;
    el.dispatchEvent(new Event(type, {bubbles: true}));
  };
  if (typeof states !== 'undefined') {
    document.getElementById('loadAll').click();
    await ensurePlacements();
    while (!Object.values(states).every(s => s.loaded)) await new Promise(requestAnimationFrame);
    document.getElementById('hierarchyLoad')?.click();
  }
  set('wireframe', true); set('etaLines', true);
  const view = saveViewState();
  view.clipping = {phi: {enabled: true, startDeg: -30, widthDeg: 60},
    planes: [{id: 'custom', enabled: true, normal: [0, 0, 1], offset: -101}]};
  view.camera = {yaw: 0.4, pitch: 0.3, dist: 330, pan: [0, 0], up: [0, 1, 0]};
  view.hierarchy.selectedPath = 'world/front';
  view.hierarchy.expandedPaths = ['world'];
  view.appearance = {palette: 'backend',
    materials: [{name: 'G4_Fe', opacity: 0.8}], placements: [{path: 'world/front', opacity: 0.5}]};
  window.baseView = view;
  await loadViewState(view, 'test');
  await idle();
}"""

# Uses every control of the panel, starting from the same view each time, and
# returns those after which the screen was out of date. New controls are
# included without a change here. Left out: file dialogs and downloads.
SWEEP = """async () => {
  const skip = ['viewLoad', 'viewFile', 'viewSave', 'downloadDiagnostics', 'shotSave'];
  const all = () => [...document.querySelectorAll('#controlPanel :is(input, select, button), #controlPanel .tree-row')]
    .filter(el => !skip.includes(el.id));
  const stale = [], changed = [];
  const check = async label => {
    const before = window.basePicture;
    if (!await current()) stale.push(label);
    if (shown !== before) changed.push(label);
  };
  const event = (el, type) => el.dispatchEvent(new Event(type, {bubbles: true}));
  const count = all().length;
  for (let i = 0; i < count; i++) {
    await loadViewState(baseView, 'test');
    if (!await current()) stale.push('restored view before control ' + i);
    window.basePicture = shown;
    const el = all()[i];
    if (!el || el.disabled) continue;
    const label = el.id || el.getAttribute('aria-label') || el.dataset.path || el.textContent.trim() || el.outerHTML;
    if (el.matches('select')) {
      const initial = el.value;
      for (const option of [...el.options].map(o => o.value).filter(v => v !== initial)) {
        el.value = option; event(el, 'change');
        await check(label + '=' + option);
      }
    } else if (el.matches('input:not([type=checkbox])')) {
      const middle = (+el.min + +el.max) / 2;
      el.value = el.type === 'color' ? '#2244aa' : el.type === 'range' ? middle * 1.1 + 3
        : el.type === 'number' ? +el.value + 20 : 'front';
      event(el, 'input'); event(el, 'change');
      await check(label);
    } else { el.click(); await check(label); }
  }
  return {count, stale, changed};
}"""


@pytest.fixture(scope="module")
def pages(tmp_path_factory, lazy_scene_gdml):
    folder = tmp_path_factory.mktemp("redraw")
    gdml = str(lazy_scene_gdml)
    other = folder / "other.gdml"
    text = lazy_scene_gdml.read_text(encoding="utf-8")
    other.write_text(text.replace('x="50" y="0"', 'x="50" y="25"'), encoding="utf-8")
    for mode, argv in {
        "standalone": [gdml],
        "lazy": ["--lazy", gdml],
        "compare": ["--compare", gdml, str(other)],
    }.items():
        assert cli.main([*argv, "--out", str(folder / f"{mode}.html")]) == 0
    return folder


@pytest.fixture(params=["standalone", "lazy"])
def viewer(request, watched_page, served, pages):
    page = watched_page.page
    page.set_viewport_size(SIZE)
    page.goto(f"{served(pages)}/{request.param}.html")
    page.evaluate(WATCH)
    page.evaluate(PREPARE)
    yield page
    watched_page.assert_clean()


def is_current(frame):
    return frame.evaluate("current()")


def test_every_control_updates_the_picture(viewer):
    result = viewer.evaluate(SWEEP)
    assert result["count"] > 80
    assert result["stale"] == []
    changed = set(result["changed"])
    for control in (
        "opacity",
        "shading",
        "wireframe",
        "wireframeMode=all",
        "coordinateAxes",
        "etaLines",
        "darkMode",
        "projection=orthographic",
        "viewXYPos",
        "fitSelection",
        "clipPhiStart",
        "clipPhiWidthNumber",
        "clipPlane-x-min-enabled",
        "clipCustomNx",
        "clipReset",
        "viewBackground=custom",
        "fillSurfaces",
        "materialPalette=accessible",
        "materialColour",
        "placementOpacity",
        "Isolate",
    ):
        assert control in changed, control


def test_navigation_and_window_changes_update_the_picture(viewer):
    page = viewer
    session = page.context.new_cdp_session(page)
    wide = {"width": 1000, "height": 500}

    def touch(kind, *points):
        session.send(
            "Input.dispatchTouchEvent",
            {
                "type": kind,
                "touchPoints": [{"x": x, "y": y, "id": i} for i, x, y in points],
            },
        )

    def drag():
        page.mouse.move(600, 300)
        page.mouse.down()
        page.mouse.move(640, 320, steps=3)
        page.mouse.up()

    def pan():
        page.keyboard.down("Shift")
        drag()
        page.keyboard.up("Shift")

    def pinch():
        touch("touchStart", (0, 600, 300), (1, 640, 300))
        touch("touchMove", (0, 590, 300), (1, 660, 310))
        touch("touchEnd")

    def ratio(value):
        # Only the pixel ratio: the window keeps its size in CSS pixels. The
        # emulation reports the change once the browser looks at media queries.
        session.send(
            "Emulation.setDeviceMetricsOverride",
            {**wide, "deviceScaleFactor": value, "mobile": False},
        )
        page.emulate_media(color_scheme="dark" if value == 2 else "light")
        page.wait_for_function("v => devicePixelRatio === v", arg=value)

    def key(name):
        page.focus("canvas")
        page.keyboard.press(name)

    def clear_and_pick():
        page.mouse.click(890, 200)
        page.wait_for_function("selectedObjectId === null")

    actions = {
        "drag": drag,
        "pan": pan,
        "wheel": lambda: (page.mouse.move(600, 300), page.mouse.wheel(0, 200)),
        "arrow key": lambda: key("ArrowLeft"),
        "shift and arrow key": lambda: key("Shift+ArrowUp"),
        "plus": lambda: key("+"),
        "pinch": pinch,
        "resize": lambda: page.set_viewport_size(wide),
        "hide panel": lambda: page.click("#togglePanel"),
        "show panel": lambda: page.click("#togglePanel"),
        "pixel ratio 2": lambda: ratio(2),
        "pixel ratio 1": lambda: ratio(1),
        "click": clear_and_pick,
        "script: clipping": lambda: page.evaluate("setClipState({})"),
        "script: view": lambda: page.evaluate("loadViewState(baseView, 'test')"),
    }
    for name, action in actions.items():
        assert is_current(page), f"before {name}"
        before = page.evaluate("shown")
        action()
        assert is_current(page), name
        assert page.evaluate("shown") != before, name


def test_a_saved_picture_leaves_the_view_as_it_was(viewer):
    page = viewer
    before = page.locator("canvas").screenshot()
    for background in ("transparent", "white", "theme"):
        assert is_current(page)
        page.select_option("#shotBackground", background)
        page.fill("#shotWidth", "300")
        page.fill("#shotHeight", "200")
        with page.expect_download():
            page.click("#shotSave")
        page.wait_for_function("shotStatus.textContent.startsWith('Saved')")
        # The picture is not empty, also when the page had long been idle.
        colours = page.evaluate(
            """() => {
              const c = lastScreenshot.canvas;
              const d = new Uint32Array(c.getContext('2d').getImageData(0, 0, c.width, c.height).data.buffer);
              return [c.width, c.height, new Set(d).size];
            }"""
        )
        assert colours[:2] == [300, 200] and colours[2] > 20
        assert is_current(page)
        assert page.locator("canvas").screenshot() == before


def test_an_idle_viewer_draws_nothing_and_stays_visible(viewer):
    page = viewer
    assert is_current(page)
    page.evaluate("requestRender()")
    page.evaluate("idle()")
    drawn = page.evaluate("drawn")
    canvas = page.locator("canvas")
    before = canvas.screenshot()
    page.mouse.move(500, 200)
    page.mouse.move(700, 400, steps=5)
    next_frames(page, 30)
    assert page.evaluate("drawn") == drawn
    assert canvas.screenshot() == before
    page.evaluate("requestRender()")
    page.evaluate("idle()")
    assert page.evaluate("drawn") == drawn + 1
    assert canvas.screenshot() == before


def open_compare(page, served, pages):
    page.set_viewport_size({"width": 1280, "height": 700})
    page.goto(f"{served(pages)}/compare.html")
    page.wait_for_function("latest.a !== null && latest.b !== null")
    for key in "AB":
        pane(page, key).evaluate(WATCH)


def pane(page, key):
    return page.query_selector(f"#pane{key}").content_frame()


def settle(page, keys):
    for _ in range(2):  # a message between panes needs a turn of each
        for key in keys:
            pane(page, key).evaluate("idle()")
        next_frames(page)


def test_compare_page_updates_visible_views_and_rests_otherwise(
    watched_page, served, pages
):
    page = watched_page.page
    messages = []
    page.on("console", lambda message: messages.append(message.text))
    open_compare(page, served, pages)

    def check(name, action, keys="AB", changes=None):
        settle(page, keys)
        before = {k: pane(page, k).evaluate("shown") for k in keys}
        action()
        settle(page, keys)
        for k in keys:
            assert is_current(pane(page, k)), (name, k)
        for k in keys if changes is None else changes:
            assert pane(page, k).evaluate("shown") != before[k], (name, k)

    def drag(key):
        box = pane(page, key).query_selector("canvas").bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 60, y + 25, steps=3)
        page.mouse.up()

    def rests(keys, hidden):
        settle(page, keys)
        counts = {k: pane(page, k).evaluate("drawn") for k in keys + hidden}
        next_frames(page, 20)
        assert {k: pane(page, k).evaluate("drawn") for k in keys + hidden} == counts

    rests("AB", "")
    check("drag in A", lambda: drag("A"))
    check("drag in B", lambda: drag("B"))
    check("select", lambda: page.click("#changeList li"))
    check("hide unchanged", lambda: page.check("#hideUnchanged"))
    check("highlight off", lambda: page.uncheck("#highlightChanges"))
    check("highlight on", lambda: page.check("#highlightChanges"))
    check("show controls", lambda: page.check("#showControls"))
    check(
        "clip in A",
        lambda: pane(page, "A").click("#clipPresetTransverse"),
    )
    check("hide controls", lambda: page.uncheck("#showControls"))
    side = {k: pane(page, k).evaluate("drawn") for k in "AB"}

    page.select_option("#viewMode", "overlay")
    page.wait_for_function("latest.o !== null")
    pane(page, "O").evaluate(WATCH)
    rests("O", "AB")
    check("drag in the overlay", lambda: drag("O"), "O")
    check("hide A", lambda: page.uncheck("#showA"), "O")
    check("show A", lambda: page.check("#showA"), "O")
    check("hide B", lambda: page.uncheck("#showB"), "O")
    check("show B", lambda: page.check("#showB"), "O")
    # The hidden views followed the camera without drawing.
    assert {k: pane(page, k).evaluate("drawn") for k in "AB"} == side
    assert pane(page, "A").evaluate("yaw") == pane(page, "O").evaluate("yaw")

    check("side by side", lambda: page.select_option("#viewMode", "side"), "AB")
    rests("AB", "O")
    overlay = pane(page, "O").evaluate("drawn")
    check("drag in A again", lambda: drag("A"))
    page.uncheck("#linkCameras")
    check("drag in B alone", lambda: drag("B"), changes="B")
    assert pane(page, "O").evaluate("drawn") == overlay
    check("overlay again", lambda: page.select_option("#viewMode", "overlay"), "O")
    assert [m for m in messages if "INVALID" in m] == []
    watched_page.assert_clean()


def test_a_view_changed_while_hidden_is_up_to_date_when_shown(
    watched_page, served, pages
):
    page = watched_page.page
    open_compare(page, served, pages)
    page.select_option("#viewMode", "overlay")
    page.wait_for_function("latest.o !== null")
    before = pane(page, "A").evaluate("shown")
    page.uncheck("#highlightChanges")
    settle(page, "AB")
    assert pane(page, "A").evaluate("shown") == before
    page.select_option("#viewMode", "side")
    settle(page, "AB")
    assert is_current(pane(page, "A")) and is_current(pane(page, "B"))
    assert pane(page, "A").evaluate("shown") != before
