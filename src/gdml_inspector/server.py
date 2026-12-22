"""Local HTTP serving shared by the HTML exporters."""

from __future__ import annotations

import os
import tempfile
import webbrowser
from collections.abc import Iterable
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def default_output(name: str, *, private: bool) -> Path:
    """Where an export goes without ``--out``: the system temporary directory,
    or a new folder in it that only this user can open."""
    if private:
        return Path(tempfile.mkdtemp(prefix="gdml-inspector-")) / name
    return Path(tempfile.gettempdir()) / name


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
        url = f"http://127.0.0.1:{server.server_port}/{quote(path.name)}"
        print(f"Serving {url}", flush=True)
        if open_browser:
            try:
                webbrowser.open(url)
            except webbrowser.Error:
                pass
        server.serve_forever()
