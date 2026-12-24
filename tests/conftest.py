"""Original, small GDML fixtures; no external detector files or native tools."""

import argparse
import importlib.util
import re
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from gdml_inspector import cli
from gdml_inspector.server import create_server

from .lazy_scene import GDML_TEXT, QUALITY

# The browser tests need the optional `browser` dependency group (see
# docs/testing.md); without it they are skipped at collection time rather
# than failing on a missing `page` fixture.
collect_ignore_glob = (
    [] if importlib.util.find_spec("playwright") else ["test_*browser*.py"]
)


def pytest_addoption(parser):
    parser.addoption(
        "--fail-on-skip",
        action="store_true",
        help="Fail the run when a test or module is skipped, for CI jobs that "
        "install what those tests need.",
    )
    parser.addoption(
        "--part",
        type=_part,
        metavar="N/M",
        help="Run only part N of M. Every selected test is in exactly one part, "
        "so CI can spread a slow suite over several jobs.",
    )


def _part(text):
    match = re.fullmatch(r"([0-9]+)/([0-9]+)", text)
    if match is None or not 1 <= int(match[1]) <= int(match[2]):
        raise argparse.ArgumentTypeError(f"{text!r} is not N/M with 1 <= N <= M")
    return int(match[1]), int(match[2])


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    if config.getoption("--part") is None:
        return
    # Every M-th test rather than one block: neighbours take similar time, so
    # the parts do too, and new tests need no list to be kept up to date.
    number, count = config.getoption("--part")
    selected = items[number - 1 :: count]
    config.hook.pytest_deselected(
        items=[item for i, item in enumerate(items) if i % count != number - 1]
    )
    items[:] = selected


def _unwanted_skips(config):
    reporter = config.pluginmanager.get_plugin("terminalreporter")
    if not config.getoption("--fail-on-skip") or reporter is None:
        return []
    return reporter.stats.get("skipped", [])


def pytest_sessionfinish(session):
    if _unwanted_skips(session.config):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, config):
    for report in _unwanted_skips(config):
        reason = report.longrepr[2] if report.longrepr else ""
        terminalreporter.write_line(
            f"FAILED because of --fail-on-skip: {report.nodeid}: {reason}", red=True
        )


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    setattr(item, f"rep_{call.when}", outcome.get_result())


@pytest.fixture
def example_gdml():
    return Path(__file__).resolve().parents[1] / "examples" / "detector.gdml"


@pytest.fixture
def write_gdml(tmp_path):
    sequence = 0

    def write(
        *, solids, structure, define="", world="world", namespace="", materials=""
    ):
        nonlocal sequence
        sequence += 1
        path = tmp_path / f"fixture-{sequence}.gdml"
        ns = f' xmlns="{namespace}"' if namespace else ""
        path.write_text(
            f"""<?xml version="1.0"?>
<gdml{ns}>
  <define>{define}</define>
  <materials>
    <material name="Galactic" Z="1">
      <D value="1e-25" unit="g/cm3"/><atom value="1.01"/>
    </material>
    <material name="G4_Si" Z="14">
      <D value="2.33" unit="g/cm3"/><atom value="28.0855"/>
    </material>
    {materials}
  </materials>
  <solids>
    <box name="world_box" x="1000" y="1000" z="1000" lunit="mm"/>
    {solids}
  </solids>
  <structure>{structure}</structure>
  <setup name="Default" version="1.0"><world ref="{world}"/></setup>
</gdml>
""",
            encoding="utf-8",
        )
        return path

    return write


@pytest.fixture
def single_volume(write_gdml):
    def write(
        solid='<box name="shape" x="2" y="4" z="6" lunit="mm"/>',
        *,
        placement="",
        **options,
    ):
        return write_gdml(
            solids=solid,
            structure=f"""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world">
  <materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="placed"><volumeref ref="leaf"/>{placement}</physvol>
</volume>""",
            **options,
        )

    return write


@pytest.fixture
def repeated_boxes(write_gdml):
    def write(count=3, *, spacing=10):
        placements = "".join(
            f'<physvol name="copy_{i}"><volumeref ref="leaf"/>'
            f'<position x="{i * spacing}" y="0" z="0" unit="mm"/></physvol>'
            for i in range(count)
        )
        return write_gdml(
            solids='<box name="shape" x="2" y="4" z="6" lunit="mm"/>',
            structure=f"""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="world"><materialref ref="Galactic"/>
  <solidref ref="world_box"/>{placements}
</volume>""",
        )

    return write


@pytest.fixture
def nested_box(write_gdml):
    def write(rotation_deg=0):
        return write_gdml(
            solids="""
<box name="shape" x="2" y="4" z="6" lunit="mm"/>
<box name="envelope" x="100" y="100" z="100" lunit="mm"/>""",
            structure=f"""
<volume name="leaf"><materialref ref="G4_Si"/><solidref ref="shape"/></volume>
<volume name="group"><materialref ref="Galactic"/><solidref ref="envelope"/>
  <physvol name="child"><volumeref ref="leaf"/>
    <position x="5" y="0" z="0" unit="mm"/>
  </physvol>
</volume>
<volume name="world"><materialref ref="Galactic"/><solidref ref="world_box"/>
  <physvol name="parent"><volumeref ref="group"/>
    <position x="10" y="20" z="30" unit="mm"/>
    <rotation x="0" y="0" z="{rotation_deg}" unit="deg"/>
  </physvol>
</volume>""",
        )

    return write


# Ports Chromium refuses to navigate to (ERR_UNSAFE_PORT) that a random bind can hit.
CHROMIUM_BLOCKED_PORTS = {
    1719,
    1720,
    1723,
    2049,
    3659,
    4045,
    5060,
    5061,
    6000,
    6566,
    6665,
    6666,
    6667,
    6668,
    6669,
    6679,
    6697,
    10080,
}


@pytest.fixture
def served():
    """``served(path) -> base URL``: serves over real loopback HTTP (lazy
    chunks cannot be fetched over file://). An HTML file is served as
    ``--serve`` does, with its asset folder only; a directory is served
    whole. Every server the test started is shut down and closed on
    teardown."""
    running = []

    def start(path):
        if path.is_file():
            return create_server(path, 0, [f"{path.stem}.assets"])
        handler = partial(SimpleHTTPRequestHandler, directory=str(path))
        return ThreadingHTTPServer(("127.0.0.1", 0), handler)

    def serve(path):
        server = start(Path(path))
        while server.server_port in CHROMIUM_BLOCKED_PORTS:  # navigation refuses these
            server.server_close()
            server = start(Path(path))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        running.append((server, thread))
        return f"http://127.0.0.1:{server.server_port}"

    yield serve
    for server, thread in running:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class PageWatcher:
    """Records every way a page can visibly fail: console errors, uncaught
    exceptions, failed requests and HTTP error responses."""

    def __init__(self, page):
        self.page = page
        self.problems = []
        page.on("console", self._console)
        page.on("pageerror", lambda exc: self._add(f"uncaught exception: {exc}"))
        # The lazy viewer deliberately aborts a request for a layer that is
        # switched off before its chunk arrives; that is cancellation, not a
        # failure (test_lazy_loading_browser.py asserts the aborts explicitly).
        page.on(
            "requestfailed",
            lambda request: (
                None
                if "ERR_ABORTED" in str(request.failure)
                else self._add(f"request failed: {request.url} ({request.failure})")
            ),
        )
        page.on("response", self._response)

    def _add(self, problem):
        self.problems.append(problem)

    def _console(self, message):
        if message.type == "error":
            self._add(f"console error: {message.text}")

    def _response(self, response):
        if response.status >= 400 and not response.url.endswith("/favicon.ico"):
            self._add(f"HTTP {response.status}: {response.url}")

    def assert_clean(self):
        assert not self.problems, "browser problems:\n" + "\n".join(self.problems)


@pytest.fixture
def watched_page(page, request, output_path):
    """``page`` plus error collection; on failure the collected problems
    are written to ``browser-log.txt`` beside Playwright's own artifacts so
    CI uploads them with the screenshot and trace."""
    watcher = PageWatcher(page)
    yield watcher
    report = getattr(request.node, "rep_call", None)
    if report is not None and report.failed:
        directory = Path(output_path)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "browser-log.txt").write_text(
            "\n".join(watcher.problems) or "no browser problems recorded",
            encoding="utf-8",
        )


@pytest.fixture(scope="session")
def webgl_renderer(browser):
    """Fails visibly, naming the reason, if headless Chromium cannot create
    a WebGL context -- every viewer test would otherwise fail obscurely.
    Returns the renderer string (software rendering shows up here)."""
    context = browser.new_context()
    page = context.new_page()
    try:
        renderer = page.evaluate(
            """() => {
              const gl = document.createElement('canvas').getContext('webgl');
              return gl ? gl.getParameter(gl.RENDERER) : null;
            }"""
        )
    finally:
        context.close()
    assert renderer, (
        "WebGL is unavailable in this headless Chromium; the browser tests "
        "need at least software rendering (see docs/testing.md)."
    )
    print(f"WebGL renderer: {renderer}")
    return renderer


@pytest.fixture(scope="module")
def lazy_scene_gdml(tmp_path_factory):
    directory = tmp_path_factory.mktemp("lazy-pick-src")
    path = directory / "scene.gdml"
    path.write_text(
        GDML_TEXT,
        encoding="utf-8",
    )
    return path


@pytest.fixture(scope="module")
def lazy_scene_dir(tmp_path_factory, lazy_scene_gdml):
    directory = tmp_path_factory.mktemp("lazy-pick")
    assert (
        cli.main(
            [
                "--lazy",
                str(lazy_scene_gdml),
                *QUALITY,
                "--out",
                str(directory / "v.html"),
            ]
        )
        == 0
    )
    return directory


@pytest.fixture(scope="module")
def lazy_scene_baked_dir(tmp_path_factory, lazy_scene_gdml):
    directory = tmp_path_factory.mktemp("lazy-pick-baked")
    assert (
        cli.main(
            [
                "--lazy",
                "--instancing",
                "off",
                str(lazy_scene_gdml),
                *QUALITY,
                "--out",
                str(directory / "v.html"),
            ]
        )
        == 0
    )
    return directory


@pytest.fixture(scope="module")
def lazy_scene_instanced_dir(tmp_path_factory, lazy_scene_gdml):
    directory = tmp_path_factory.mktemp("lazy-pick-instanced")
    assert (
        cli.main(
            [
                "--lazy",
                "--instancing",
                "always",
                str(lazy_scene_gdml),
                *QUALITY,
                "--out",
                str(directory / "v.html"),
            ]
        )
        == 0
    )
    return directory


@pytest.fixture(scope="module")
def lazy_scene_standalone(tmp_path_factory, lazy_scene_gdml):
    out = tmp_path_factory.mktemp("lazy-pick-standalone") / "s.html"
    assert cli.main([str(lazy_scene_gdml), *QUALITY, "--out", str(out)]) == 0
    return out
