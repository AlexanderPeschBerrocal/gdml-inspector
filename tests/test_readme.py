"""README.md is also the project page on PyPI, where relative links and images
do not work, so it must use full URLs. They must point to files that exist."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "AlexanderPeschBerrocal/gdml-inspector"
PAGES = f"https://github.com/{REPOSITORY}/blob/main/"
SITE = "https://gdml-inspector.readthedocs.io/page/"
IMAGES = f"https://raw.githubusercontent.com/{REPOSITORY}/main/"


def targets(text: str) -> tuple[list[str], list[str]]:
    """The images and the links of a Markdown text, also those in HTML tags."""
    images = re.findall(r"!\[[^\]]*\]\(([^)\s]+)", text)
    links = re.findall(r"(?<!!)\[[^\]]*\]\(([^)\s]+)", text)
    images += re.findall(r'<img[^>]*\bsrc="([^"]+)"', text)
    for srcset in re.findall(r'<source[^>]*\bsrcset="([^"]+)"', text):
        images += [candidate.split()[0] for candidate in srcset.split(",")]
    links += re.findall(r'<a[^>]*\bhref="([^"]+)"', text)
    return images, links


def problems(text: str) -> list[str]:
    images, links = targets(text)
    found = []
    for kind, urls, prefix in (("image", images, IMAGES), ("link", links, PAGES)):
        for url in urls:
            if not url.startswith("https://"):
                found.append(f"{kind} is not a full URL: {url}")
            elif url.startswith((PAGES, IMAGES)):
                path = url.removeprefix(prefix).partition("#")[0]
                if not url.startswith(prefix) or not (ROOT / path).is_file():
                    found.append(f"{kind} does not lead to a file: {url}")
            elif url.startswith(SITE):
                page = url.removeprefix(SITE).partition("#")[0]
                if not (ROOT / "docs" / page).with_suffix(".md").is_file():
                    found.append(f"{kind} does not lead to a page: {url}")
    return found


@pytest.mark.skipif(
    not (ROOT / "docs" / "assets" / "screenshots").exists(),
    reason="the screenshots are not part of an sdist",
)
def test_the_readme_works_outside_the_repository():
    text = (ROOT / "README.md").read_text("utf-8")
    images, links = targets(text)
    assert sum(url.startswith(IMAGES) for url in images) >= 2
    assert sum(url.startswith(PAGES) for url in links) >= 2
    assert sum(url.startswith(SITE) for url in links) >= 6
    assert problems(text) == []


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("[a](docs/api.md)", "link is not a full URL: docs/api.md"),
        ("![a](docs/a.png)", "image is not a full URL: docs/a.png"),
        ('<img src="a.svg">', "image is not a full URL: a.svg"),
        ('<source srcset="a.png">', "image is not a full URL: a.png"),
        (
            f'<source media="(x)" srcset="{IMAGES}LICENSE, {IMAGES}none.png 2x">',
            f"image does not lead to a file: {IMAGES}none.png",
        ),
        ('<a href="LICENSE">', "link is not a full URL: LICENSE"),
        (f"[a]({PAGES}none.md)", f"link does not lead to a file: {PAGES}none.md"),
        (f"[a]({SITE}none.html)", f"link does not lead to a page: {SITE}none.html"),
        # A page about the file is not an image.
        (
            f"![a]({PAGES}README.md)",
            f"image does not lead to a file: {PAGES}README.md",
        ),
    ],
)
def test_the_check_finds(text, problem):
    assert problems(text) == [problem]
