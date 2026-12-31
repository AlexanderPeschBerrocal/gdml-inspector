"""Take the screenshots of the README and the user guide.

    uv run --no-sync python docs/scripts/generate_screenshots.py

Exports the synthetic detector of demo_detector.py, opens the pages in headless
Chromium and writes one PNG per picture and theme to docs/assets/screenshots/.
Look at the pictures before you commit them. See docs/scripts/README.md.
"""

from __future__ import annotations

import argparse
import tempfile
from collections.abc import Callable
from pathlib import Path

from demo_detector import demo_detector
from playwright.sync_api import Browser, Frame, Page, expect, sync_playwright

from gdml_inspector.cli import main as gdml_inspector

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "docs" / "assets" / "screenshots"
THEMES = ("dark", "light")
VIEWPORT = {"width": 1440, "height": 900}
SCALE = 2  # pixels of the PNG per CSS pixel

# Clear of the red and green of the axes, and readable on both backgrounds.
COLORS = {
    "Beryllium": "#c9ced6",
    "Silicon": "#f2b134",
    "Tungstate": "#3fa7d6",
    "Brass": "#d9704a",
    "Aluminium": "#9aa5b1",
    "MuonGas": "#7a6ff0",
}


def view(theme: str, **sections: object) -> dict[str, object]:
    """What `captureViewSections()` of the viewers returns, as far as it differs."""
    return {
        "camera": {
            "yaw": 0.75,
            "pitch": 0.38,
            "dist": 6900,
            "pan": [0, 0],
            "viewCenter": [0, 0, 0],
            "up": [0, 1, 0],
        },
        "display": {
            "fill": True,
            "oit": True,
            "shading": True,
            "opacity": 100,
            "axes": False,
            "theme": theme,
        },
        "appearance": {
            "palette": "backend",
            "materials": [
                {"name": name, "color": color, "opacity": 1}
                for name, color in COLORS.items()
            ],
            "placements": [],
        },
        **sections,
    }


def wedge(start: float, width: float) -> dict[str, object]:
    return {
        "version": 1,
        "unit": "mm",
        "phi": {
            "enabled": True,
            "startDeg": start,
            "widthDeg": width,
            "mode": "remove",
        },
        "planes": [],
    }


def apply_view(page: Page | Frame, state: dict[str, object]) -> None:
    report = page.evaluate(
        """async state => {
            const report = {applied: [], ignored: [], unknown: [], warnings: []};
            await applyViewSections(state, report);
            return report;
        }""",
        state,
    )
    problems = [
        report[key] for key in ("ignored", "unknown", "warnings") if report[key]
    ]
    if problems:
        raise RuntimeError(f"the view was not applied completely: {problems}")


def scroll_panel_to(page: Page, selector: str) -> None:
    """Put the element at the top of the controls beside the 3D view."""
    page.locator(selector).evaluate(
        """element => {
            const panel = document.getElementById('controlPanel');
            const offset = element.getBoundingClientRect().top;
            panel.scrollTop += offset - panel.getBoundingClientRect().top - 12;
        }"""
    )


def overview(page: Page, theme: str) -> None:
    state = view(theme, clipping=wedge(-20, 110))
    state["hierarchy"] = {
        "hiddenPaths": [],
        "expandedPaths": ["world"],
        "isolatedPath": None,
        "selectedPath": "world/ecal_barrel_34",
        "search": "ecal",
    }
    apply_view(page, state)
    expect(page.locator("#details")).to_contain_text("Tungstate")
    scroll_panel_to(page, "h2:has-text('Hierarchy')")


def clipping(page: Page, theme: str) -> None:
    cut = wedge(0, 90)
    cut["phi"]["enabled"] = False
    cut["planes"] = [{"id": "x-max", "enabled": True, "value": 0}]
    state = view(theme, clipping=cut)
    state["camera"].update(yaw=1.2, pitch=0.22)
    apply_view(page, state)
    scroll_panel_to(page, "h2:text-is('Clipping')")


def filtering(page: Page, theme: str) -> None:
    state = view(theme)
    state["filters"] = {
        "search": "tracker",
        "exclude": "",
        "solidType": "",
        "disabledMaterials": [],
        "invert": False,
    }
    state["camera"].update(dist=2900)
    # Aluminium is the material in the appearance panel and not drawn here: show
    # the panel as it is without changes.
    for material in state["appearance"]["materials"]:
        if material["name"] == "Aluminium":
            del material["opacity"]
    apply_view(page, state)
    scroll_panel_to(page, "h2:text-is('Filter')")


def comparison(page: Page, theme: str) -> None:
    for pane in ("#paneA", "#paneB"):
        handle = page.locator(pane).element_handle()
        frame = handle.content_frame() if handle else None
        if frame is None:
            raise RuntimeError(f"{pane} has no viewer")
        frame.wait_for_function("typeof applyViewSections === 'function'")
        state = view(theme, clipping=wedge(-20, 110))
        state["camera"].update(dist=7000)
        del state["appearance"]  # the status colours stay
        apply_view(frame, state)


PICTURES: dict[str, tuple[str, Callable[[Page, str], None]]] = {
    "overview": ("detector.html", overview),
    "clipping": ("detector.html", clipping),
    "filter": ("detector.html", filtering),
    "compare": ("compare.html", comparison),
}


def export(folder: Path) -> None:
    first, second = folder / "demo-detector.gdml", folder / "demo-detector-changed.gdml"
    first.write_text(demo_detector(), encoding="utf-8")
    second.write_text(demo_detector(changed=True), encoding="utf-8")
    page = ["--strict", "--quality", "high", "--out", str(folder / "detector.html")]
    pages = [
        "--compare",
        str(first),
        str(second),
        "--out",
        str(folder / "compare.html"),
    ]
    for arguments in ([str(first), *page], pages):
        # The comparison returns 1 because the two versions differ.
        if gdml_inspector(arguments) not in (0, 1):
            raise RuntimeError(f"the export failed: {arguments}")


def take(browser: Browser, folder: Path, name: str, theme: str, output: Path) -> None:
    source, prepare = PICTURES[name]
    context = browser.new_context(
        viewport=VIEWPORT,
        device_scale_factor=SCALE,
        color_scheme=theme,
    )
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto((folder / source).as_uri())
    prepare(page, theme)
    page.wait_for_timeout(500)  # the last requested drawing
    if errors:
        raise RuntimeError(f"{name}: {errors}")
    page.screenshot(path=output / f"{name}-{theme}.png", animations="disabled")
    context.close()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--only", choices=PICTURES, help="take one picture")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary, sync_playwright() as playwright:
        folder = Path(temporary)
        export(folder)
        browser = playwright.chromium.launch()
        for name in [args.only] if args.only else PICTURES:
            for theme in THEMES:
                take(browser, folder, name, theme, args.output)
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
