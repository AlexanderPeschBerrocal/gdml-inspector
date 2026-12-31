"""What docs/conf.py changes in the pages for the documentation site."""

import runpy
from pathlib import Path

import pytest

pytest.importorskip("sphinx", reason="the site needs the docs dependency group")

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
REPOSITORY = "https://github.com/AlexanderPeschBerrocal/gdml-inspector"
SITE = "https://gdml-inspector.readthedocs.io"


@pytest.fixture
def for_site(monkeypatch):
    monkeypatch.delenv("READTHEDOCS_VERSION_TYPE", raising=False)
    return runpy.run_path(str(DOCS / "conf.py"))["for_site"]


@pytest.mark.parametrize(
    ("page", "link", "expected"),
    [
        ("api.md", "limitations.md#solids", "limitations.md#solids"),
        ("api.md", "#errors", "#errors"),
        ("api.md", "https://example.org/a.md", "https://example.org/a.md"),
        ("api.md", "../pyproject.toml", f"{REPOSITORY}/blob/main/pyproject.toml"),
        ("api.md", "../examples/", f"{REPOSITORY}/tree/main/examples"),
        ("api.md", "../README.md", f"{REPOSITORY}/blob/main/README.md"),
        # Files outside docs/ whose text is a page of the site.
        ("api.md", "../README.md#installation", "getting-started.md"),
        ("api.md", "../README.md#usage", "getting-started.md#usage"),
        ("roadmap/README.md", "../../CHANGELOG.md#a", "../changelog.md#a"),
        # Full URLs of files in the repository.
        ("api.md", f"{REPOSITORY}/blob/main/docs/api.md#errors", "api.md#errors"),
        (
            "api.md",
            f"{REPOSITORY}/blob/main/docs/scripts/README.md",
            f"{REPOSITORY}/blob/main/docs/scripts/README.md",
        ),
        # Pages of the site, as the README names them.
        ("roadmap/README.md", f"{SITE}/page/api.html#errors", "../api.md#errors"),
        ("api.md", f"{SITE}/", f"{SITE}/"),
        ("api.md", f"{REPOSITORY}/releases/latest", f"{REPOSITORY}/releases/latest"),
        # In docs/, but not a page of the site.
        (
            "contributing.md",
            "scripts/README.md",
            f"{REPOSITORY}/blob/main/docs/scripts/README.md",
        ),
        (
            "roadmap/README.md",
            "02-hierarchy.md",
            f"{REPOSITORY}/blob/main/docs/roadmap/02-hierarchy.md",
        ),
        ("roadmap/README.md", "../README.md", "../index.md"),
        # Left as it is, so that Sphinx reports it.
        ("api.md", "../missing.md", "../missing.md"),
    ],
)
def test_links(for_site, page, link, expected):
    assert for_site(DOCS / page, f"See [this]({link}).") == f"See [this]({expected})."
    titled = for_site(DOCS / page, f'[this]({link} "Title")')
    assert titled == f'[this]({expected} "Title")'


def test_links_lead_to_the_tag_of_a_release(monkeypatch):
    monkeypatch.setenv("READTHEDOCS_VERSION_TYPE", "tag")
    monkeypatch.setenv("READTHEDOCS_GIT_IDENTIFIER", "v2026.12.0")
    for_site = runpy.run_path(str(DOCS / "conf.py"))["for_site"]
    for link in ("../LICENSE", f"{REPOSITORY}/blob/main/LICENSE"):
        text = for_site(DOCS / "api.md", f"[a]({link})")
        assert text == f"[a]({REPOSITORY}/blob/v2026.12.0/LICENSE)"


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        ("docs/limitations.md#solids", "limitations.md#solids"),
        ("docs/README.md", "index.md"),
        ("LICENSE", f"{REPOSITORY}/blob/main/LICENSE"),
        ("docs/missing.md", "missing.md"),
    ],
)
def test_links_of_an_included_file_are_relative_to_that_file(for_site, link, expected):
    text = for_site(DOCS / "changelog.md", f"[a]({link})", ROOT / "CHANGELOG.md")
    assert text == f"[a]({expected})"


@pytest.mark.parametrize("page", ["index.md", "user-guide.md"])
def test_every_picture_has_one_image_for_each_theme(for_site, page):
    text = (DOCS / page).read_text("utf-8")
    pictures = text.count("<picture>")
    assert pictures
    text = for_site(DOCS / page, text)
    assert "<picture>" not in text
    for theme in ("light", "dark"):
        assert text.count(f"-{theme}.png\n:alt: ") == pictures
        assert text.count(f":class: only-{theme}\n") == pictures


@pytest.mark.parametrize(
    "image",
    [
        '<img src="assets/screenshots/overview-dark.png">',
        '<picture><source srcset="a.png"><img src="b.png" alt="c" width="9"></picture>',
    ],
)
def test_a_picture_that_the_site_would_not_show_stops_the_build(for_site, image):
    with pytest.raises(Exception, match=r"api\.md: write the picture like the others"):
        for_site(DOCS / "api.md", image)
