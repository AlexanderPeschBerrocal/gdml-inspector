"""Both viewers show a lone world volume and say why it is drawn."""

import pytest

from gdml_inspector import cli

from .browser_helpers import next_frames
from .png import pixel, read_png

pytestmark = pytest.mark.usefixtures("webgl_renderer")


@pytest.mark.parametrize("material", ["G4_WATER", "Galactic"])
@pytest.mark.parametrize("mode", ["standalone", "lazy"])
def test_a_lone_world_is_visible(
    watched_page, served, write_gdml, tmp_path, mode, material
):
    gdml = write_gdml(
        solids='<box name="shape" x="20" y="40" z="60" lunit="mm"/>',
        structure=f"""<volume name="world"><materialref ref="{material}"/>
<solidref ref="shape"/></volume>""",
    )
    out = tmp_path / "v.html"
    argv = ["--lazy"] if mode == "lazy" else []
    assert cli.main([*argv, str(gdml), "--out", str(out)]) == 0
    page = watched_page.page
    page.goto(f"{served(out)}/{out.name}")
    note = page.locator('#completeness [data-status="worldOnly"]')
    note.wait_for(state="attached")
    assert "only volume" in note.text_content()
    if mode == "lazy":
        page.wait_for_function("Object.values(states).some(s => s.loaded)")
    next_frames(page)
    # Inside the box, beside the axes, against the plain background.
    image = page.locator("canvas").first.screenshot(path=tmp_path / "view.png")
    width, height, channels, rows = read_png(image)
    middle = pixel(rows, channels, width // 2 + 40, height // 2 + 100)
    assert middle != pixel(rows, channels, width - 5, 5)
    watched_page.assert_clean()
