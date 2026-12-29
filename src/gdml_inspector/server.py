"""Local HTTP serving shared by the HTML exporters."""

from __future__ import annotations

import atexit
import os
import sys
import tempfile
import webbrowser
from collections.abc import Callable, Iterable
from contextlib import suppress
from contextvars import ContextVar
from functools import partial, wraps
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ParamSpec
from urllib.parse import quote, urlsplit

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
P = ParamSpec("P")
# The folders that default_output made for the command that is running.
_default_folders: ContextVar[list[Path] | None] = ContextVar(
    "default_folders", default=None
)


def default_output(name: str) -> Path:
    """Where an export goes without ``--out``: a new folder in the system
    temporary directory that only this user can open. A fixed path there could
    be a file or link of another user. If the export fails and leaves the
    folder empty, it is removed (see ``cleans_default_folders``)."""
    folder = Path(tempfile.mkdtemp(prefix="gdml-inspector-"))
    folders = _default_folders.get()
    if folders is None:  # a mode's own main(), not through cli
        atexit.register(remove_if_empty, folder)
    else:
        folders.append(folder)
    return folder / name


def cleans_default_folders(command: Callable[P, int]) -> Callable[P, int]:
    """When the command ends, remove the default folders that are still empty.
    If it failed, name those that hold files."""

    @wraps(command)
    def run(*args: P.args, **kwargs: P.kwargs) -> int:
        folders: list[Path] = []
        token = _default_folders.set(folders)
        code = None
        try:
            code = command(*args, **kwargs)
            return code
        finally:
            _default_folders.reset(token)
            for folder in folders:
                if remove_if_empty(folder) and code != 0:
                    print(
                        f"gdml-inspector: the files of this export are in {folder}; "
                        "delete that folder if you do not need them",
                        file=sys.stderr,
                    )

    return run


def remove_if_empty(folder: Path) -> bool:
    """Remove a folder that holds nothing, or only empty folders. Returns whether
    it holds files. A link in place of the folder is left alone."""
    if folder.is_symlink():  # os.walk would follow it
        return False
    tree = list(os.walk(folder, topdown=False))
    if any(files for _, _, files in tree):
        return True
    # rmdir only removes empty folders, so a link inside stays, with its parents.
    with suppress(OSError):
        for path, _, _ in tree:
            os.rmdir(path)
    return False


def is_local_host(header: str | None) -> bool:
    """Whether a ``Host`` header names this machine. Any port is accepted,
    since a forwarded port usually has another number. Browsers always send
    the header, so a request without one cannot come from a web page."""
    if header is None:
        return True
    try:
        return urlsplit(f"//{header}").hostname in LOCAL_HOSTS
    except ValueError:
        return False


class ExportRequestHandler(SimpleHTTPRequestHandler):
    """Serves one exported page and the files in its asset folders; every
    other path, including folder listings, is answered with 404."""

    def __init__(self, *args: Any, page: Path, assets: list[Path], **kwargs: Any):
        self.page = page
        self.assets = assets
        super().__init__(*args, directory=str(page.parent), **kwargs)

    def _is_exported(self, path: str) -> bool:
        if path == str(self.page):
            return True
        if path.endswith("/") or not os.path.isfile(path):
            return False
        # Resolving the file stops links that lead out of the folder.
        return any(
            Path(path).is_relative_to(folder)
            and Path(path).resolve().is_relative_to(folder.resolve())
            for folder in self.assets
        )

    def send_head(self) -> Any:
        if not is_local_host(self.headers.get("Host")):
            self.send_error(
                HTTPStatus.FORBIDDEN, "Open this page through localhost or 127.0.0.1"
            )
            return None
        if not self._is_exported(self.translate_path(self.path)):
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return None
        return super().send_head()


def create_server(
    page: Path, port: int, assets: Iterable[str] = ()
) -> ThreadingHTTPServer:
    """A loopback server for ``page`` and the folders beside it named in
    ``assets``; the caller owns it (use as a context manager, or call
    shutdown()/server_close()). Port 0 picks a free port, readable from
    ``server.server_port``."""
    page = page.resolve()
    folders = [page.parent / name for name in assets]
    handler = partial(ExportRequestHandler, page=page, assets=folders)
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def serve_file(
    path: Path, port: int, *, assets: Iterable[str] = (), open_browser: bool = True
) -> None:
    path = path.resolve()
    with create_server(path, port, assets) as server:
        # The export is complete, and Ctrl+C is the usual way to stop serving it.
        if folders := _default_folders.get():
            folders.clear()
        url = f"http://127.0.0.1:{server.server_port}/{quote(path.name)}"
        print(f"Serving {url}", flush=True)
        if open_browser:
            try:
                webbrowser.open(url)
            except webbrowser.Error:
                pass
        server.serve_forever()
