"""Sphinx configuration of the documentation site.

The guides are written for GitHub. What only works there is changed while the site
is built: links to files outside the site, and pictures for the dark and light theme.
"""

from __future__ import annotations

import os
import re
from fnmatch import fnmatch
from importlib.metadata import version as installed_version
from pathlib import Path

from sphinx.application import Sphinx

DOCS = Path(__file__).resolve().parent
ROOT = DOCS.parent

project = "GDML Inspector"
author = "Alexander Pesch Berrocal"
copyright = f"2026, {author}"
release = version = installed_version("gdml-inspector")

extensions = ["myst_parser", "sphinxcontrib.mermaid"]
myst_fence_as_directive = {"mermaid"}
myst_heading_anchors = 4  # the same anchors as on GitHub
mermaid_fullscreen = False  # many fonts lack the symbol of its button
# README.md is the index on GitHub; index.md is the one of the site.
# The numbered roadmap files are historical proposals.
exclude_patterns = ["_build", "README.md", "scripts", "roadmap/[0-9]*"]

html_theme = "furo"
html_title = f"{project} {release}"
html_logo = "assets/icon.svg"
html_favicon = "assets/favicon.svg"
html_baseurl = os.environ.get("READTHEDOCS_CANONICAL_URL", "")

# Links to the repository lead to the tag that the site is built from, if any.
_REF = "main"
if os.environ.get("READTHEDOCS_VERSION_TYPE") == "tag":
    _REF = os.environ["READTHEDOCS_GIT_IDENTIFIER"]
_REPOSITORY = "https://github.com/AlexanderPeschBerrocal/gdml-inspector"

_LINK = re.compile(r"(?<=\]\()(?!https?:|mailto:|#)([^)#\s]+)(#[^)\s]*)?(?=\))")
_PICTURE = re.compile(
    r'<picture>\s*<source [^>]*srcset="(?P<light>[^"]+)">\s*'
    r'<img src="(?P<dark>[^"]+)" alt="(?P<alt>[^"]+)">\s*</picture>'
)


def _site_link(page: Path, match: re.Match[str]) -> str:
    """The target of a relative link, as the site needs it."""
    anchor = match[2] or ""
    target = (page.parent / match[1]).resolve()
    if target == DOCS / "README.md":
        return os.path.relpath(DOCS / "index.md", page.parent)
    if not target.exists():
        return match[0]  # Sphinx reports it
    if target.is_relative_to(DOCS):
        path = target.relative_to(DOCS).as_posix()
        if not any(
            fnmatch(path, pattern) or path.startswith(f"{pattern}/")
            for pattern in exclude_patterns
        ):
            return match[0]
    kind = "tree" if target.is_dir() else "blob"
    path = target.relative_to(ROOT).as_posix()
    return f"{_REPOSITORY}/{kind}/{_REF}/{path}{anchor}"


def _site_picture(match: re.Match[str]) -> str:
    return "\n\n".join(
        f"```{{image}} {match[theme]}\n:alt: {match['alt']}\n:class: only-{theme}\n```"
        for theme in ("light", "dark")
    )


def for_site(page: Path, text: str) -> str:
    """The text of a page, changed for the site."""
    text = _LINK.sub(lambda match: _site_link(page, match), text)
    return _PICTURE.sub(_site_picture, text)


def _read_source(app: Sphinx, name: str, source: list[str]) -> None:
    source[0] = for_site(Path(app.env.doc2path(name)), source[0])


def setup(app: Sphinx) -> dict[str, bool]:
    app.connect("source-read", _read_source)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
