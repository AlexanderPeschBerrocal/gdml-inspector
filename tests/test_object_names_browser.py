"""Names that every JavaScript object already has, such as ``constructor`` or
``__proto__``, are ordinary names in the viewers (#131)."""

import pytest

from gdml_inspector import cli

from .browser_helpers import VIEWPORT, next_frames
from .test_visual_diff_browser import open_compare

NAMES = ["__proto__", "constructor", "toString"]


def write_scene(write_gdml, size=20, world="world"):
    """One box per name, used for its placement, volume, solid and material."""
    suffix = "_" if world in NAMES else ""  # two volumes cannot share a name
    return write_gdml(
        materials="".join(
            f'<material name="{name}" Z="14"><D value="2.33" unit="g/cm3"/>'
            '<atom value="28.0855"/></material>'
            for name in NAMES
        ),
        solids="".join(f'<box name="{n}" x="{size}" y="20" z="20"/>' for n in NAMES),
        structure="".join(
            f'<volume name="{name}{suffix}"><materialref ref="{name}"/>'
            f'<solidref ref="{name}"/></volume>'
            for name in NAMES
        )
        + f'<volume name="{world}"><materialref ref="Galactic"/>'
        '<solidref ref="world_box"/>'
        + "".join(
            f'<physvol name="{name}"><volumeref ref="{name}{suffix}"/>'
            f'<position x="{60 * i}"/></physvol>'
            for i, name in enumerate(NAMES)
        )
        + "</volume>",
        world=world,
    )


def check_viewer(page, world, select):
    """Material checkboxes, material colours and the inspector."""
    assert page.evaluate("filterPanel.materialNames") == NAMES
    for name in NAMES:
        box = page.locator(f'#materials input[data-material="{name}"]')
        assert box.is_checked()
        box.click()
        assert not box.is_checked()
        assert page.evaluate("filterPanel.state().disabledMaterials") == [name]
        box.click()
        assert page.evaluate("filterPanel.state().disabledMaterials") == []
        assert page.evaluate("n => appearance.css(n)", name).startswith("rgba(")
        assert "NaN" not in page.evaluate("n => appearance.css(n)", name)
    # A saved view with a name that is not in this geometry is reported.
    assert page.evaluate(
        "filterPanel.set({disabledMaterials: ['valueOf', '__proto__']})"
    ) == [{"kind": "material", "value": "valueOf"}]
    page.evaluate("filterPanel.reset()")
    for name in NAMES:
        page.evaluate(select, f"{world}/{name}")
        next_frames(page)
        details = page.text_content("#details")
        assert f"{world}/{name}" in details
        assert "x: 20.000" in details


@pytest.mark.parametrize("world", ["world", "constructor", "__proto__"])
def test_standalone(watched_page, tmp_path, write_gdml, world):
    page = watched_page.page
    page.set_viewport_size(VIEWPORT)
    out = tmp_path / "v.html"
    scene = write_scene(write_gdml, world=world)
    assert cli.main([str(scene), "--out", str(out)]) == 0
    page.goto(out.as_uri())
    page.wait_for_selector("#materials input")
    check_viewer(
        page, world, "p => selectObject(SCENE.objects.findIndex(o => o.path === p))"
    )
    watched_page.assert_clean()


@pytest.mark.parametrize("grouping", ["cocoa", "hierarchy", "material"])
@pytest.mark.parametrize("world", ["world", "__proto__"])
def test_lazy(watched_page, served, tmp_path, write_gdml, grouping, world):
    page = watched_page.page
    page.set_viewport_size(VIEWPORT)
    directory = tmp_path / "export"
    directory.mkdir()
    scene = write_scene(write_gdml, world=world)
    arguments = ["--lazy", str(scene), "--grouping", grouping]
    assert cli.main([*arguments, "--out", str(directory / "v.html")]) == 0
    page.goto(f"{served(directory)}/v.html")
    page.wait_for_selector("input[data-layer-key]")
    page.click("#loadAll")
    page.wait_for_function("Object.values(states).every(s => s.loaded)")
    page.evaluate("ensurePlacements()")
    check_viewer(page, world, "p => selectPath(p)")
    watched_page.assert_clean()


@pytest.mark.parametrize("world", ["world", "__proto__"])
def test_compare(page, tmp_path, write_gdml, world):
    errors = open_compare(
        page,
        tmp_path,
        write_scene(write_gdml, world=world),
        write_scene(write_gdml, size=30, world=world),
    )
    page.select_option("#viewMode", "overlay")
    page.wait_for_function("latest.o !== null")
    overlay = page.query_selector("#paneO").content_frame()
    sizes = overlay.evaluate(
        "SCENE.objects.map(o => [o.path, SOLIDS[o.solid].params.x])"
    )
    assert sorted(sizes) == sorted(
        [f"{side}/{world}/{name}", size]
        for side, size in (("A", 20), ("B", 30))
        for name in NAMES
    )
    assert overlay.evaluate("filterPanel.materialNames") == NAMES
    assert overlay.evaluate("colorOverride.byId.size") == 6
    assert errors == []
