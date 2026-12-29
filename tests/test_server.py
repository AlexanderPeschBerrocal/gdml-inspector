"""``--serve`` offers the export and nothing else (real loopback requests)."""

import http.client
import os
import re
import stat
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.parse import quote, urlsplit

import pytest

from gdml_inspector import cli, server


def get(base, path, host=None):
    connection = http.client.HTTPConnection(urlsplit(base).netloc, timeout=10)
    try:
        connection.request("GET", path, headers={"Host": host} if host else {})
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


@pytest.fixture
def export(tmp_path):
    folder = tmp_path / "out"
    assets = folder / "my view.assets"
    (assets / "sub").mkdir(parents=True)
    (folder / "my view.html").write_text("page")
    (assets / "a.bin").write_text("chunk")
    (assets / "sub" / "b.bin").write_text("nested")
    (folder / "secret.txt").write_text("secret")
    (folder / "my view.assets.txt").write_text("secret")
    (folder / "other.assets").mkdir()
    (folder / "other.assets" / "c.bin").write_text("secret")
    (tmp_path / "outside.txt").write_text("secret")
    (assets / "link.txt").symlink_to(tmp_path / "outside.txt")
    (assets / "up").symlink_to(folder)
    return folder / "my view.html"


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/my%20view.html", b"page"),
        ("/my%20view.html?x=1#y", b"page"),
        ("/my%20view.assets/a.bin", b"chunk"),
        ("/my%20view.assets/sub/b.bin", b"nested"),
    ],
)
def test_the_export_is_served(export, served, path, body):
    assert get(served(export), path) == (200, body)


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/secret.txt",
        "/my%20view.html/",
        "/my%20view.assets",
        "/my%20view.assets/",
        "/my%20view.assets/sub/",
        "/my%20view.assets.txt",
        "/other.assets/c.bin",
        "/my%20view.assets/../secret.txt",
        "/my%20view.assets/%2e%2e/secret.txt",
        "/my%20view.assets/..%2fsecret.txt",
        "/../outside.txt",
        "/my%20view.assets/link.txt",
        "/my%20view.assets/up/secret.txt",
        "/my%20view.assets/%00",
    ],
)
def test_nothing_else_is_served(export, served, path):
    status, body = get(served(export), path)
    assert status == 404
    assert b"secret" not in body


@pytest.mark.parametrize(
    ("host", "status"),
    [
        ("localhost", 200),
        ("LOCALHOST:9000", 200),  # a forwarded port has another number
        ("127.0.0.1:8765", 200),
        ("[::1]:8765", 200),
        ("attacker.example", 403),
        ("localhost.attacker.example:8765", 403),
        ("localhost@attacker.example", 403),
        ("[broken", 403),
    ],
)
def test_only_local_host_names_are_answered(export, served, host, status):
    assert get(served(export), "/my%20view.html", host)[0] == status


@pytest.fixture
def fake_serve(monkeypatch, tmp_path):
    """Records what the command would serve instead of blocking."""
    calls = []

    def record(path, port, *, assets=(), open_browser=True):
        calls.append((Path(path), set(assets)))

    for module in ("standalone", "compare", "lazy"):
        monkeypatch.setattr(f"gdml_inspector.{module}.serve_file", record)
    monkeypatch.setattr(server.tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()
    return calls


@pytest.mark.parametrize("mode", ["standalone", "compare", "lazy"])
def test_serve_without_out_writes_to_a_private_folder(example_gdml, fake_serve, mode):
    gdml = str(example_gdml)
    argv = {
        "standalone": [gdml],
        "compare": ["--compare", gdml, gdml],
        "lazy": ["--lazy", gdml],
    }[mode] + ["--serve", "--no-browser"]
    assert cli.main(argv) == cli.main(argv) == 0
    folders = [path.parent for path, _ in fake_serve]
    assert folders[0] != folders[1]
    for (path, assets), folder in zip(fake_serve, folders, strict=True):
        assert path.is_file()
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        assert assets == ({f"{path.stem}.assets"} if mode == "lazy" else set())


@pytest.fixture
def open_umask():
    previous = os.umask(0)
    yield
    os.umask(previous)


@pytest.mark.parametrize(
    ("mode", "name"),
    [
        ("standalone", "{0}.gdml_viewer.html"),
        ("compare", "{0}_vs_{0}.compare.html"),
        ("lazy", "{0}.lazy.html"),
        ("gltf", "{0}.gdml_model.glb"),
    ],
)
def test_an_export_without_out_is_private_and_ignores_planted_links(
    example_gdml, fake_serve, open_umask, tmp_path, capsys, mode, name
):
    gdml = str(example_gdml)
    argv = {
        "standalone": [gdml],
        "compare": ["--compare", gdml, gdml],
        "lazy": ["--lazy", gdml],
        "gltf": ["--gltf", gdml],
    }[mode]
    name = name.format(example_gdml.stem)
    victim = tmp_path / "victim"
    victim.write_text("precious")
    planted = tmp_path / "tmp" / name
    planted.symlink_to(victim)

    pages = []
    for _ in range(2):
        assert cli.main(argv) == 0
        printed = re.search(r"^Wrote (.+)$", capsys.readouterr().out, re.M)
        pages.append(Path(printed[1]))
    assert victim.read_text() == "precious"
    assert planted.is_symlink()
    assert pages[0].parent != pages[1].parent
    for page in pages:
        assert page.is_absolute() and page.is_file() and page.name == name
        assert page.parent.parent == (tmp_path / "tmp").resolve()
        assert stat.S_IMODE(page.parent.stat().st_mode) == 0o700


def test_reuse_assets_needs_out(example_gdml, fake_serve, tmp_path, capsys):
    """Without --out there is no known place to look for the previous export."""
    argv = ["--lazy", str(example_gdml), "--reuse-assets"]
    with pytest.raises(SystemExit) as stopped:
        cli.main(argv)
    assert stopped.value.code == 2
    assert "--reuse-assets needs --out" in capsys.readouterr().err
    assert not list((tmp_path / "tmp").iterdir())

    assert cli.main(argv[:2]) == 0
    page = re.search(r"^Wrote (.+)$", capsys.readouterr().out, re.M)[1]
    assert cli.main([*argv, "--out", page]) == 0


@pytest.mark.parametrize("serve", [[], ["--serve"]])
def test_validate_only_leaves_no_folder(example_gdml, fake_serve, tmp_path, serve):
    for mode in ([], ["--lazy"]):
        argv = [*mode, str(example_gdml), *serve, "--validate-only"]
        assert cli.main(argv) == 0
    assert not fake_serve
    assert not list((tmp_path / "tmp").iterdir())


@pytest.mark.parametrize("mode", [[], ["--lazy"]])
def test_validate_only_does_not_use_the_current_directory(
    example_gdml, tmp_path, monkeypatch, mode
):
    gone = tmp_path / "gone"
    gone.mkdir()
    monkeypatch.chdir(gone)
    try:
        gone.rmdir()
    except OSError:
        pytest.skip("this system does not delete a directory that is in use")
    assert cli.main([*mode, str(example_gdml), "--validate-only"]) == 0


def run_process(argv, tmp_path, before=""):
    """The command in its own process, since the clean-up is done when it ends.
    ``before`` is code to run first. Returns (exit code, files and folders left)."""
    temporary = tmp_path / "process-tmp"
    temporary.mkdir()
    code = f"""
import sys, tempfile
from gdml_inspector import cli, compare, gltf, lazy, standalone
tempfile.tempdir = {str(temporary)!r}
def interrupt(*args, **kwargs):
    raise KeyboardInterrupt
{before}
sys.exit(cli.main({argv!r}))
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert "Traceback" not in done.stderr
    return done.returncode, list(temporary.rglob("*"))


MODE_ARGUMENTS = {
    "standalone": ("standalone.write_html", []),
    "compare": ("compare.write_page", ["--compare"]),
    "lazy": ("lazy.write_assets", ["--lazy"]),
    "gltf": ("gltf.write_glb", ["--gltf"]),
}


@pytest.mark.parametrize(
    ("mode", "serve"),
    [(m, s) for m in MODE_ARGUMENTS for s in (False, True) if (m, s) != ("gltf", True)],
)
@pytest.mark.parametrize("failure", ["malformed", "no backend", "Ctrl+C"])
def test_a_failed_export_leaves_no_folder(example_gdml, tmp_path, mode, serve, failure):
    writer, argv = MODE_ARGUMENTS[mode]
    gdml, before, expected = example_gdml, "", 1
    options = ["--serve", "--no-browser"] if serve else []
    if failure == "malformed":
        gdml = tmp_path / "bad.gdml"
        gdml.write_text("<gdml")
    elif failure == "no backend":
        before, expected = "sys.modules['pyg4ometry'] = None", 3
        options += ["--backend", "pyg4ometry"]
    else:
        before, expected = f"{writer} = interrupt", 130
    files = [str(gdml)] * (2 if mode == "compare" else 1)
    assert run_process([*argv, *files, *options], tmp_path, before) == (expected, [])


@pytest.mark.parametrize("mode", ["standalone", "compare", "lazy"])
def test_stopping_the_server_keeps_the_page(example_gdml, tmp_path, mode):
    argv = [*MODE_ARGUMENTS[mode][1], *[str(example_gdml)] * (1 + (mode == "compare"))]
    before = f"{mode}.serve_file = interrupt"
    code, left = run_process([*argv, "--serve"], tmp_path, before)
    assert code == 130
    assert [path.suffix for path in left if path.is_file()].count(".html") == 1


def test_only_folders_without_files_are_removed(tmp_path):
    empty, used, linked = (tmp_path / name for name in ("empty", "used", "linked"))
    (empty / "view.assets").mkdir(parents=True)
    (used / "view.assets").mkdir(parents=True)
    (used / "notes.txt").write_text("mine")
    linked.mkdir()
    (linked / "link").symlink_to(tmp_path / "used", target_is_directory=True)
    for folder in (empty, used, linked, tmp_path / "missing"):
        server.remove_if_empty(folder)
    assert not empty.exists()
    assert (used / "view.assets").is_dir() and (used / "notes.txt").is_file()
    assert (linked / "link").is_symlink()


def test_a_renamed_lazy_export_is_served_with_its_assets(
    example_gdml, fake_serve, served, tmp_path
):
    out = tmp_path / "first.html"
    assert cli.main(["--lazy", str(example_gdml), "--out", str(out)]) == 0
    renamed = out.rename(tmp_path / "second.html")
    argv = ["--lazy", str(example_gdml), "--out", str(renamed), "--reuse-assets"]
    assert cli.main([*argv, "--serve"]) == 0
    assert fake_serve == [(renamed, {"first.assets"})]


def test_every_file_of_a_lazy_export_is_reachable(example_gdml, served, tmp_path):
    out = tmp_path / "view.html"
    assert cli.main(["--lazy", str(example_gdml), "--out", str(out)]) == 0
    base = served(out)
    files = [p for p in (tmp_path / "view.assets").rglob("*") if p.is_file()]
    assert files
    for path in files:
        url = "/" + quote(str(path.relative_to(tmp_path)))
        assert get(base, url) == (200, path.read_bytes())


@pytest.mark.parametrize("browser", ["opens", "fails", "not wanted"])
def test_serve_file_serves_until_it_is_stopped(export, monkeypatch, capsys, browser):
    started, opened = [], []
    ready = threading.Event()

    def create(*args):
        started.append(create_server(*args))
        ready.set()
        return started[0]

    def open_browser(url):
        opened.append(url)
        if browser == "fails":
            raise webbrowser.Error("no browser here")
        return True

    create_server = server.create_server
    monkeypatch.setattr(server, "create_server", create)
    monkeypatch.setattr(server.webbrowser, "open", open_browser)
    thread = threading.Thread(
        target=server.serve_file,
        args=(export, 0),
        kwargs={
            "assets": ["my view.assets"],
            "open_browser": browser != "not wanted",
        },
        daemon=True,
    )
    thread.start()
    assert ready.wait(10)
    base = f"http://127.0.0.1:{started[0].server_port}"
    try:
        assert get(base, "/my%20view.html") == (200, b"page")
        assert get(base, "/my%20view.assets/a.bin") == (200, b"chunk")
        assert get(base, "/secret.txt")[0] == 404
    finally:
        started[0].shutdown()
        thread.join(10)
    assert not thread.is_alive()
    assert started[0].socket.fileno() == -1  # closed
    assert capsys.readouterr().out == f"Serving {base}/my%20view.html\n"
    assert opened == ([] if browser == "not wanted" else [f"{base}/my%20view.html"])
