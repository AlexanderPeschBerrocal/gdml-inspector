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
from sphinx.errors import ExtensionError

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
_SITE = "https://gdml-inspector.readthedocs.io/page"  # its default version

_LINK = re.compile(
    rf"(?<=\]\()(?:{re.escape(_REPOSITORY)}/(?:blob|tree)/main/(?P<path>[^)#\s]+)"
    rf"|{re.escape(_SITE)}/(?P<page>[^)#\s]+)\.html"
    r"|(?!https?:|mailto:|#)(?P<relative>[^)#\s]+))"
    r"""(?P<anchor>#[^)\s]*)?(?=\)|\s+["'])"""
)
_PICTURE = re.compile(
    r'<picture>\s*<source [^>]*srcset="(?P<light>[^"]+)">\s*'
    r'<img src="(?P<dark>[^"]+)" alt="(?P<alt>[^"]+)">\s*</picture>'
)
_LOCAL_IMAGE = re.compile(
    r"""<(?:img|source)\b[^>]*\bsrc(?:set)?=["'](?!https?:)[^>]*>"""
)
# Pages of the site with the text of files outside docs/.
_PAGES = {
    DOCS / "README.md": DOCS / "index.md",
    ROOT / "CHANGELOG.md": DOCS / "changelog.md",
}
_GETTING_STARTED = {
    "#installation": "",
    "#quick-start": "#quick-start",
    "#usage": "#usage",
}


def _site_link(page: Path, source: Path, match: re.Match[str]) -> str:
    """The target of a link to a file of the repository, as the site needs it."""
    anchor = match["anchor"] or ""
    if match["path"]:
        target = (ROOT / match["path"]).resolve()
    elif match["page"]:
        target = DOCS / f"{match['page']}.md"
    else:
        target = (source.parent / match["relative"]).resolve()
    target = _PAGES.get(target, target)
    if target == ROOT / "README.md" and anchor in _GETTING_STARTED:
        target, anchor = DOCS / "getting-started.md", _GETTING_STARTED[anchor]
    # Sphinx reports a missing file.
    if not target.exists() or (
        target.is_relative_to(DOCS) and not _excluded(target.relative_to(DOCS))
    ):
        return Path(os.path.relpath(target, page.parent)).as_posix() + anchor
    kind = "tree" if target.is_dir() else "blob"
    path = target.relative_to(ROOT).as_posix()
    return f"{_REPOSITORY}/{kind}/{_REF}/{path}{anchor}"


def _excluded(path: Path) -> bool:
    return any(
        fnmatch(path.as_posix(), pattern) or path.is_relative_to(pattern)
        for pattern in exclude_patterns
    )


def _site_picture(match: re.Match[str]) -> str:
    return "\n\n".join(
        f"```{{image}} {match[theme]}\n:alt: {match['alt']}\n:class: only-{theme}\n```"
        for theme in ("light", "dark")
    )


def for_site(page: Path, text: str, source: Path | None = None) -> str:
    """The text of a page, changed for the site. Its links are relative to the file
    that it comes from, which is the page itself if no source is given."""
    text = _LINK.sub(lambda match: _site_link(page, source or page, match), text)
    text = _PICTURE.sub(_site_picture, text)
    if image := _LOCAL_IMAGE.search(text):
        # Sphinx would neither copy the file nor report it.
        raise ExtensionError(
            f"{(source or page).name}: write the picture like the others: {image[0]}"
        )
    return text


def _read_source(app: Sphinx, name: str, source: list[str]) -> None:
    source[0] = for_site(Path(app.env.doc2path(name)), source[0])


def _read_include(app: Sphinx, path: Path, page: str, source: list[str]) -> None:
    source[0] = for_site(DOCS / f"{page}.md", source[0], (DOCS / path).resolve())


def setup(app: Sphinx) -> dict[str, bool]:
    app.connect("source-read", _read_source)
    app.connect("include-read", _read_include)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
